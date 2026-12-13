"""Local pre-export candidate checks on an actual, temporary composite render.

No media, thumbnails or frames are returned to the caller. A preview is rendered
in a child process so this task cannot change the active export's status.
"""
from __future__ import annotations

import copy
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import uuid
from collections import deque
from pathlib import Path

import av
import numpy as np

from export_options import assert_local_path, export_range, export_size, project_output_size
from speed_curve import duration as curve_duration
from subtitle_binding import is_caption, subtitle_boundary_warnings

_LOCK = threading.Lock()
_JOBS = {}
_PREVIEWS = {}
_MAX_EVENTS = 200
_MAX_DURATION = 1200
_HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def _clip_duration(clip):
    if clip.get('playback_mode') == 'freeze':
        return float(clip.get('freeze_duration', 2))
    if clip.get('speed_curve'):
        return float(curve_duration(clip['speed_curve']))
    return (float(clip['out']) - float(clip['in'])) / float(clip.get('speed', 1))


def _event(kind, start, end, message, **extra):
    return {'type': kind, 'start': round(float(start), 3), 'end': round(float(end), 3),
            'time': round(float(start), 3), 'message': message, **extra}


def timeline_candidates(project, scope=None):
    """Find potential uncovered picture intervals and overlapping text ranges."""
    media = {m['id']: m for m in project.get('media', [])}
    intervals = []
    total = float(project.get('duration', 0) or 0)
    for clip in project.get('clips', []):
        start = float(clip['start']); end = start + _clip_duration(clip)
        total = max(total, end)
        if media.get(clip.get('media_id'), {}).get('type') in ('video', 'image'):
            intervals.append((start, end))
    for text in project.get('texts', []):
        if text.get('binding_hidden'):
            continue
        total = max(total, float(text['start']) + float(text['duration']))
    first, last = scope or (0.0, total)
    intervals.sort()
    events = []
    end = first
    frame = 1.0 / max(float(project.get('fps', 30)), 1)
    for left, right in intervals:
        if min(left, last) - end > frame / 2:
            events.append(_event('video_gap', end, min(left, last),
                '此區間沒有影像片段，可能是空白或刻意留黑，請播放確認。'))
        end = max(end, right)
    if last - end > frame / 2:
        events.append(_event('video_gap', end, last,
            '此區間沒有影像片段，可能是空白或刻意留黑，請播放確認。'))
    texts = sorted((t for t in project.get('texts', []) if not t.get('binding_hidden') and is_caption(t)),
                   key=lambda t: float(t['start']))
    active = []
    truncated = False
    for text in texts:
        cue_start = float(text['start'])
        start, stop = max(first, cue_start), min(last, cue_start + float(text['duration']))
        if start >= stop:
            continue
        active = [(e, old) for e, old in active if e > start + 1e-6]
        for e, other in active:
            if len(events) >= _MAX_EVENTS:
                truncated = True
                break
            events.append(_event('subtitle_overlap', start, min(e, stop),
                '兩段文字同時顯示，可能是雙語或設計效果，請檢查畫面。',
                text_ids=[other.get('id'), text.get('id')]))
        if truncated: break
        active.append((stop, text))
    if len(events) > _MAX_EVENTS:
        truncated = True
        events = events[:_MAX_EVENTS]
    # Warnings are candidates based on the top visual clip's source identity;
    # the binding helper skips hidden cues and suppresses same-source splits.
    remaining = max(0, _MAX_EVENTS - len(events))
    boundaries = subtitle_boundary_warnings(project, max_warnings=remaining, scope=(first, last))
    for item in boundaries['warnings']:
        events.append(_event('subtitle_cross_shot', item['time'], item['time'],
            item['message'] + '。此判斷以素材與時間為依據，請播放確認。',
            text_ids=[item['text_id']], clip_id=item['clip_id'], next_clip_id=item['next_clip_id']))
    truncated = truncated or boundaries['truncated']
    return events, truncated


def _distance(a, b):
    return float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())


class CadenceScan:
    """Group similar adjacent frames and look for sustained or uneven repetition."""
    def __init__(self, step, emit):
        self.step = step
        self.emit = emit
        self.run = deque(maxlen=10)
        self.start = None
        self.count = 0
        self.uneven_until = 0

    def add(self, time, similar):
        if similar:
            self.count += 1
            return
        self.finish(time)
        self.start = time
        self.count = 1

    def finish(self, time):
        if self.start is None:
            return
        if self.count >= max(4, math.ceil(.23 / self.step)):
            self.emit(_event('sustained_frame', self.start, time,
                '連續畫面幾乎相同，可能是畫面停住或鏡頭靜止。請比對原片與成片。'))
            self.run.clear()
            return
        self.run.append((self.start, self.count))
        if len(self.run) < self.run.maxlen:
            return
        # Even doubling (30→60), and stable 2/3 pulldown, both have repeating
        # run lengths. Allow one sample variation in a short repeated pattern.
        lengths = [size for _, size in self.run]
        regular = any(sum(a != b for a, b in zip(lengths, lengths[period:])) <= 1
                      for period in (1, 2, 3))
        count = sum(length > 1 for length in lengths)
        start = self.run[0][0]
        if not regular and 3 <= count <= 8 and start >= self.uneven_until:
            self.emit(_event('uneven_cadence', start, time,
                '此段有不均勻的重複影格，可能在變速或轉換幀率時顯得卡頓。'))
            self.uneven_until = time


def scan_render(path, expected_duration=None, progress=None):
    """Scan every decoded frame of the rendered proxy; return timestamps only."""
    events = []
    overflow = False
    count = 0
    last_time = 0.0
    ring = deque(maxlen=4)
    dark_start = None
    dark_end = None
    with av.open(str(path)) as container:
        stream = next((s for s in container.streams if s.type == 'video'), None)
        if stream is None:
            raise ValueError('預覽輸出沒有影片畫面')
        fps = float(stream.average_rate or stream.base_rate or 30)
        step = 1 / fps if fps > 0 else 1 / 30

        def add(event):
            nonlocal overflow
            if (events and event['type']=='uneven_cadence' and events[-1]['type']==event['type']
                    and abs(events[-1]['end'] - event['start']) <= step):
                events[-1]['end'] = event['end']
                return
            if len(events) < _MAX_EVENTS:
                events.append(event)
            else:
                overflow = True

        cadence = CadenceScan(step, add)
        for frame in container.decode(stream):
            t = float(frame.pts * frame.time_base) if frame.pts is not None and frame.time_base else count * step
            if not math.isfinite(t): t = count * step
            t = max(0.0, t)
            if count and t - last_time > 2.5 * step:
                add(_event('video_interruption', last_time + step, t,
                    '預覽影格時間出現間隙，可能是畫面中斷，請播放前後內容確認。'))
            sample = frame.reformat(width=64, height=36, format='gray').to_ndarray()
            cadence.add(t, bool(ring and t - last_time <= 2.5 * step and _distance(ring[-1][1], sample) <= .35))
            dark = float(sample.mean()) < 12 and float(np.mean(sample <= 18)) >= .96
            if dark:
                if dark_start is None: dark_start = t
                dark_end = t + step
            elif dark_start is not None:
                add(_event('black_frame', dark_start, dark_end,
                    '偵測到近乎全黑的畫面，可能是暗景、淡入淡出或黑格，請播放確認。'))
                dark_start = dark_end = None
            ring.append((t, sample.copy()))
            if len(ring) >= 3:
                x, y, z = list(ring)[-3:]
                if _distance(x[1], z[1]) < 15 and _distance(x[1], y[1]) >= 48 and _distance(y[1], z[1]) >= 48:
                    add(_event('brief_flash', y[0], y[0] + step,
                        '相鄰畫面間有約一影格的突變，可能是快切、閃光或異常，請播放確認。'))
            if len(ring) == 4:
                a, b, c, d = ring
                if (_distance(a[1], d[1]) < 15 and _distance(b[1], c[1]) < 25
                    and _distance(a[1], b[1]) >= 48 and _distance(c[1], d[1]) >= 48):
                    add(_event('brief_flash', b[0], c[0] + step,
                        '相鄰畫面間有約兩影格的突變，可能是快切、閃光或異常，請播放確認。'))
            count += 1
            last_time = t
            if progress and count % 60 == 0: progress(min(95, 50 + int(45*t/max(expected_duration or t, 1))))
        if dark_start is not None:
            add(_event('black_frame', dark_start, dark_end,
                '偵測到近乎全黑的畫面，可能是暗景、淡入淡出或黑格，請播放確認。'))
        cadence.finish(last_time + step)
    if not count:
        raise ValueError('預覽輸出沒有可解碼的影格')
    if expected_duration and last_time + step < expected_duration - max(.25, 2 * step):
        add(_event('video_interruption', last_time + step, expected_duration,
            '預覽影格早於時間軸結尾停止，請檢查此處並重新輸出驗證。'))
    return events, {'decoded_frames': count, 'fps': round(fps, 3), 'rendered_end': round(last_time + step, 3)}, overflow


def annotate_cadence(events, project):
    """Attach source information to a candidate and skip explicit still holds."""
    media = {m['id']: m for m in project.get('media', [])}
    visual = sorted((c for c in project.get('clips', []) if media.get(c['media_id'], {}).get('type') in ('video','image')),
                    key=lambda c: (c.get('track', 0), c['start']), reverse=True)
    source_rates = {}
    for event in events:
        if event['type'] not in ('sustained_frame', 'uneven_cadence'):
            yield event
            continue
        middle = (event['start'] + event['end']) / 2
        clip = next((c for c in visual if c['start'] <= middle < c['start'] + _clip_duration(c)), None)
        if clip is None:
            continue
        source = media[clip['media_id']]
        if source['type'] == 'image' or clip.get('playback_mode') == 'freeze':
            continue
        key = source['id']
        if key not in source_rates:
            source_rates[key] = None
            try:
                assert_local_path(source['path'])
                assert_local_path(Path(source['path']).resolve())
                with av.open(source['path']) as f:
                    stream = next((v for v in f.streams.video if not v.disposition & av.stream.Disposition.attached_pic), None)
                    rate = (stream.average_rate or stream.base_rate) if stream else None
                    source_rates[key] = round(float(rate), 3) if rate else None
            except (OSError, ValueError, av.error.FFmpegError):
                pass
        event.update(clip_id=clip['id'], media_id=key, source_name=source.get('name'),
                     source_fps=source_rates[key], source_in=clip['in'], source_out=clip['out'],
                     output_fps=project.get('fps'), speed=clip.get('speed', 1),
                     variable_speed=bool(clip.get('speed_curve')))
        yield event


def scan_export_audio(path, project, range_start, duration):
    """Inspect decoded samples from the actual export, using project time for findings."""
    if duration <= 0:
        raise ValueError('匯出範圍沒有內容')
    step = .1
    n = math.ceil(duration / step)
    peaks = np.zeros(n, dtype=np.float32)
    near_full = np.zeros(n, dtype=np.int64)
    media = {m['id']: m for m in project['media']}
    expected = np.zeros(n, dtype=np.bool_)
    for c in project['clips']:
        if not media[c['media_id']]['has_audio'] or c.get('volume', 1) == 0 or c.get('playback_mode') == 'freeze':
            continue
        clip_start = c['start'] - range_start
        start = clip_start + c.get('audio_fade_in', 0)
        end = clip_start + _clip_duration(c) - c.get('audio_fade_out', 0)
        left, right = max(0, math.ceil(start / step - .5)), min(n, math.ceil(end / step - .5))
        if left < right:
            expected[left:right] = True
    events = []
    decoded = 0
    with av.open(str(path)) as container:
        stream = next(iter(container.streams.audio), None)
        if stream is None:
            if expected.any():
                events.append(_event('no_audio_stream', range_start, range_start + duration,
                    '時間軸有需播放的聲音，但這個匯出檔沒有音軌。'))
            return {'has_audio_stream': False, 'expected_audio': bool(expected.any()), 'events': events,
                    'peak_dbfs': None, 'truncated': False}
        origin = float(container.start_time or 0) / av.time_base
        for frame in container.decode(stream):
            rate = frame.sample_rate
            if not rate:
                continue
            signed = frame.to_ndarray()
            channels = len(frame.layout.channels)
            if not frame.format.is_planar:
                signed = signed.reshape(-1, channels).T
            if signed.dtype.kind == 'u':
                half = (np.iinfo(signed.dtype).max + 1) / 2
                signed = (signed.astype(np.float32) - half) / half
            elif signed.dtype.kind == 'i':
                signed = signed.astype(np.float64) / -int(np.iinfo(signed.dtype).min)
            hit = np.nan_to_num(np.abs(signed).max(axis=0), nan=0, posinf=2, neginf=2)
            start = float(frame.pts * frame.time_base) - origin if frame.pts is not None and frame.time_base else decoded / rate
            bins = np.floor((start + np.arange(hit.size) / rate) / step).astype(np.int64)
            valid = (bins >= 0) & (bins < n)
            np.maximum.at(peaks, bins[valid], hit[valid])
            np.add.at(near_full, bins[valid & (hit >= .999)], 1)
            decoded += hit.size
    if not decoded and expected.any():
        events.append(_event('no_decoded_audio', range_start, range_start + duration,
            '音軌沒有可解碼的聲音，請確認匯出檔。'))
    for mask, kind, min_bins, message in (
        (expected & (peaks < .00178), 'unexpected_silence', 5,
         '時間軸此處有非靜音片段，但實際混音接近靜音，也可能是素材本身安靜。'),
        (near_full >= 3, 'audio_peak', 1,
         '多個解碼樣本接近或超過滿刻度，請聽這段是否有爆音。'),
    ):
        borders = np.flatnonzero(np.diff(np.r_[False, mask, False]))
        for left, right in zip(borders[::2], borders[1::2]):
            if right - left >= min_bins:
                events.append(_event(kind, range_start + left * step,
                                     range_start + min(right * step, duration), message))
    events.sort(key=lambda e: e['start'])
    peak = float(peaks.max())
    return {'has_audio_stream': True, 'expected_audio': bool(expected.any()),
            'peak_dbfs': round(20 * math.log10(peak), 1) if peak else None,
            'events': events[:_MAX_EVENTS], 'truncated': len(events) > _MAX_EVENTS}


def _render_proxy(snapshot_path, output_path):
    """Called only in an isolated child; backend EXPORT stays process-local."""
    import backend
    snapshot = json.loads(Path(snapshot_path).read_text(encoding='utf-8'))
    project, selection = snapshot['project'], snapshot['selection']
    for item in project.get('media', []):
        raw = Path(item['path'])
        assert_local_path(raw)
        assert_local_path(raw.resolve())
    for clip in project.get('clips', []):
        if clip.get('lut_path'):
            raw = Path(clip['lut_path'])
            assert_local_path(raw)
            assert_local_path(raw.resolve())
    w, h = project_output_size(project)
    ow, oh = selection['output_width'], selection['output_height']
    ratio = min(1.0, max(480 / max(ow, oh), 64 / min(ow, oh)))
    sw = max(64, round(ow * ratio / 2) * 2)
    sh = max(64, round(oh * ratio / 2) * 2)
    options = backend.resolve_export(str(output_path), {**selection, 'codec': 'h264',
        'output_width': sw, 'output_height': sh, 'gpu_processing': False},
        backend.duration(project), backend.ffmpeg_path(), w, h)
    backend.render(project, Path(output_path), options)
    if backend.EXPORT.get('status') != 'completed':
        raise RuntimeError(backend.EXPORT.get('error', '預覽輸出失敗'))


def _set(job_id, **values):
    with _LOCK:
        if job_id in _JOBS: _JOBS[job_id].update(values)


def _run(job_id, project, selection):
    directory = None
    try:
        _set(job_id, phase='rendering', progress=5)
        directory = tempfile.TemporaryDirectory(prefix='ride-quality-', ignore_cleanup_errors=True)
        folder = Path(directory.name)
        first, last = selection['range_start'], selection['range_end']
        try:
            snapshot = folder / 'project.json'
            output = folder / 'preview.mp4'
            snapshot.write_text(json.dumps({'project': project, 'selection': selection}, ensure_ascii=False),
                                encoding='utf-8')
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--render',
                str(snapshot), str(output)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                timeout=900, creationflags=_HIDDEN)
            if result.returncode:
                raise ValueError('無法產生本機檢查預覽：' + result.stderr.decode('utf-8', 'replace')[-500:])
            _set(job_id, phase='scanning', progress=50)
            timeline, cut_timeline = timeline_candidates(project, (first, last))
            visual, metrics, cut_visual = scan_render(output, last - first,
                lambda progress: _set(job_id, progress=progress))
        finally:
            (folder / 'project.json').unlink(missing_ok=True)
        for event in visual:
            for key in ('start', 'end', 'time'):
                event[key] = round(event[key] + first, 3)
        events = timeline + list(annotate_cadence(visual, project))
        lower_priority = {'subtitle_overlap', 'sustained_frame'}
        events.sort(key=lambda e: (e['type'] in lower_priority, e['start'], e['type']))
        truncated = cut_timeline or cut_visual or len(events) > _MAX_EVENTS
        merged = sorted(events[:_MAX_EVENTS], key=lambda e: (e['start'], e['type']))
        summary = {}
        for event in merged:
            summary[event['type']] = summary.get(event['type'], 0) + 1
        result_data = {'events': merged, 'summary': summary, 'metrics': metrics, 'selection': selection,
            'preview_url': f'/api/quality-preview/{job_id}', 'truncated': truncated,
            'method': '依匯出比例、裁切及時間範圍產生本機預覽，並逐影格檢查畫面。',
            'limitations': ['靜態畫面、淡入淡出和快速剪接可能被標記，請播放前後確認。',
                '預覽使用較低解析度的 CPU 編碼，最終檔案的畫質可能有差異。']}
        with _LOCK:
            _PREVIEWS[job_id] = directory
            directory = None
            _JOBS[job_id].update(status='completed', phase='done', progress=100, result=result_data)
    except subprocess.TimeoutExpired:
        _set(job_id, status='failed', phase='failed', error='本機檢查預覽逾時，請縮短影片後重試。')
    except Exception as exc:
        _set(job_id, status='failed', phase='failed', error=str(exc))
    finally:
        if directory is not None:
            directory.cleanup()


def start_quality_check(project, project_id, revision, request=None):
    if not isinstance(project, dict) or not isinstance(project_id, str) or type(revision) is not int:
        raise ValueError('請提供目前專案與版本')
    p = copy.deepcopy(project)
    total = float(p.get('duration') or 0)
    request = request or {}
    first, last = export_range(request, total)
    if last - first > _MAX_DURATION: raise ValueError('單次檢查目前支援最長 20 分鐘')
    width, height = export_size(request, *project_output_size(p))
    fit = request.get('output_fit', 'contain')
    if fit not in ('contain', 'cover'):
        raise ValueError('畫面填滿方式須為完整顯示或置中裁切')
    selection = {'output_width': width, 'output_height': height, 'output_fit': fit,
                 'range_start': first, 'range_end': last}
    with _LOCK:
        if any(j['status'] == 'running' for j in _JOBS.values()):
            raise ValueError('已有匯出前檢查進行中')
        while len(_JOBS) >= 8:
            old = next((k for k, value in _JOBS.items() if value['status'] != 'running'), None)
            if old is None: break
            del _JOBS[old]
            directory = _PREVIEWS.pop(old, None)
            if directory is not None:
                directory.cleanup()
        job_id = uuid.uuid4().hex
        _JOBS[job_id] = {'job_id': job_id, 'status': 'running', 'phase': 'starting',
                         'progress': 0, 'project_id': project_id, 'revision': revision}
    threading.Thread(target=_run, args=(job_id, p, selection), daemon=True).start()
    return quality_check_status(job_id)


def quality_check_status(job_id):
    with _LOCK:
        if job_id not in _JOBS: raise ValueError('找不到匯出前檢查')
        return copy.deepcopy(_JOBS[job_id])


def quality_preview_path(job_id):
    with _LOCK:
        directory = _PREVIEWS.get(job_id)
        if directory is None:
            raise ValueError('找不到這份匯出預覽，請重新檢查')
        return Path(directory.name) / 'preview.mp4'


if __name__ == '__main__':
    if len(sys.argv) != 4 or sys.argv[1] != '--render': raise SystemExit('invalid arguments')
    _render_proxy(sys.argv[2], sys.argv[3])
