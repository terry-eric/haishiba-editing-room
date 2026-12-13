"""Validated timeline motion relationships shared by export and preview."""
from __future__ import annotations

def _duration(clip):
    if clip.get('playback_mode')=='freeze': return clip.get('freeze_duration',2)
    if clip.get('speed_curve'):
        from speed_curve import duration
        return duration(clip['speed_curve'])
    return (clip['out']-clip['in'])/clip.get('speed',1)

def validated_keyframes(value, duration):
    if not isinstance(value,list) or len(value)>32: raise ValueError('關鍵影格需為最多 32 筆的清單')
    result=[]
    for k in value:
        if not isinstance(k,dict): raise ValueError('關鍵影格格式無效')
        v={}
        for name,low,high,default in [('time',0,duration,None),('x',-1,1,0),('y',-1,1,0),('opacity',0,1,1)]:
            try: x=float(k.get(name,default))
            except (ValueError,TypeError): raise ValueError('關鍵影格數值無效')
            if not low<=x<=high: raise ValueError('關鍵影格數值超出範圍')
            v[name]=x
        if 'zoom' in k:
            zoom=float(k['zoom'])
            if not .1<=zoom<=2: raise ValueError('圖層比例須介於 0.1 到 2')
            v['zoom']=zoom
        result.append(v)
    if any('zoom' in k for k in result):
        for k in result: k.setdefault('zoom',1.)
    result.sort(key=lambda k:k['time'])
    if any(a['time']==b['time'] for a,b in zip(result,result[1:])):raise ValueError('關鍵影格時間不可重複')
    return result

def keyframe_expr(keys, key, time_var):
    """A linear interpolation expression using FFmpeg's expression language."""
    if not keys:return '1' if key=='opacity' else '0'
    expr=f'{keys[-1][key]:.10g}'
    for a,b in reversed(list(zip(keys,keys[1:]))):
        av,bv=a[key],b[key];t0,t1=a['time'],b['time']
        linear=f'({av:.10g}+({bv-av:.10g})*(({time_var})-{t0:.10g})/{t1-t0:.10g})'
        expr=f'if(lt(({time_var}),{t1:.10g}),{linear},{expr})'
    return f'if(lt(({time_var}),{keys[0]["time"]:.10g}),{keys[0][key]:.10g},{expr})'


def dissolve_links(project):
    """Map an incoming clip to its overlapping predecessor and duration.

    A dissolve occupies the start of the incoming clip and must be covered by
    exactly one earlier visual clip on the same track. Three-way overlaps are
    rejected rather than producing an ambiguous composite.
    """
    media = {m['id']:m for m in project['media']}
    visual = [c for c in project['clips'] if media[c['media_id']]['type'] != 'audio']
    links = {}
    for c in visual:
        duration = float(c.get('transition_in',0) or 0)
        if not duration: continue
        start = c['start']
        predecessors = [p for p in visual if p['id'] != c['id'] and p['track']==c['track']
                        and p['start'] < start and p['start']+_duration(p) >= start+duration-1e-7]
        if len(predecessors) != 1:
            raise ValueError('交叉溶接需要同軌恰好一個前一片段完整覆蓋轉場時間')
        predecessor=predecessors[0]
        blockers=[p for p in visual if p['id'] not in (c['id'],predecessor['id']) and p['track']==c['track']
                  and p['start'] < start+duration and p['start']+_duration(p)>start]
        if blockers: raise ValueError('交叉溶接區間不可同時有第三個畫面片段')
        if any(link['previous_id']==predecessor['id'] for link in links.values()):
            raise ValueError('同一片段只可作為一個交叉溶接的前段')
        links[c['id']]={'previous_id':predecessor['id'], 'start':start, 'duration':duration}
    return links
