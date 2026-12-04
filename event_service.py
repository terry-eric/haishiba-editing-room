"""Project-owned footage events and bounded background scans."""
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
from uuid import uuid4

from media_library import _local_existing, _preview_source
from editorial_service import EditorialScans, is_editorial, validate_metadata

VERSION = 1
MAX_MARKERS = 512
FIELDS = {'time', 'start', 'end', 'label', 'reason'}
IDENT = re.compile(r'[A-Za-z0-9_-]{1,64}')


def _signature(path):
    stat = path.stat()
    return (os.path.normcase(str(path)), stat.st_size, stat.st_mtime_ns, stat.st_ino)


def source_key(media):
    source = _local_existing(media['path'])
    preview = _preview_source(source, media)
    identity = [_signature(source), _signature(preview),media['duration']]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def vision_profile(enabled):
    if not enabled: return 'disabled'
    from local_vision import model_paths
    try:
        files=[_signature(path) for path in model_paths()]
    except (OSError,ValueError):
        return 'unavailable'
    return hashlib.sha256(json.dumps(files).encode()).hexdigest()


def _event(value, duration):
    if not isinstance(value, dict) or set(value) - FIELDS - {'id','edited','described'}:
        raise ValueError('事件格式無效')
    if not IDENT.fullmatch(str(value.get('id',''))) or not isinstance(value.get('id'),str):
        raise ValueError('事件識別碼無效')
    if type(value.get('edited',False)) != bool or type(value.get('described',False)) != bool:
        raise ValueError('事件編輯狀態無效')
    for field in ('time','start','end'):
        if type(value.get(field)) not in (int,float) or not math.isfinite(value[field]):
            raise ValueError('事件時間須為有限秒數')
    if not 0 <= value['start'] <= value['time'] <= value['end'] <= duration or value['end']-value['start'] < .05-1e-8:
        raise ValueError('事件時間須在建議區段內，且區段至少 0.05 秒')
    for field,limit in [('label',160),('reason',1500)]:
        text = value.get(field)
        if not isinstance(text,str) or len(text)>limit or (field=='label' and not text.strip()):
            raise ValueError('事件名稱或說明無效')
    return dict(value)


def validate_media(media):
    """Called on a detached project-import/checkpoint document."""
    validate_metadata(media)
    if 'events' not in media and 'event_scan' not in media:
        return
    rows = media.get('events',[])
    if media['type']!='video' or not isinstance(rows,list) or len(rows)>MAX_MARKERS:
        raise ValueError('影片事件清單無效')
    events = [_event(row,media['duration']) for row in rows]
    ids = {r['id'] for r in events}
    if len(ids)!=len(rows):
        raise ValueError('事件識別碼重複')
    scan = media.get('event_scan')
    if scan is not None:
        if (not isinstance(scan,dict) or type(scan.get('version'))!=int
                or not isinstance(scan.get('source'),str) or not re.fullmatch(r'[0-9a-f]{64}',scan['source'])
                or type(scan.get('semantic'))!=bool or type(scan.get('count'))!=int or scan['count']!=len(rows)):
            raise ValueError('事件掃描紀錄無效')
        removed=scan.get('removed',[])
        if (not isinstance(removed,list) or len(removed)>MAX_MARKERS
                or any(not isinstance(i,str) or not IDENT.fullmatch(i) or i in ids for i in removed)):
            raise ValueError('略過事件紀錄無效')
    media['events']=events


def sync_scan_count(scan, rows):
    result = {**scan, 'count': len(rows), 'described_count': sum(bool(event.get('described')) for event in rows)}
    if not rows and result.get('semantic'):
        result['semantic_status'] = 'no_events'
    elif result.get('semantic_status') == 'observed' and not result['described_count']:
        result['semantic_status'] = 'technical_only'
    return result


def _change(editor, fn):
    """Caller holds LOCK. Save once with one undo entry, or restore all state."""
    previous = copy.deepcopy(editor.PROJECT)
    history = (list(editor.MANAGER.undo_stack),list(editor.MANAGER.redo_stack),editor.MANAGER.revision)
    try:
        fn()
        if previous != editor.PROJECT:
            editor.MANAGER.record(previous,editor.PROJECT)
            editor.save()
    except Exception:
        editor.PROJECT = previous
        editor.MANAGER.restore(history)
        raise


class Events:
    def __init__(self, editor):
        self.editor = editor
        self.jobs = {}
        self.active = {}
        self.workers = ThreadPoolExecutor(max_workers=1,thread_name_prefix='footage-events')
        self.editorial = EditorialScans(self)

    def _remember(self, owner, media_id, status):
        if len(self.jobs)>=200:
            oldest = next((key for key,v in self.jobs.items() if v['status']!='running'),None)
            if oldest: self.jobs.pop(oldest)
        ident=uuid4().hex
        job=dict(job_id=ident,status=status,project_id=owner,media_id=media_id,
                 progress=100 if status=='completed' else 0)
        self.jobs[ident]=job
        return job

    def status(self, ident):
        with self.editor.LOCK:
            if ident not in self.jobs: raise ValueError('找不到事件掃描工作')
            return self.jobs[ident].copy()

    def _scan(self, media, request):
        editor=self.editor
        semantic=request.get('semantic',True)
        force=request.get('force',False)
        if type(semantic)!=bool or type(force)!=bool: raise ValueError('掃描選項應為布林值')
        owner=editor.MANAGER.current_id
        if owner in self.editorial.active:
            raise ValueError('此專案的毛片篩選正在執行。')
        group=(owner,media['id'])
        source=source_key(media)
        profile=vision_profile(semantic)
        if group in self.active:
            ident,current=self.active[group]
            if current != (source,semantic): raise ValueError('同一素材正在執行其他掃描，請待完成後重試')
            return self.jobs[ident].copy()
        scan=media.get('event_scan',{})
        if not force and all(scan.get(k)==v for k,v in [('version',VERSION),('source',source),('semantic',semantic),('profile',profile)]):
            job=self._remember(*group,'completed')
            job.update(count=len(media.get('events',[])),cached=True)
            return job.copy()
        if len(self.active)>=8: raise ValueError('事件掃描佇列已滿，請稍後再試')
        job=self._remember(*group,'running')
        self.active[group]=(job['job_id'],(source,semantic))
        try:
            self.workers.submit(self._run,job,group,copy.deepcopy(media),source,semantic,profile)
        except Exception:
            self.active.pop(group,None)
            self.jobs.pop(job['job_id'],None)
            raise
        return job.copy()

    def _run(self, job, group, snapshot, source, semantic, profile):
        editor=self.editor
        def progress(done,total=100,*,offset=0,scale=75):
            with editor.LOCK:
                if editor.MANAGER.current_id!=group[0]:
                    raise ValueError('專案已切換，請回原專案重掃')
                job['progress']=min(99,offset+int(scale*max(0,min(1,done/max(1,total)))))
        try:
            from detector import detect
            progress(0)
            ffmpeg=editor.ffmpeg_path()
            rows=detect(snapshot,ffmpeg,progress)
            observed=set()
            if semantic and rows and profile!='unavailable':
                from event_vision import enrich
                before={r['time']:r['reason'] for r in rows}
                rows=enrich(snapshot,ffmpeg,editor.DATA,rows,
                            progress=lambda d,t:progress(d,t,offset=75,scale=24),
                            cancelled=lambda:editor.MANAGER.current_id!=group[0])
                observed={'e'+str(round(r['time']*1000)) for r in rows if r['reason']!=before[r['time']]}
            fresh={}
            for row in rows:
                item={key:row[key] for key in FIELDS}
                # The detector reports milliseconds while containers can report sub-ms duration.
                for field in ('time','end'):
                    if snapshot['duration'] < item[field] <= snapshot['duration']+.00051:
                        item[field]=snapshot['duration']
                item['id']='e'+str(round(row['time']*1000))
                item['described']=item['id'] in observed
                fresh[item['id']]=_event(item,snapshot['duration'])
            with editor.LOCK:
                editor.MANAGER.check({'project_id':group[0]})
                media=editor.find(editor.PROJECT['media'],group[1])
                if source_key(media)!=source: raise ValueError('來源素材已變更，請重新掃描')
                old_scan=media.get('event_scan',{})
                removed=set()
                if old_scan.get('source')==source:
                    removed.update(old_scan.get('removed',[]))
                    for old in media.get('events',[]):
                        if old.get('edited'): fresh[old['id']]=old
                if (media.get('editorial') or {}).get('source') == source:
                    for old in media.get('events', []):
                        if is_editorial(old['id']):
                            fresh[old['id']] = old
                for ident in removed: fresh.pop(ident,None)
                events=sorted(fresh.values(),key=lambda v:(v['time'],v['id']))
                if len(events)>MAX_MARKERS: raise ValueError('事件數量超過上限')
                described=sum(bool(event.get('described')) for event in events)
                if not semantic: status='disabled'
                elif not events: status='no_events'
                elif profile=='unavailable': status='unavailable'
                elif described: status='observed'
                else: status='technical_only'
                scan=dict(version=VERSION,source=source,semantic=semantic,count=len(events),removed=sorted(removed),
                          profile=profile,semantic_status=status,described_count=described)
                _change(editor,lambda:media.update(events=events,event_scan=scan))
                job.update(status='completed',progress=100,count=len(events))
        except Exception as exc:
            with editor.LOCK: job.update(status='failed',error=str(exc)[:500])
        finally:
            with editor.LOCK: self.active.pop(group,None)

    def action(self, request):
        editor=self.editor
        op=request.get('action')
        with editor.LOCK:
            if not isinstance(request.get('project_id'),str) or (op!='list' and type(request.get('revision'))!=int):
                raise ValueError('請提供目前的專案識別碼與版本')
            editor.MANAGER.check(request)
            if op=='editorial_scan': return self.editorial.start(request)
            if op=='editorial_cancel': return self.editorial.cancel(request)
            media=editor.find(editor.PROJECT['media'],request.get('media_id'))
            if media['type']!='video': raise ValueError('請選取影片素材')
            if op=='scan': return self._scan(media,request)
            if op=='list': return {'events':copy.deepcopy(media.get('events',[]))}
            if op not in ('update','delete','add_clip'): raise ValueError('不支援的事件操作')
            rows=media.get('events',[])
            event=editor.find(rows,request.get('event_id'))
            scan=media.get('event_scan',{})
            source_scan = media.get('editorial') if is_editorial(event['id']) else scan
            if source_scan and source_scan.get('source') and source_key(media)!=source_scan['source']:
                raise ValueError('來源素材已變更，請重新找重點')
            if op=='add_clip':
                params={k:request[k] for k in ('project_id','revision','start','track') if k in request}
                return editor.action(dict(params,action='add_clip',media_id=media['id'],
                                          **{'in':event['start'],'out':event['end']}))
            def modify():
                if op=='update':
                    changes=request.get('changes')
                    if not isinstance(changes,dict) or not changes or set(changes)-FIELDS:
                        raise ValueError('事件變更欄位無效')
                    event.update(_event({**event,**changes,'edited':True},media['duration']))
                    rows.sort(key=lambda r:(r['time'],r['id']))
                else:
                    rows.remove(event)
                    if source_scan:
                        removed=source_scan.setdefault('removed',[])
                        if len(removed)>=MAX_MARKERS: raise ValueError('略過事件已達上限')
                        removed.append(event['id'])
                    if scan:
                        media['event_scan']=sync_scan_count(scan,rows)
            _change(editor,modify)
            return {'project':editor.view()}
