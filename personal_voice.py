"""Single offline preview queue. Only a confirmed take may enter a project."""
from pathlib import Path
import os
import copy
import math
import json
from array import array
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import wave
import voice_worker
import voice_studio
import voice_library as library

_LOCK = voice_studio.LOCK
_JOBS = {}


def availability():
    try:
        ident=library.selected()
        preset=voice_worker.profile(ident)[-1]
        return dict(available=True, voice_id=ident, name=preset['name'], model='VoxCPM 1.5 LoRA', max_chars=voice_worker.MAX_SCRIPT)
    except RuntimeError as e:
        return dict(available=False, error=str(e))


def _public(job):
    fields = ('job_id','status','duration','error','project_id','applied','phase','trim_end','voice_id','voice_name')
    info={k:job[k] for k in fields if k in job}
    info.update(parts=job.get('parts',1),part=1)
    if job.get('parts'):
        try:
            current=json.loads(job['path'].with_suffix('.progress').read_text(encoding='ascii'))
            info.update({key:current[key] for key in ('phase','parts','part')})
        except (OSError,ValueError,KeyError):
            pass
    return info


def _get(ident,owner):
    job = _JOBS.get(ident) if isinstance(ident,str) else None
    if not job or job['project_id'] != owner:
        raise ValueError('找不到此專案的旁白試音，請重新合成。')
    return job


def status(ident,owner):
    with _LOCK:
        return _public(_get(ident,owner))


def preview(ident,owner):
    with _LOCK:
        job = _get(ident,owner)
        if job['status'] != 'ready' or not job['path'].is_file():
            raise ValueError('試音尚未完成或已失效。')
        return job['path']


def _validate(b,d):
    if type(d.get('revision')) is not int or not isinstance(d.get('project_id'),str):
        raise ValueError('請先重新載入目前專案。')
    b.MANAGER.check(d)


def start(b,d):
    text = d.get('text')
    parts=voice_worker.split_script(text)
    text=text.strip()
    with b.LOCK, _LOCK:
        _validate(b,d)
        if any(j['status']=='running' for j in _JOBS.values()):
            raise ValueError('本機正在合成旁白，請等目前這段完成。')
        if voice_studio.busy():
            raise ValueError('請等待訓練工作完成。')
        voice_id=d.get('voice_id',library.selected())
        if not isinstance(voice_id,str) or not voice_id:
            raise ValueError('請先選擇音色。')
        python,_,_,_,preset=voice_worker.profile(voice_id)
        try:
            ffmpeg = b.ffmpeg_path()
        except RuntimeError:
            ffmpeg=library.STORE/'runtime/work/voice-ffmpeg.exe'
            if not ffmpeg.is_file():
                raise RuntimeError('找不到 FFmpeg，請確認剪輯室音訊工具。')
        while len(_JOBS)>=8:
            old = _JOBS.pop(next(iter(_JOBS)))
            old['temp'].cleanup()
        ident = uuid.uuid4().hex
        folder = tempfile.TemporaryDirectory(prefix='ride-voice-',ignore_cleanup_errors=True)
        job = dict(job_id=ident,voice_id=voice_id,voice_name=preset['name'],step=preset['model']['adapter_step'],project_id=d['project_id'],status='running',phase='synthesis',parts=len(parts),
                   temp=folder,path=Path(folder.name)/'preview.wav',applied=False)
        _JOBS[ident] = job
        threading.Thread(target=_run,args=(job,python,ffmpeg,text),daemon=True).start()
        return _public(job)


def suggested_end(wav,duration):
    # Only remove sustained trailing quiet. Keep 0.35 s after the last audible frame.
    rate=wav.getframerate()
    step=rate//50
    end=wav.getnframes()
    while end>0:
        begin=max(0,end-step)
        wav.setpos(begin)
        if max(map(abs,array('h',wav.readframes(end-begin))),default=0)>130:
            break
        end=begin
    if end and duration-end/rate>.65:
        return round(end/rate+.35,4)
    return duration


def _run(job,python,ffmpeg,text):
    try:
        command = [str(python),'-X','utf8','-B',str(Path(__file__).with_name('voice_worker.py')),
                   str(job['path']),str(ffmpeg)]
        r = subprocess.run(command,env=dict(os.environ,RIDE_TAKE_PROFILE=job['voice_id']),input=text.encode('utf-8'),capture_output=True,
                           timeout=240+180*job["parts"],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if r.returncode:
            detail = r.stderr.decode('utf-8','replace').lower()
            if 'out of memory' in detail:
                raise RuntimeError('顯示記憶體不足，請先關閉其他 GPU 作業或縮短旁白。')
            if 'modulenotfounderror' in detail:
                raise RuntimeError('語音環境缺少套件，請檢查本機 VoxCPM 安裝。')
            raise RuntimeError('本機合成失敗，請檢查語音模型與 FFmpeg，或縮短文字再試。')
        with wave.open(str(job['path']),'rb') as wav:
            duration = wav.getnframes()/wav.getframerate()
            if (wav.getframerate(),wav.getnchannels(),wav.getsampwidth()) != (44100,1,2) or duration<.1:
                raise RuntimeError('試音檔格式異常，請重新合成。')
            trim_end = suggested_end(wav,duration)
        with _LOCK:
            job.update(status='ready',duration=duration,trim_end=trim_end)
    except Exception as e:
        error = str(e) if isinstance(e,RuntimeError) else '試音未完成，請確認語音環境並縮短文稿後重試。'
        if isinstance(e,subprocess.TimeoutExpired):
            error = '合成逾時，請改用較短段落。'
        with _LOCK:
            job.update(status='failed',error=error)


def choose_track(project,start,end,duration):
    # Keep the narrator on its own track, reusing it for sequential sentences.
    voices = {m['id'] for m in project['media'] if m.get('voice_preset')}
    used = {c['track'] for c in project['clips']}
    other = {c['track'] for c in project['clips'] if c['media_id'] not in voices}
    overlaps = {c['track'] for c in project['clips']
                if c['start']<end-.000001 and c['start']+duration(c)>start+.000001}
    for n in sorted(used-other-overlaps)+[2,3,4,5,6,7,8,9,1,0]:
        if n not in other and n not in overlaps:
            return n
    raise ValueError('沒有可用的獨立旁白軌，請先整理軌道。')


def apply(b,d):
    with b.LOCK, _LOCK:
        _validate(b,d)
        job = _get(d.get('job_id'),d['project_id'])
        if job['applied']:
            raise ValueError('這段旁白已加入，請在時間軸確認。')
        wav = preview(job['job_id'],d['project_id'])
        start = b.num(d.get('start'),0,86400,'旁白開始時間')
        volume = b.num(d.get('volume',1),0,1,'旁白音量')
        speed = b.num(d.get('speed',1),.75,1.25,'旁白速度')
        if not all(math.isfinite(v) for v in (start,volume,speed)):
            raise ValueError('時間或音量無效。')
        length = job['trim_end'] if d.get('trim') is True else job['duration']
        track = choose_track(b.PROJECT,start,start+length/speed,b.clip_duration)
        folder = b.DATA/'narration'
        folder.mkdir(exist_ok=True)
        target = folder/('voice-'+job['job_id']+'.wav')
        backup = copy.deepcopy(b.PROJECT)
        history = b.MANAGER.capture()
        if target.exists():
            raise ValueError('試音檔已在素材庫中，請重新整理。')
        try:
            shutil.copyfile(wav,target)
            media = b.probe(target)
            media.update(name='旁白 · '+job['voice_name']+' · '+time.strftime('%H%M%S')+'.wav',
                         voice_preset=job['voice_name'],voice_model='VoxCPM1.5 LoRA step '+str(job['step']))
            clip = dict(id=b.uid(),media_id=media['id'],start=start,track=track,volume=volume,
                        speed=speed,rotation=0,out=min(length,media['duration']))
            clip['in']=0
            b.validate_clip(clip,media)
            b.PROJECT['media'].append(media)
            b.PROJECT['clips'].append(clip)
            b.studio.protect(backup,b.PROJECT)
            b.MANAGER.record(backup,b.PROJECT)
            b.save()
        except Exception:
            b.PROJECT = backup
            b.MANAGER.restore(history)
            target.unlink(missing_ok=True)
            raise
        job['applied']=True
        b.studio.record(b,backup,'個人旁白','剪輯室')
        return dict(project=b.view(),clip=copy.deepcopy(clip))
