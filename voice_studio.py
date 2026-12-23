"""Voice recording, recording review, training and activation for the loopback editor."""
import base64
import json
from array import array
import re
import shutil
import subprocess
import threading
import time
import uuid
import wave

import voice_library as lib
import voice_worker

LOCK=threading.RLock()
JOBS={}
PREFIX='/api/voice-studio/'


def busy():
    return any(job['status']=='running' for job in JOBS.values())


def check_free():
    import personal_voice
    if busy() or any(j['status']=='running' for j in personal_voice._JOBS.values()):
        raise ValueError('正在訓練或合成，請等目前工作結束。')


def snapshot(job):
    public={k:job[k] for k in ('id','status','phase','owner','error','steps','current') if k in job}
    if job.get('status')=='running' and job.get('log'):
        try:
            log=job['log'].read_text(encoding='utf8',errors='ignore')[-4000:]
            numbers=re.findall(r'\[train\] step (\d+)',log)
            if numbers:
                public['current']=int(numbers[-1])+1
        except OSError:
            pass
    return public


def summarize(p):
    return dict(id=p['id'],name=p['name'],revision=p['revision'],clips=p['clips'],
                reference=p.get('reference'),trained=bool(p.get('model')),steps=200 if p.get('model') else 0)


def state():
    with LOCK:
        profiles=[]
        for path in (lib.STORE/'profiles').glob('*/profile.json'):
            try:
                p=lib.read(path)
                if lib.valid(p['id'])==path.parent.name:
                    profiles.append(summarize(p))
            except (ValueError,OSError,KeyError):
                continue
        try:
            lib.runtime()
            available=True
        except RuntimeError:
            available=False
        return dict(active=lib.selected(),profiles=sorted(profiles,key=lambda p:p['name']),
                    legacy=False,runtime=available,
                    job=snapshot(next(reversed(JOBS.values()))) if JOBS else None)


def modify(p):
    p['revision']+=1
    lib.save(lib.folder(p['id'])/'profile.json',p)


def string(value,limit):
    if not isinstance(value,str) or not 1<=len(value.strip())<=limit or not any(c.isalnum() for c in value):
        raise ValueError(f'請輸入 1 至 {limit} 字的有效文字。')
    return value.strip()


def clip_path(p,key):
    return lib.folder(p['id'])/'clips'/(lib.valid(key)+'.wav')


def add_recording(p,d):
    text=string(d.get('text'),150)
    data=d.get('pcm')
    if not isinstance(data,str) or len(data)>3600000:
        raise ValueError('錄音大小不符，請分段錄製。')
    raw=base64.b64decode(data,validate=True)
    if len(raw)%2 or not 44100*2<=len(raw)<=44100*2*30:
        raise ValueError('每段錄音需為 1 至 30 秒。')
    values=array('h',raw)
    peak=max(map(abs,values))
    if peak<200 or sum(abs(v)>150 for v in values)<1000:
        raise ValueError('錄音太小或沒有聲音，請確認麥克風後重錄。')
    if sum(abs(v)>=32760 for v in values)>len(values)*.002:
        raise ValueError('音量過大，請離麥克風遠一點再錄製。')
    key=uuid.uuid4().hex
    clip=dict(id=key,text=text,seconds=round(len(values)/44100,2))
    old=d.get('replace')
    clips=p['clips']
    if old:
        index=next((i for i,c in enumerate(clips) if c['id']==old),None)
        if index is None:
            raise ValueError('要重錄的段落已變更，請重開音色。')
        clips[index]=clip
    else:
        if len(clips)>=200:
            raise ValueError('這個音色已收錄 200 段。')
        clips.append(clip)
    path=clip_path(p,key)
    path.parent.mkdir(exist_ok=True)
    with wave.open(str(path),'wb') as f:
        f.setparams((1,2,44100,0,'NONE',''))
        f.writeframes(raw)
    if not p.get('reference') or p['reference']==old:
        p['reference']=key
    modify(p)
    if old:
        clip_path(p,old).unlink(missing_ok=True)


def worker(job,command,output,timeout,steps=0,phase='setup'):
    job.update(phase=phase,steps=steps,current=0,log=output)
    with output.open('wb') as log:
        if job['cancel'].is_set():
            raise InterruptedError
        proc=subprocess.Popen(command,cwd=str(output.parent),stdin=subprocess.DEVNULL,stdout=log,
                              stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        start=time.monotonic()
        while proc.poll() is None:
            if job['cancel'].wait(.5) or time.monotonic()-start>timeout:
                proc.terminate()
                try:
                    proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                if job['cancel'].is_set():
                    raise InterruptedError
                raise RuntimeError('作業逾時，請確認 GPU 和可用記憶體。')
    if proc.returncode:
        tail=output.read_text(encoding='utf8',errors='ignore')[-5000:].lower()
        if any(s in tail for s in ('windows long path', 'winerror 206', 'filename or extension is too long')):
            raise RuntimeError('安裝路徑過長。請將剪輯室重新解壓到較短的路徑，例如 C:/Editor，再按安裝。請保留原資料夾和錄音。')
        for pattern,msg in [('out of memory','顯示記憶體不足，請關閉其他 GPU 工作後重試。'),
                            ('cuda unavailable','未偵測到 CUDA，請確認 NVIDIA 顯示卡及驅動。'),
                            ('invalid voice manifest','錄音清單不符，請逐句檢查音檔和文字。'),
                            ('no space','磁碟空間不足。'),
                            ('no module named','語音環境缺少相依套件，請重新檢查安裝。')]:
            if pattern in tail:
                raise RuntimeError(msg)
        raise RuntimeError('作業未完成，請確認顯示卡和環境。診斷檔位於本機聲音資料夾的 '+output.name)
    if job['cancel'].is_set():
        raise InterruptedError


def _work(job,run,home,python):
    try:
        if job['owner']=='setup':
            import voice_setup
            voice_setup.install(job,run,worker)
            lib.runtime()
        else:
            for phase,n in [('smoke',2),('train',200)]:
                worker(job,[str(python),'-B','-X','utf8','-u',str(lib.ROOT/'voice_fit.py'),str(home),str(run),str(n)],
                       run/(phase+'.log'),7200,n,phase)
                ck=run/phase/f'step_{n:07d}'
                if not all((ck/file).is_file() and (ck/file).stat().st_size for file in ('lora_weights.safetensors','lora_config.json')):
                    raise RuntimeError('訓練未產生可用的權重或設定。')
                if re.search(r': (nan|inf)\b',(run/(phase+'.log')).read_text(encoding='utf8',errors='ignore'),re.I):
                    raise RuntimeError('數值異常，請確認錄音品質後重試。')
            model=dict(run=run.name,reference=lib.digest(run/'reference.wav'),text=job['reference'])
            for f in ('lora_weights.safetensors','lora_config.json'):
                model[f]=lib.digest(ck/f)
            with LOCK:
                if job['cancel'].is_set():
                    raise InterruptedError
                p=lib.get(job['owner'])
                p['model']=model
                modify(p)
        with LOCK:
            job.update(status='done',current=job['steps'])
    except InterruptedError:
        with LOCK:
            job.update(status='cancelled')
    except Exception as e:
        with LOCK:
            job.update(status='failed',error=str(e) if isinstance(e,RuntimeError) else '作業失敗，請確認本機語音環境及可用空間。')


def launch(p=None):
    check_free()
    key=uuid.uuid4().hex
    owner=p['id'] if p else 'setup'
    job=dict(id=key,owner=owner,phase='smoke' if p else 'setup',status='running',
             steps=2 if p else 0,current=0,cancel=threading.Event())
    if p:
        home,python,_=lib.runtime()
        if not p['clips']:
            raise ValueError('請先錄製並確認逐字稿。')
        if shutil.disk_usage(lib.STORE).free<2*1024**3:
            raise ValueError('訓練需要至少 2 GB 可用空間。')
        run=lib.folder(owner)/'runs'/key
        run.mkdir(parents=True)
        rows=[]
        for c in p['clips']:
            src=clip_path(p,c['id'])
            if not src.is_file():
                raise ValueError('有錄音遺失，請重錄。')
            rows.append(dict(audio=src.as_posix(),text=c['text'],duration=c['seconds']))
            if c['id']==p['reference']:
                shutil.copyfile(src,run/'reference.wav')
                job['reference']=c['text']
        if not job.get('reference'):
            raise ValueError('請選擇參考錄音。')
        (run/'manifest.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf8')
    else:
        home=python=None
        run=lib.STORE/'install'/key
        run.mkdir(parents=True)
    JOBS.clear()
    JOBS[key]=job
    threading.Thread(target=_work,args=(job,run,home,python),daemon=True).start()


def act(d):
    op=d.get('op')
    with LOCK:
        ident=d.get('id')
        if op=='new':
            name=string(d.get('name'),32)
            if any(p['name'].casefold()==name.casefold() for p in state()['profiles']) or name==voice_worker.LABEL:
                raise ValueError('音色名稱已存在，請換一個名稱。')
            ident=uuid.uuid4().hex
            p=dict(id=ident,name=name,revision=1,clips=[],reference=None)
            lib.save(lib.STORE/'profiles'/ident/'profile.json',p)
        elif op=='cancel':
            job=JOBS.get(ident)
            if not job or job['status']!='running' or job['owner']=='setup':
                raise ValueError('這項工作已結束或無法取消。')
            job['cancel'].set()
        elif op=='setup' and d.get('confirm') is True:
            if state()['runtime']:
                raise ValueError('已有語音環境，不需重複安裝。')
            launch()
        elif op=='activate':
            check_free()
            if d.get('previous')!=lib.selected():
                raise ValueError('使用中的音色已改變，請重新開啟。')
            if ident!='legacy':
                p=lib.get(ident)
                if not p.get('model'):
                    raise ValueError('尚未完成訓練。')
            voice_worker.profile(ident)
            lib.save(lib.STORE/'current.json',{'id':ident})
        else:
            p=lib.get(ident)
            if p['revision']!=d.get('revision'):
                raise ValueError('錄音已在另一個視窗更新，請重新開啟。')
            if p.get('model') or any(j['owner']==ident and j['status']=='running' for j in JOBS.values()):
                raise ValueError('此音色已完成或正在訓練，請建立新的音色。')
            if op=='train' and d.get('confirm') is True:
                launch(p)
            elif op=='record' and d.get('reviewed') is True:
                add_recording(p,d)
            elif op in ('reference','remove','edit'):
                c=next((c for c in p['clips'] if c['id']==d.get('clip')),None)
                if c is None:
                    raise ValueError('找不到這段錄音。')
                if op=='reference':
                    p['reference']=c['id']
                if op=='edit':
                    c['text']=string(d.get('text'),150)
                if op=='remove':
                    p['clips'].remove(c)
                    if p['reference']==c['id']:
                        p['reference']=p['clips'][0]['id'] if p['clips'] else None
                modify(p)
                if op=='remove':
                    clip_path(p,c['id']).unlink(missing_ok=True)
            else:
                raise ValueError('請先核對錄音和操作。')
        return dict(**state(),id=ident)


def serve(handler,path):
    try:
        if path==PREFIX+'state':
            return handler.respond(200,state())
        if path.startswith(PREFIX+'audio/'):
            owner,key=path.split('/')[-2:]
            p=lib.get(owner)
            if any(c['id']==key for c in p['clips']):
                return handler.send_file(clip_path(p,key),ranges=True,mime='audio/wav')
        return handler.respond(404,{'error':'找不到錄音。'})
    except (ValueError,OSError):
        return handler.respond(404,{'error':'無法讀取本機錄音。'})
