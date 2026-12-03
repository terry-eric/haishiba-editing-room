"""Bounded local-only interval screening; no image data leaves this process."""
from __future__ import annotations

import math
import subprocess
import numpy as np

from media_library import _local_existing, _number

_WIDTH, _HEIGHT = 160, 90
_BYTES = _WIDTH * _HEIGHT
_HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def validate_interval(media, start, end, sample_fps):
    if not isinstance(media, dict) or media.get('type') != 'video':
        raise ValueError('連續檢查目前只支援影片')
    duration = _number(media.get('duration'), '素材時長')
    start = _number(start, '起點')
    end = _number(end, '終點')
    fps = _number(sample_fps, '每秒取樣數')
    if not 0 <= start < end <= duration + .001 or end - start < .5:
        raise ValueError('檢查範圍必須位於素材內，且至少 0.5 秒')
    if end - start > 30.000001:
        raise ValueError('一次最多檢查 30 秒，請分段檢查')
    if not fps.is_integer() or not 2 <= fps <= 12:
        raise ValueError('每秒取樣數須為 2 至 12 的整數')
    return start, min(end, duration), int(fps), duration


def _translation(previous, current, window):
    """Estimate a global 2-D displacement, not a camera shake verdict."""
    a = previous.astype(np.float32); b = current.astype(np.float32)
    a = (a - a.mean()) * window; b = (b - b.mean()) * window
    if np.std(a) < 1.0 or np.std(b) < 1.0:
        return None
    fa = np.fft.rfft2(a); fb = np.fft.rfft2(b)
    cross = fa * np.conj(fb)
    cross /= np.maximum(np.abs(cross), 1e-8)
    correlation = np.fft.irfft2(cross, s=a.shape)
    y, x = np.unravel_index(np.argmax(correlation), correlation.shape)
    if correlation[y, x] < 0.05:
        return None
    height, width = a.shape
    dx = int(x if x <= width // 2 else x - width)
    dy = int(y if y <= height // 2 else y - height)
    return math.hypot(dx, dy)


def _round(value):
    return None if value is None else round(float(value), 2)


def _events(rows, field, *, reverse=False, spacing=.5, limit=5):
    values = [r for r in rows if r.get(field) is not None]
    ordered = sorted(values, key=lambda r: r[field], reverse=reverse)
    chosen = []
    for row in ordered:
        if all(abs(row['time'] - prior['time']) >= spacing for prior in chosen):
            chosen.append({'time': round(row['time'], 3), 'value': _round(row[field])})
            if len(chosen) == limit:
                break
    return sorted(chosen, key=lambda item: item['time'])


def analyze_interval(media, ffmpeg, start, end, sample_fps=8, progress=None, spatial_scope='full'):
    """Sample the original video locally; return compact metrics, never frames.

    Samples are evenly spaced rather than every source frame. Source timestamps
    are approximate for variable frame rate or sources with timestamp offsets.
    """
    start, end, sample_fps, duration = validate_interval(media, start, end, sample_fps)
    if spatial_scope not in ('full', 'portrait_center'):
        raise ValueError('畫面分析範圍無效')
    source = _local_existing(media.get('path', ''))
    executable = _local_existing(ffmpeg)
    width, height = (90, 160) if spatial_scope == 'portrait_center' else (_WIDTH, _HEIGHT)
    if spatial_scope == 'portrait_center':
        # FFmpeg autorotates source metadata before filters. Center cover 9:16
        # matches source preview, not a timeline clip's custom reframe offset.
        spatial_filter = "crop=w='min(iw,ih*9/16)':h='min(ih,iw*16/9)':x='(iw-ow)/2':y='(ih-oh)/2':exact=1,"
    else:
        spatial_filter = ''
    frame_limit = math.ceil((end - start) * sample_fps) + 1
    cmd = [str(executable), '-hide_banner', '-loglevel', 'error', '-nostdin',
           '-ss', f'{start:.6f}', '-protocol_whitelist', 'file,pipe,crypto,data',
           '-i', str(source), '-t', f'{end-start:.6f}', '-map', '0:v:0',
           '-vf', f'{spatial_filter}fps={sample_fps},scale={width}:{height},format=gray',
           '-frames:v', str(frame_limit), '-f', 'rawvideo', '-']
    if progress: progress(5, 100)
    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=90, creationflags=_HIDDEN)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('連續取樣逾時，請縮短檢查範圍') from exc
    except OSError as exc:
        raise ValueError('無法啟動本機 FFmpeg') from exc
    if result.returncode or len(result.stdout) % _BYTES:
        raise ValueError('無法讀取指定素材範圍')
    frames = np.frombuffer(result.stdout, dtype=np.uint8).reshape(-1, height, width)
    if len(frames) < 2:
        raise ValueError('指定範圍可讀取的畫面不足，請檢查來源或延長範圍')
    if len(frames) > 361:
        raise ValueError('檢查樣本數超過限制')
    window = np.outer(np.hanning(height), np.hanning(width)).astype(np.float32)
    rows = []
    for index, frame in enumerate(frames):
        pixels = frame.astype(np.int16)
        edge = (np.abs(np.diff(pixels, axis=1)).mean() + np.abs(np.diff(pixels, axis=0)).mean()) / 2
        rows.append({'time': min(end, start + index / sample_fps), 'edge': float(edge),
                     'brightness': float(pixels.mean()),
                     'motion': _translation(frames[index-1], frame, window) if index else None})
        if progress and index % 20 == 0:
            progress(10 + int(85 * (index+1) / len(frames)), 100)

    windows = []
    for i in range(math.ceil(end - start)):
        left, right = start + i, min(end, start + i + 1)
        group = [r for r in rows if left <= r['time'] < right]
        if not group: continue
        motion = [r['motion'] for r in group if r['motion'] is not None]
        windows.append({'start': round(left, 3), 'end': round(right, 3), 'frames': len(group),
                        'edge_detail_median': _round(np.median([r['edge'] for r in group])),
                        'brightness_median': _round(np.median([r['brightness'] for r in group])),
                        'motion_p95': _round(np.percentile(motion, 95)) if motion else None})
    all_motion = [r['motion'] for r in rows if r['motion'] is not None]
    return {'media_id': media.get('id'), 'source_duration': duration,
            'start': start, 'end': end, 'sample_fps': sample_fps, 'sample_count': len(rows),
            'spatial_scope': spatial_scope, 'sample_width': width, 'sample_height': height,
            'method': f'本機原片以每秒 {sample_fps} 張等距取樣，縮至 {width}×{height} 灰階；逐秒回報細節、亮度與相鄰取樣位移',
            'limitations': ['並非逐一檢查原始影格，時間為近似值；快速模糊可能落在取樣之間。',
                            '細節數值受場景、光線與縮放影響，不能直接當作失焦或可用性判定。',
                            '位移估計受人物移動、搖鏡、切鏡及弱紋理影響，不能直接判定攝影機晃動。',
                            '僅檢查畫面技術指標，無法判斷人物遮擋、主題及內容好壞。',
                            '9:16 中心範圍僅對應素材預覽，並非時間軸自訂位移，且不追蹤主體。' if spatial_scope == 'portrait_center' else
                            '全畫面縮放為 160×90，非 16:9 來源會被拉伸；數值不可跨素材比較。'],
            'summary': {'edge_detail_median': _round(np.median([r['edge'] for r in rows])),
                        'brightness_median': _round(np.median([r['brightness'] for r in rows])),
                        'motion_p95': _round(np.percentile(all_motion,95)) if all_motion else None,
                        'motion_valid_pairs': len(all_motion)},
            'samples': [{'time': round(r['time'], 3), 'edge_detail': _round(r['edge']),
                         'brightness': _round(r['brightness']), 'motion': _round(r['motion'])} for r in rows],
            'windows': windows,
            'notable': {'low_detail': _events(rows, 'edge'),
                        'high_motion': _events(rows, 'motion', reverse=True)}}
