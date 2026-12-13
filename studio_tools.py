"""Project-scoped shot review and preflight. No path arguments from clients."""
import collections, copy, hashlib, json, subprocess, sys, tempfile, threading, time
from pathlib import Path
from PIL import ImageFont

events = collections.deque(maxlen=160)
render_slot = threading.Lock()

def fingerprint(p):
    used = {c['media_id'] for c in p['clips']}
    doc = {k:p.get(k) for k in ('clips','texts','width','height','fps','output_rotation','global_grade')}
    doc['sources'] = [(m['id'],m['path']) for m in p['media'] if m['id'] in used]
    return hashlib.sha256(json.dumps(doc,sort_keys=True).encode()).hexdigest()

def validate(p):
    s = p.get('studio',{})
    if not isinstance(s,dict) or len(json.dumps(s,ensure_ascii=False))>500000:
        raise ValueError('製作台資料格式或容量不符')
    for group in ('shots','roles'):
        if not isinstance(s.get(group,{}),dict): raise ValueError('無效的製作台清單')
        for row in s.get(group,{}).values():
            if not isinstance(row,dict) or not all(isinstance(v,str) and len(v)<=2000 for v in row.values()):
                raise ValueError('製作台欄位須為文字，每欄最多 2000 字')
    for k in ('music','final'):
        if not isinstance(s.get(k,''),str): raise ValueError('製作台識別碼無效')

def protect(old,new):
    locked = {k for k,v in old.get('studio',{}).get('shots',{}).items() if v.get('status')=='鎖定'}
    if locked:
        after = {c['id']:c for c in new['clips']}
        if any(c['id'] in locked and c!=after.get(c['id']) for c in old['clips']):
            raise ValueError('已鎖定的分鏡無法修改，請先在製作台解除鎖定')

def record(b, old, action, source):
    if not isinstance(old,dict) or old==b.PROJECT: return
    changed=[]
    for group in ('clips','texts'):
        left={c['id']:c for c in old[group]}
        right={c['id']:c for c in b.PROJECT[group]}
        for key in sorted(left.keys()|right.keys()):
            if left.get(key)!=right.get(key):
                changed.extend(r[key]['start'] for r in (left,right) if key in r)
    events.append(dict(project=b.MANAGER.current_id,revision=b.MANAGER.revision,
                       at=time.strftime('%H:%M:%S'),action=str(action)[:120],source=source,
                       point=min(changed) if changed else None))

def edit(b,d):
    p=b.PROJECT
    s=p.setdefault('studio',{})
    op=d.get('op')
    key=d.get('id','')
    if op=='final':
        s['final']=fingerprint(p)
    elif op=='music':
        if key:
            c=b.find(p['clips'],key)
            if b.find(p['media'],c['media_id'])['type']!='audio': raise ValueError('請選擇音訊片段')
        s['music']=key
    elif op in ('shots','roles'):
        if not isinstance(key,str) or not key.strip() or len(key)>120: raise ValueError('請填寫名稱')
        if op=='shots': b.find(p['clips'],key)
        entries=s.setdefault(op,{})
        if d.get('value') is None: entries.pop(key,None)
        else: entries[key]=d['value']
    elif op=='restore':
        snap=b.read_checkpoint(b.DATA,b.MANAGER.current_id,d.get('checkpoint'))['project']
        original=b.find(snap['clips'],key)
        current=b.find(p['clips'],key)
        media=b.find(p['media'],original['media_id'])
        if b.find(snap['media'],media['id'])['path']!=media['path'] or not Path(media['path']).is_file():
            raise ValueError('檢查點來源已變更或離線')
        restored=copy.deepcopy(original)
        b.validate_clip(restored,media)
        p['texts']=b.sync_clip_bindings(p['texts'],current,restored)
        current.clear()
        current.update(restored)
    elif op=='layers':
        ops=d.get('items')
        if not isinstance(ops,list) or not 1<=len(ops)<=500: raise ValueError('圖層操作數量無效')
        for item in ops:
            if not isinstance(item,dict) or item.get('action') not in ('add_text','update_text','update_clip','global_grade','add_clip'):
                raise ValueError('不支援的圖層操作')
            b.apply_edit(item)
    else: raise ValueError('未知的製作台操作')
    validate(p)

def text_checks(b,p):
    w,h=p['width'],p['height']
    seen=set()
    boxes=[]
    fonts={}
    for t in sorted(p['texts'],key=lambda t:t['start']):
        if t.get('binding_hidden') or not t.get('opacity',1): continue
        try:
            key=t.get('font_id') or b.default_font(),t['size']
            if key not in fonts: fonts[key]=ImageFont.truetype(str(b.font_path(key[0])),key[1])
            font=fonts[key]
            lines=t['text'].splitlines() or ['']
            tw=max(font.getlength(line) for line in lines)
            th=t['size']*len(lines)
        except Exception:
            seen.add('請檢查字型 '+str(t.get('font_id','')))
            continue
        x=(w-tw)*t['x']
        y=(h-th)*t['y']
        start=t['start']
        if x<0 or y<0 or x+tw>w+.1 or y+th>h+.1:
            seen.add(f'{start:.2f}s 文字可能超出畫面')
        boxes=[r for r in boxes if r[0]>start+.001]
        if any(x<r[3] and y<r[4] and x+tw>r[1] and y+th>r[2] for r in boxes):
            seen.add(f'{start:.2f}s 文字框可能重疊')
        boxes.append((start+t['duration'],x,y,x+tw,y+th))
        if len(seen)>=15: break
    return sorted(seen)

def check(b,p):
    validate(p)
    s=p.get('studio',{})
    end=b.duration(p)
    tol=1/max(1,p['fps'])+.001
    finish=lambda c:c['start']+b.clip_duration(c)
    media={m['id']:m for m in p['media']}
    warnings=[]
    tracks=[]
    music=[]
    visual=[]
    counts=collections.Counter((t.get('binding') or {}).get('clip_id') for t in p['texts'])
    for c in p['clips']:
        m=media.get(c['media_id'])
        if not m or not Path(m['path']).is_file():
            warnings.append('素材離線 '+(m['name'] if m else c['media_id']))
        if not m: continue
        if m['type']=='audio':
            music.append(c)
            tracks.append(dict(id=c['id'],name=m['name'],end=round(finish(c),3),fade=c.get('audio_fade_out',0),track=c['track']))
        else: visual.append(c)
    for obj in [p.get('global_grade',{})]+p['clips']:
        path=obj.get('lut_path')
        if path and not Path(path).is_file(): warnings.append('找不到 LUT '+Path(path).name)
    main=next((c for c in music if c['id']==s.get('music')),None)
    if s.get('music') and not main: warnings.append('原本指定的配樂已移除，請重新選擇')
    if not main and music: main=max(music,key=lambda c:(counts[c['id']],b.clip_duration(c)))
    last=max(visual,key=finish,default=None)
    if main:
        if not main.get('volume',1): warnings.append('配樂已靜音')
        gap=end-finish(main)
        if gap>tol: warnings.append(f'主配樂提早 {gap:.2f} 秒結束，請單獨試聽原曲')
        if not main.get('audio_fade_out'): warnings.append('配樂未設定淡出，請確認來源')
    else: warnings.append('沒有獨立配樂軌，請確認原音')
    if not last or end-finish(last)>tol: warnings.append('最後一鏡未覆蓋片尾')
    elif not last.get('video_fade_out'): warnings.append('末鏡未設淡出，請確認是否已烘焙')
    elif main and abs(finish(last)-last['video_fade_out']-finish(main)+main.get('audio_fade_out',0))>tol:
        warnings.append('末鏡與配樂淡出起點有落差')
    if s.get('final') and s['final']!=fingerprint(p): warnings.append('目前內容與定稿標記不同')
    warnings.extend(text_checks(b,p))
    issues=b.subtitle_boundary_warnings(p)['warnings']
    if issues: warnings.append(f'字幕切點提醒 {len(issues)} 筆，詳見品質檢查')
    return dict(warnings=list(dict.fromkeys(warnings)),tracks=tracks,main=main['id'] if main else '',
                end=round(end,3),dimensions=b.project_output_size(p),marked=bool(s.get('final')),
                last=round(finish(last),3) if last else None)

def request(b,d):
    with b.LOCK:
        if type(d.get('revision'))!=int or not d.get('project_id'): raise ValueError('缺少專案版本')
        b.MANAGER.check(d)
        if d.get('op')=='status':
            return dict(history=[e for e in reversed(events) if e['project']==b.MANAGER.current_id][:40],
                        export=b.EXPORT.get('status'),revision=b.MANAGER.revision)
        if d.get('checkpoint'):
            snapshot=b.read_checkpoint(b.DATA,b.MANAGER.current_id,d['checkpoint'])['project']
            p,missing=b.validate_imported_project(snapshot,rename_import=False)
            if missing: raise ValueError('檢查點有離線素材')
        else: p=copy.deepcopy(b.PROJECT)
    if d.get('op')=='check': return check(b,p)
    if d.get('op')!='preview': raise ValueError('無效的製作台請求')
    center=b.num(d.get('time'),0,86400,'預覽時間')
    a=max(0,center-3)
    z=min(b.duration(p),center+3)
    if z-a<.05: raise ValueError('此版本沒有可預覽的區段')
    w,h=b.project_output_size(p)
    if not render_slot.acquire(False): raise ValueError('正在產生其他預覽，請稍後重試')
    try:
        with tempfile.TemporaryDirectory(prefix='ride-ab-') as folder:
            src=Path(folder)/'project.json'
            target=Path(folder)/'shot.mp4'
            src.write_text(json.dumps(dict(project=p,selection=dict(range_start=a,range_end=z,output_width=w,output_height=h))),encoding='utf8')
            proc=subprocess.run([sys.executable,str(b.ROOT/'quality_check.py'),'--render',str(src),str(target)],
                capture_output=True,timeout=180,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if proc.returncode: raise ValueError('預覽失敗 '+proc.stderr.decode('utf8','replace')[-320:])
            return target.read_bytes()
    finally: render_slot.release()
