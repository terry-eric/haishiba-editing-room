"""Bind captions to a clip's source time without touching media files.

The saved source interval survives clip moves, trims and speed changes. A
caption wholly trimmed out stays in the project as hidden, so extending the
clip can recover it. Existing captions without a binding are left unchanged.
"""
from __future__ import annotations

import copy
import heapq
import math
from bisect import bisect_right

from speed_curve import duration as curve_duration, integrated

_EPS = 1e-7
_MIN_CUE = 0.05


def clip_duration(clip):
    if clip.get('playback_mode', 'normal') == 'freeze':
        return float(clip.get('freeze_duration', 2))
    if clip.get('speed_curve'):
        return curve_duration(clip['speed_curve'])
    return (float(clip['out']) - float(clip['in'])) / float(clip.get('speed', 1))


def _curve_elapsed(points, source_pos):
    """Integrate the piecewise-linear speed curve up to source_pos."""
    elapsed = 0.0
    for first, last in zip(points, points[1:]):
        span = float(last['time']) - float(first['time'])
        part = min(max(source_pos - float(first['time']), 0.0), span)
        if part > 0:
            first_speed = float(first['speed'])
            end_speed = first_speed + (float(last['speed']) - first_speed) * part / span
            elapsed += integrated(first_speed, end_speed, part)
        if source_pos <= float(last['time']):
            break
    return elapsed


def _curve_source(points, elapsed):
    """Invert the exact piecewise speed integral without numerical sampling."""
    for first, last in zip(points, points[1:]):
        span = float(last['time']) - float(first['time'])
        first_speed = float(first['speed'])
        slope = (float(last['speed']) - first_speed) / span
        segment = integrated(first_speed, float(last['speed']), span)
        if elapsed <= segment + _EPS:
            local = elapsed * first_speed if abs(slope) < 1e-10 else first_speed * math.expm1(slope * elapsed) / slope
            return float(first['time']) + min(max(local, 0.0), span)
        elapsed -= segment
    return float(points[-1]['time'])


def _timeline_to_source(clip, timeline_time):
    offset = min(max(float(timeline_time) - float(clip['start']), 0.0), clip_duration(clip))
    if clip.get('speed_curve'):
        return float(clip['in']) + _curve_source(clip['speed_curve'], offset)
    if clip.get('playback_mode', 'normal') == 'reverse':
        return float(clip['out']) - offset * float(clip.get('speed', 1))
    return float(clip['in']) + offset * float(clip.get('speed', 1))


def _source_to_timeline(clip, source_time):
    if clip.get('speed_curve'):
        offset = _curve_elapsed(clip['speed_curve'], source_time - float(clip['in']))
    elif clip.get('playback_mode', 'normal') == 'reverse':
        offset = (float(clip['out']) - source_time) / float(clip.get('speed', 1))
    else:
        offset = (source_time - float(clip['in'])) / float(clip.get('speed', 1))
    return float(clip['start']) + offset


def validate_binding(value):
    """Validate persisted binding data and return a normalized independent copy."""
    if not isinstance(value, dict) or not isinstance(value.get('clip_id'), str) or not value['clip_id']:
        raise ValueError('字幕綁定的片段識別碼無效')
    kind = value.get('kind')
    keys = ('source_start', 'source_end') if kind == 'source' else ('offset_start', 'offset_end') if kind == 'freeze' else None
    if keys is None or set(value) != {'clip_id', 'kind', *keys}:
        raise ValueError('字幕綁定格式無效')
    try:
        start, end = (float(value[key]) for key in keys)
    except (TypeError, ValueError):
        raise ValueError('字幕綁定時間無效') from None
    if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start or end > 86400:
        raise ValueError('字幕綁定時間無效')
    return {'clip_id': value['clip_id'], 'kind': kind, keys[0]: start, keys[1]: end}


def bind_text(text, clip):
    """Bind a fully contained cue to the original source interval in a clip.

    Returns a new cue. Call again after the user directly edits start/duration.
    """
    result = copy.deepcopy(text)
    start, end = float(text['start']), float(text['start']) + float(text['duration'])
    clip_start = float(clip['start'])
    clip_end = clip_start + clip_duration(clip)
    if start < clip_start - _EPS or end > clip_end + _EPS or end <= start:
        raise ValueError('字幕須完整位於選取片段內，請先調整字幕時間')
    if clip.get('playback_mode', 'normal') == 'freeze':
        binding = {'clip_id': clip['id'], 'kind': 'freeze',
                   'offset_start': max(0.0, start - clip_start),
                   'offset_end': min(clip_duration(clip), end - clip_start)}
    else:
        first, last = sorted((_timeline_to_source(clip, start), _timeline_to_source(clip, end)))
        binding = {'clip_id': clip['id'], 'kind': 'source', 'source_start': first, 'source_end': last}
    result['binding'] = validate_binding(binding)
    result['binding_hidden'] = False
    return result


def unbind_text(text):
    """Detach without moving or deleting the visible text."""
    if text.get('binding_hidden'):
        raise ValueError('字幕目前已被裁出，請先延長片段或刪除字幕')
    result = copy.deepcopy(text)
    result.pop('binding', None)
    result.pop('binding_hidden', None)
    return result


def _sync_text(text, clip):
    binding = validate_binding(text['binding'])
    if binding['clip_id'] != clip['id']:
        return copy.deepcopy(text)
    is_freeze = clip.get('playback_mode', 'normal') == 'freeze'
    if (binding['kind'] == 'freeze') != is_freeze:
        raise ValueError('片段有綁定字幕，請先解除綁定再切換定格模式')
    if is_freeze:
        first = max(0.0, binding['offset_start'])
        last = min(clip_duration(clip), binding['offset_end'])
        start, end = float(clip['start']) + first, float(clip['start']) + last
    else:
        first = max(float(clip['in']), binding['source_start'])
        last = min(float(clip['out']), binding['source_end'])
        if last <= first:
            start = end = float(clip['start'])
        else:
            start, end = sorted((_source_to_timeline(clip, first), _source_to_timeline(clip, last)))
    result = copy.deepcopy(text)
    result['binding'] = binding
    if end - start < _MIN_CUE - _EPS:
        result['binding_hidden'] = True
    else:
        result['start'], result['duration'] = start, end - start
        result['binding_hidden'] = False
    return result


def sync_clip_bindings(texts, old_clip, new_clip):
    """Reposition only cues bound to this clip; do not mutate inputs."""
    if old_clip['id'] != new_clip['id']:
        raise ValueError('無法同步不同片段的字幕')
    return [_sync_text(t, new_clip) if t.get('binding', {}).get('clip_id') == new_clip['id'] else copy.deepcopy(t)
            for t in texts]


def rebase_clip_bindings(texts, old_clip, new_clip, media_duration):
    """Keep caption timing when an equal-length range is mapped onto new media."""
    shifted = copy.deepcopy(texts)
    shift = new_clip['in'] - old_clip['in']
    for text in shifted:
        binding = text.get('binding')
        if not binding or binding['clip_id'] != new_clip['id'] or binding['kind'] != 'source':
            continue
        binding['source_start'] += shift
        binding['source_end'] += shift
        if binding['source_start'] < -_EPS or binding['source_end'] > media_duration + _EPS:
            raise ValueError('已綁定的字幕超出新素材範圍，請另選入點或先處理該字幕')
        binding['source_start'] = max(0, binding['source_start'])
        binding['source_end'] = min(media_duration, binding['source_end'])
    return sync_clip_bindings(shifted, old_clip, new_clip)


def split_clip_bindings(texts, old_clip, left_clip, right_clip, make_id):
    """Split crossing cues with independent IDs, preserving unbound captions."""
    result = []
    for text in texts:
        if text.get('binding', {}).get('clip_id') != old_clip['id']:
            result.append(copy.deepcopy(text))
            continue
        binding = validate_binding(text['binding'])
        if binding['kind'] == 'freeze':
            boundary = float(right_clip['start']) - float(old_clip['start'])
            first, last = binding['offset_start'], binding['offset_end']
            parts = [(left_clip, max(first, 0), min(last, boundary), 0.0),
                     (right_clip, max(first, boundary), min(last, clip_duration(old_clip)), boundary)]
            names = ('offset_start', 'offset_end')
        else:
            first, last = binding['source_start'], binding['source_end']
            parts = [(left_clip, max(first, float(left_clip['in'])), min(last, float(left_clip['out'])), 0.0),
                     (right_clip, max(first, float(right_clip['in'])), min(last, float(right_clip['out'])), 0.0)]
            names = ('source_start', 'source_end')
        created = []
        for clip, start, end, offset in parts:
            if end - start <= _EPS:
                continue
            item = copy.deepcopy(text)
            item['binding'] = {'clip_id': clip['id'], 'kind': binding['kind'], names[0]: start-offset, names[1]: end-offset}
            item = _sync_text(item, clip)
            if created:
                item['id'] = make_id()
            created.append(item)
        if not created:
            # Preserve a cue hidden before splitting on the side nearest its
            # original source interval, so extending that side can recover it.
            item = copy.deepcopy(text)
            if binding['kind'] == 'freeze':
                boundary = float(right_clip['start']) - float(old_clip['start'])
                target = right_clip if binding['offset_start'] >= boundary else left_clip
                if target is right_clip:
                    item['binding']['offset_start'] -= boundary
                    item['binding']['offset_end'] -= boundary
            else:
                below = binding['source_end'] <= float(old_clip['in'])
                reverse = old_clip.get('playback_mode', 'normal') == 'reverse'
                target = (right_clip if reverse else left_clip) if below else (left_clip if reverse else right_clip)
            item['binding']['clip_id'] = target['id']
            created.append(_sync_text(item, target))
        result.extend(created)
    return result


def remove_clip_bindings(texts, clip_id):
    """Remove associated cues with the clip; the project undo restores both."""
    return [copy.deepcopy(t) for t in texts if t.get('binding', {}).get('clip_id') != clip_id]


def is_caption(text):
    role = text.get('text_role')
    if role is not None:
        return role == 'caption'
    if 'binding' in text or 'needs_review' in text or 'y' not in text:
        return True
    # Legacy projects did not store a role. Match the subtitle layouts shipped
    # with the editor, including older SRT cues that used plain text defaults.
    centered = abs(float(text.get('x', .5)) - .5) < .08
    y = float(text['y'])
    return centered and (y >= .8 or
        (abs(y - .1) < _EPS and text.get('size', 48) == 48 and text.get('outline_width', 2) == 2))


def _visual_source_changes(clips):
    """Find the actual moments when the uppermost visible source changes."""
    starts, active, prior = [], [], None
    ends = [float(c['start']) + clip_duration(c) for c in clips]
    points = sorted(set(ends).union(float(c['start']) for c in clips))
    index = 0
    for time in points:
        while index < len(clips) and float(clips[index]['start']) <= time + _EPS:
            c = clips[index]
            heapq.heappush(active, (-int(c.get('track', 0)), -float(c['start']), -index))
            index += 1
        while active and ends[-active[0][2]] <= time + _EPS:
            heapq.heappop(active)
        clip = clips[-active[0][2]] if active else None
        if clip is None or prior is None or clip['media_id'] != prior['media_id']:
            if clip is not None or prior is not None:
                starts.append((time, clip))
        prior = clip
    return starts


def subtitle_boundary_warnings(project, max_warnings=500, scope=None):
    """Flag visual captions extending over a cut. Audio-bound cues follow speech or music."""
    media = {item['id']: item for item in project.get('media', [])}
    clips = sorted((c for c in project.get('clips', [])
                    if media.get(c.get('media_id'), {}).get('type') in ('video', 'image')),
                   key=lambda c: (float(c['start']), int(c.get('track', 0))))
    audio_clips = {c['id'] for c in project.get('clips', [])
                   if media.get(c.get('media_id'), {}).get('type') == 'audio'}
    captions = sorted((t for t in project.get('texts', [])
                       if not t.get('binding_hidden') and is_caption(t)
                       and (t.get('binding') or {}).get('clip_id') not in audio_clips),
                      key=lambda t: float(t['start']))
    changes = _visual_source_changes(clips)
    starts = [time for time, _ in changes]
    warnings = []
    truncated = False
    for text in captions:
        begin = float(text['start']); end = begin + float(text['duration'])
        next_index = bisect_right(starts, begin + _EPS)
        origin = changes[next_index - 1][1] if next_index else None
        if origin is None:
            continue
        while next_index < len(changes) and starts[next_index] < end - _EPS:
            boundary, other = changes[next_index]
            if other is not None and other['media_id'] != origin['media_id']:
                if scope and not scope[0] <= boundary < scope[1]:
                    next_index += 1
                    continue
                if len(warnings) >= max_warnings:
                    truncated = True
                    break
                warnings.append({'text_id': text['id'], 'clip_id': origin['id'], 'next_clip_id': other['id'],
                                 'time': boundary, 'message': '字幕延續到不同素材的下一個畫面，請檢查是否需要縮短'})
                break
            next_index += 1
        if truncated:
            break
    return {'warnings': warnings, 'truncated': truncated}
