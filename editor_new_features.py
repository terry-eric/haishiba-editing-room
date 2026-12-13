"""Local transcription and QA integration for the live editor."""
import copy
import math
from pathlib import Path
import threading

from local_asr import availability, start_transcription, transcription_status
from quality_check import start_quality_check, quality_check_status
from subtitle_binding import bind_text, _source_to_timeline

_context = {}
_context_lock = threading.Lock()

def _guard(b, request):
    if not isinstance(request.get('project_id'), str) or type(request.get('revision')) is not int:
        raise ValueError('請提供目前專案與版本')
    b.MANAGER.check(request)

def begin_transcription(b, request):
    with b.LOCK:
        _guard(b, request)
        clip = copy.deepcopy(b.find(b.PROJECT['clips'], request.get('clip_id')))
        media = copy.deepcopy(b.find(b.PROJECT['media'], clip['media_id']))
        if clip.get('playback_mode', 'normal') != 'normal':
            raise ValueError('請選擇正常播放的有聲片段進行辨識')
        project_id, revision = b.MANAGER.current_id, b.MANAGER.revision
        job = start_transcription(media, project_id, b.ffmpeg_path(), clip['in'], clip['out'], request.get('device', 'cpu'))
        with _context_lock:
            _context[job['job_id']] = {'project_id':project_id, 'revision':revision, 'clip':clip, 'media':media}
        return job

def apply_transcription(b, request):
    with b.LOCK:
        _guard(b, request)
        job_id = request.get('job_id')
        with _context_lock:
            ctx = copy.deepcopy(_context.get(job_id))
        if not ctx: raise ValueError('找不到辨識工作，請重新辨識')
        if ctx['project_id'] != b.MANAGER.current_id or ctx['revision'] != b.MANAGER.revision:
            raise ValueError('辨識後專案已變更，請重新辨識以免字幕錯位')
        job = transcription_status(job_id)
        if job['status'] != 'completed': raise ValueError('辨識尚未完成')
        clip = b.find(b.PROJECT['clips'], ctx['clip']['id'])
        media = b.find(b.PROJECT['media'], ctx['media']['id'])
        if clip != ctx['clip'] or media != ctx['media']: raise ValueError('來源片段已變更，請重新辨識')
        stat = Path(media['path']).stat()
        fp = job['result']['source_fingerprint']
        if stat.st_size != fp['size'] or stat.st_mtime_ns != fp['mtime_ns']:
            raise ValueError('來源檔案已變更，請重新辨識')
        segments = request.get('segments')
        if not isinstance(segments, list) or not 1 <= len(segments) <= 10000:
            raise ValueError('請選擇要加入的字幕')
        cues = []
        original = job['result']['segments']
        for seg in segments:
            if not isinstance(seg, dict): raise ValueError('字幕格式無效')
            # ASR timestamps and the review UI use millisecond precision;
            # source in/out may have finer precision. Accept only the tiny
            # rounding margin already allowed by the UI, then clamp it to the
            # exact clip interval before mapping to timeline time.
            a=b.num(seg.get('start'),clip['in']-.001,clip['out']+.001,'來源字幕起點')
            z=b.num(seg.get('end'),clip['in']-.001,clip['out']+.001,'來源字幕終點')
            a=max(clip['in'],min(clip['out'],a))
            z=max(clip['in'],min(clip['out'],z))
            if z <= a: raise ValueError('字幕終點必須晚於起點')
            start, end = sorted((_source_to_timeline(clip,a),_source_to_timeline(clip,z)))
            if end-start < .05: raise ValueError('字幕太短，請至少保留 0.05 秒')
            review=seg.get('needs_review',True)
            if type(review) is not bool: raise ValueError('校對狀態無效')
            t={'id':b.uid(),'text':seg.get('text'),'start':start,'duration':end-start,'x':.5,'y':.82,
               'size':48,'color':'#ffffff','font_id':b.default_font(),'outline_width':0,'outline_color':'#000000',
               'box_color':'#000000','box_opacity':0,'shadow_enabled':True,'shadow_color':'#000000',
               'shadow_opacity':.9,'shadow_blur':3,'shadow_offset_x':2,'shadow_offset_y':2,'shadow_layers':2,
               'needs_review':review,'text_role':'caption'}
            index=seg.get('index')
            if review and type(index) is int and 0 <= index < len(original):
                source=original[index]
                t['review_reasons']=source.get('review_reasons',[])
                if seg.get('text') == source.get('text'):
                    t['uncertain_words']=source.get('uncertain_words',[])
                else:
                    t['review_reasons']=['文字已修改，請對照原音校對']
            b.validate_text(t)
            cues.append(bind_text(t,clip))
        backup=copy.deepcopy(b.PROJECT); history=b.MANAGER.capture()
        try:
            b.PROJECT['texts'].extend(cues)
            b.save(); b.MANAGER.record(backup,b.PROJECT)
        except Exception:
            b.PROJECT=backup; b.MANAGER.restore(history); raise
        with _context_lock: _context.pop(job_id,None)
        return {'project':b.view(),'count':len(cues)}

def begin_quality_check(b, request):
    with b.LOCK:
        _guard(b, request)
        # PROJECT intentionally omits derived UI fields. Quality checking needs
        # the current duration; without it every normal project was rejected as
        # an empty timeline before the worker could start.
        selection = {key: request[key] for key in ('output_width', 'output_height', 'output_fit',
                     'range_start', 'range_end') if key in request}
        view=b.view()
        if 'delivery_rotation' in request:
            view['output_rotation']=b.validate_output_rotation(request['delivery_rotation'])
        args = (view, b.MANAGER.current_id, b.MANAGER.revision)
        return start_quality_check(*args, selection) if selection else start_quality_check(*args)
