"""Local-only, bounded technical screening of video footage.

This module extracts small grayscale samples with the locally installed FFmpeg.
It does not identify scenes or subjects and never sends video or images to an
external service.  The ranking is a rough exposure/detail indicator, not a
measure of artistic value, camera steadiness, or whether a shot is usable.
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path

import numpy as np

from media_library import _local_existing, _number, _preview_source

_WIDTH, _HEIGHT = 160, 90
_FRAME_BYTES = _WIDTH * _HEIGHT
_HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def _sample(ffmpeg: Path, source: Path, timestamp: float, frame_count: int):
    """Decode at most two 160x90 grayscale frames, half a second apart."""
    filters = ('fps=2,' if frame_count > 1 else '') + f'scale={_WIDTH}:{_HEIGHT},format=gray'
    cmd = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-nostdin',
           '-ss', f'{timestamp:.6f}', '-protocol_whitelist', 'file,pipe,crypto,data',
           '-i', str(source), '-map', '0:v:0',
           '-vf', filters,
           '-frames:v', str(frame_count), '-f', 'rawvideo', '-']
    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=45, creationflags=_HIDDEN)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('素材畫面取樣逾時') from exc
    except OSError as exc:
        raise ValueError('無法啟動本機 FFmpeg') from exc
    if result.returncode:
        raise ValueError('無法讀取素材畫面')
    n = len(result.stdout) // _FRAME_BYTES
    if not n or len(result.stdout) % _FRAME_BYTES:
        raise ValueError('指定時間沒有可分析的畫面')
    return np.frombuffer(result.stdout, dtype=np.uint8).reshape(n, _HEIGHT, _WIDTH)


def _measure(frames):
    pixels = frames.astype(np.int16)
    brightness = float(pixels.mean())
    black_ratio = float((pixels <= 16).mean())
    highlight_ratio = float((pixels >= 240).mean())
    # Mean adjacent pixel differences are only an edge/detail proxy.  They do
    # not establish true optical sharpness and vary with scene content.
    sharpness = float((np.abs(np.diff(pixels, axis=1)).mean()
                       + np.abs(np.diff(pixels, axis=2)).mean()) / 2)
    motion = float(np.abs(pixels[1] - pixels[0]).mean()) if len(pixels) > 1 else None
    score = 100.0
    reasons = []
    if brightness < 40:
        score -= 30; reasons.append('取樣偏暗')
    elif brightness < 65:
        score -= 12; reasons.append('取樣光線較暗')
    elif brightness > 220:
        score -= 20; reasons.append('取樣偏亮')
    else:
        reasons.append('取樣亮度適中')
    if black_ratio > .7:
        score -= 35; reasons.append('取樣大部分接近黑色')
    elif black_ratio > .3:
        score -= 10; reasons.append('取樣暗部比例較高')
    if highlight_ratio > .6:
        score -= 15; reasons.append('取樣亮部比例較高')
    if sharpness < 2:
        score -= 15; reasons.append('取樣邊緣細節較少')
    elif sharpness >= 8:
        reasons.append('取樣邊緣細節較多')
    if motion is not None:
        reasons.append('兩張取樣差異較大' if motion >= 15 else
                       '兩張取樣差異較小' if motion < 3 else '兩張取樣有變化')
    reasons.append('僅依取樣估計，不能判斷內容精彩或畫面穩定')
    return {'score': int(round(max(0, min(100, score)))),
            'brightness': round(brightness, 2), 'black_ratio': round(black_ratio, 4),
            'sharpness': round(sharpness, 2),
            'motion': None if motion is None else round(motion, 2),
            'reason': '；'.join(reasons)}


def analyze_media(media, ffmpeg, *, window_seconds=5, max_candidates=12, progress=None):
    """Analyze distributed short windows of one imported local video.

    ``media`` is an existing editor media record, never a free-form URL.
    Candidates use source-relative seconds, including when a compatible local
    DJI LRF is selected.  The optional callback receives ``(completed, total)``.
    Candidate order is chronological; callers may sort the rough scores.
    """
    if not isinstance(media, dict) or media.get('type') != 'video':
        raise ValueError('本機素材分析僅支援影片')
    source = _local_existing(media.get('path', ''))
    executable = _local_existing(ffmpeg)
    duration = _number(media.get('duration'), '素材時長')
    window = _number(window_seconds, '候選長度')
    count_limit = _number(max_candidates, '候選數量')
    if duration < .05:
        raise ValueError('素材時長至少須為 0.05 秒')
    if not .5 <= window <= 30:
        raise ValueError('候選長度須為 0.5 至 30 秒')
    if not count_limit.is_integer() or not 1 <= count_limit <= 24:
        raise ValueError('候選數量須為 1 至 24')
    if progress is not None and not callable(progress):
        raise ValueError('分析進度回呼無效')

    preview = _preview_source(source, media)
    length = min(duration, window)
    count = min(int(count_limit), max(1, math.ceil(duration / length)))
    offsets = [0.0] if count == 1 else [(duration - length) * i / (count - 1) for i in range(count)]
    candidates, failures = [], []
    for i, start in enumerate(offsets):
        end = min(duration, start + length)
        # In short sources use a single frame rather than sampling past EOF.
        two = end - start >= 1.0
        timestamp = start + max(0.0, (end - start) / 2 - (.25 if two else 0))
        try:
            frames = _sample(executable, preview, timestamp, 2 if two else 1)
            candidates.append({'start': round(start, 3), 'end': round(end, 3), 'sample_count': len(frames),
                               **_measure(frames)})
        except ValueError as exc:
            failures.append({'start': round(start, 3), 'end': round(end, 3), 'error': str(exc)})
        if progress:
            progress(i + 1, count)
    if not candidates:
        raise ValueError('無法分析此影片的任何候選畫面')
    return {'media_id': media.get('id'), 'source_duration': duration,
            'using_proxy': preview != source,
            'method': '等距候選，每段最多兩張灰階畫面；分數僅為亮度與邊緣細節粗估，非內容或穩定度判斷',
            'candidates': candidates, 'errors': failures}
