"""Select distinct edit points from local semantic and temporal signals."""

from hashlib import sha256
from editorial_concepts import CONCEPTS, SCENIC, OPEN, SETUP, RIDE, HUMAN, BAD, ROLE

LABELS = list(CONCEPTS)


def clip_candidate(samples, matrix, i):
    at, light, contrast, jump, detail = samples[i]
    delta = matrix[i][0]
    scores = dict(zip(LABELS, matrix[i][1:]))
    prev_scores = dict(zip(LABELS, matrix[i-1][1:])) if i else scores
    prev_jump = samples[i-1][3] if i > 1 else 0.
    gap = at - samples[i-1][0] if i else 1000
    next_gap = samples[i+1][0]-at if i+1<len(samples) else 1000
    neutral = scores['普通備用']
    best_theme = max((lab for lab in LABELS if lab not in BAD and lab!='普通備用'), key=scores.get)
    bad = (contrast < .035 and detail < .022 and (light < .13 or light > .93)) or (
        scores['遮擋模糊'] > max(.264, scores[best_theme] + .026) and detail < .06)
    bonuses = {'開闊感': .010, '騎行自由': .012, '旅途展開': .008, '出發細節': .010, '準備上路': .011,
               '山林': .009, '海岸': .009, '水景': .007, '雪景': .009, '夜色': .007, '地景': .005,
               '街景': .007, '人物互動': .001, '活動現場': .002, '路上動作': -.005}
    qualified = []
    for lab in LABELS[:16]:
        val = scores[lab]
        if val < (.238 if lab in SCENIC|OPEN|SETUP else .244):
            continue
        if val < neutral - (.016 if lab in SCENIC|OPEN else .010):
            continue
        if val < scores[best_theme] - .040:
            continue
        if lab in SETUP and val < scores['路上動作'] - .014:
            continue
        if lab == '騎行自由' and val < scores['路上動作'] - .023:
            continue
        qualified.append(lab)
    top = sorted(qualified, key=lambda lab: scores[lab]+bonuses.get(lab,0), reverse=True)
    chosen = top[0] if top else ('待複看' if bad else '備選')
    extras = []
    if chosen in SCENIC and '開闊感' in top and scores['開闊感'] >= scores[chosen]-.026:
        extras.append('開闊感')
    if chosen == '開闊感':
        scene = next((lab for lab in top if lab in SCENIC and scores[lab] >= scores[chosen]-.026), None)
        if scene:
            extras.append(scene)
    if chosen in SCENIC|OPEN and chosen not in {'夜色','旅途展開'} and '旅途展開' in top and scores['旅途展開'] >= scores[chosen]-.010:
        extras.append('旅途展開')
    if (chosen == '路上動作' and scores['騎行自由'] >= max(.289, scores[chosen] - .026)
            and (scores['旅途展開'] >= .276 or scores['開闊感'] >= .253)):
        extras.append('騎行自由')
    if chosen in OPEN|SETUP|RIDE|HUMAN and i and .24 <= gap <= 15 and .065 <= delta <= .34 and .055 <= jump <= .28 and not bad:
        change = jump-prev_jump
        semantic_rise = scores.get(chosen,0)-prev_scores.get(chosen,0)
        forward = max(scores[k] for k in RIDE) - max(prev_scores[k] for k in RIDE)
        setup_score = max(scores[k] for k in SETUP)
        setup_rise = max(scores[k] - prev_scores[k] for k in SETUP)
        setup_motion = (chosen in RIDE and setup_score >= max(.284, scores[chosen] - .022)
                        and setup_rise >= .013 and change >= .045)
        if (change > .065 and (semantic_rise > .011 or forward > .021)) or (chosen in SETUP and forward > .016 and change > .036) or setup_motion:
            extras.append('動作起勢候選')
    known = scores.get(chosen, neutral)
    rank = known + bonuses.get(chosen,0) + max(0,min(.012,(detail-.045)*.14))
    if '動作起勢候選' in extras:
        rank += .019
    if chosen in SCENIC|OPEN and extras:
        rank += .004
    if chosen in {'備選','待複看'}:
        rank = .185 + min(detail,.10)*.17 - (.10 if bad else 0.)
    elif bad:
        rank -= .045
    return dict(i=i, at=at, chosen=chosen, extras=list(dict.fromkeys(extras)), rank=rank,
                semantic=known, neutral=neutral, bad=bad, delta=delta, gap=gap, next_gap=next_gap)


def decide(meta, matrix, refinements=()):
    samples = meta['samples']
    duration = meta['duration']
    options = [clip_candidate(samples,matrix,i) for i in range(len(samples))]
    by_rank = sorted(options,key=lambda v: (-v['rank'],abs(v['at']-min(2,duration*.30))))
    best = by_rank[0]
    target = 1 if duration <= 12 else 2 if duration <= 42 else 3 if duration <= 110 else min(24, 3+int(duration/50))
    reach = max(4,min(18,duration / max(2, target*1.7)))
    selected = [best]
    for other in by_rank[1:]:
        if len(selected) >= target or other['bad'] or other['chosen'] in {'備選','待複看'}:
            continue
        if other['rank'] < .250:
            continue
        taken = [x for x in selected if abs(x['at']-other['at']) < reach or (
            x['chosen']==other['chosen'] and not ('動作起勢候選' in other['extras'] and '動作起勢候選' not in x['extras'])
            and abs(x['at']-other['at']) < max(reach*1.85, min(64,duration/4)))]
        if not taken:
            selected.append(other)
    # Search the strongest distinct themes as well as the strongest shots overall.
    for family in (SCENIC, OPEN, SETUP, {'動作起勢候選'}, HUMAN):
        if any(({x['chosen'],*x['extras']} & family) for x in selected):
            continue
        spacing = 4 if duration >= 30 else 2.8
        if duration < 12 and family == {'動作起勢候選'}:
            spacing = 1.2
        possible = [x for x in by_rank if not x['bad'] and x['rank'] >= .254 and ({x['chosen'],*x['extras']} & family)
                    and all(abs(x['at']-y['at']) >= spacing for y in selected)]
        if possible:
            selected.append(possible[0])
    adjusted = {row['i']:row['at'] for row in refinements if 'at' in row}
    events = []
    for x in sorted(selected,key=lambda v:v['at']):
        lab, at, extras = x['chosen'], x['at'], x['extras']
        onset = '動作起勢候選' in extras
        refined = onset and x['i'] in adjusted
        if refined:
            at = adjusted[x['i']]
        left, right = (2.2,3.5) if onset or lab in SETUP else (1.7,2.8) if lab in SCENIC|OPEN else (1.0,2.15)
        start, end = max(0.,round(at-left,3)), min(duration,round(at+right,3))
        if end-start < .05:
            start, end = 0.,duration
        tag_list = []
        if lab in SCENIC or set(extras)&SCENIC:
            tag_list.append('風景')
        if lab in OPEN or set(extras)&OPEN:
            tag_list.append('自由感／開闊')
        if lab in SETUP or onset:
            tag_list.append('出發／起勢')
        tag_list.extend([lab,*extras])
        threshold = .273 if lab in SCENIC|OPEN|SETUP else .282
        status = '待複看' if x['bad'] or lab=='待複看' else '優先保留' if (
            lab not in {'備選','待複看'} and x['rank'] >= threshold and x['semantic']>=x['neutral']-.008) else '備選'
        if status == '待複看':
            reason = ROLE['待複看']
        else:
            reason = ROLE[lab] + (' ' + ROLE['動作起勢候選'] if onset else '')
            if refined:
                reason += ' 已在局部密集取樣中定位動勢轉變。'
            if status=='備選' and lab!='備選':
                reason += ' 畫面分類待核。'
        name = ' · '.join([status,lab,*extras]) if lab!=status else lab
        event_id = 'ed-' + sha256(f'{round(at * 1000)}\0{lab}'.encode('utf-8')).hexdigest()[:24]
        event = dict(id=event_id,time=at,start=start,end=end,label=name,reason=reason,
                     edited=False,described=False)
        events.append((event, status, list(dict.fromkeys(tag_list)), x))
    return sorted(events,key=lambda x:x[0]['time'])
