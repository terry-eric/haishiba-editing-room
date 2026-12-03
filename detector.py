"""Find candidate edit points in source-relative seconds using local visual and audio signals."""
from __future__ import annotations

from dataclasses import dataclass
import math
import subprocess

import av
import numpy as np

from media_library import _local_existing, _number, _preview_source


@dataclass(frozen=True)
class Peak:
    time: float
    score: float
    label: str
    reason: str


WIDTH, HEIGHT = 48, 32
SAMPLE_RATE = 2000
MAX_EVENTS = 48
CHUNK_SECONDS = 30
HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def _decode(ffmpeg, file, start, length, args):
    command = [str(ffmpeg), '-v', 'error', '-nostdin', '-ss', f'{start:.6f}',
               '-protocol_whitelist', 'file,pipe,crypto,data', '-i', str(file),
               '-t', f'{length:.6f}', *args, '-']
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=max(30, length * 5), creationflags=HIDDEN)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('事件取樣逾時') from exc
    if result.returncode:
        raise ValueError('事件掃描無法解碼素材：' +
                         result.stderr.decode('utf-8', errors='replace').strip()[-250:])
    return result.stdout


def _frames(ffmpeg, file, start, length, fps):
    raw = _decode(ffmpeg, file, start, length, [
        '-map', '0:V:0', '-an', '-sn', '-dn',
        '-vf', f'fps={fps}:round=up,scale={WIDTH}:{HEIGHT}:flags=area,format=rgb24',
        '-f', 'rawvideo'])
    return np.frombuffer(raw,np.uint8).reshape(-1,HEIGHT,WIDTH,3)


def _rms(ffmpeg, file, start, length, hz):
    raw = _decode(ffmpeg, file, start, length, [
        '-map','0:a:0', '-vn','-sn','-dn', '-af',f'aresample={SAMPLE_RATE}:async=1:first_pts=0',
        '-ac','1','-ar',str(SAMPLE_RATE),'-f','s16le'])
    samples = np.frombuffer(raw,'<i2').astype(np.float32) / 32768.0
    size = SAMPLE_RATE // hz
    full = len(samples) // size
    if not full:
        return []
    blocks = samples[:full * size].reshape(full,size)
    return np.maximum(-80, 10*np.log10(np.mean(blocks*blocks, axis=1)+1e-9))


def _visual(before, after, timestamp):
    change = after.astype(np.int16) - before
    delta = change.mean(axis=(0,1))
    luma = float(delta @ np.array([.299,.587,.114]))
    distance = float(np.abs(change).mean())
    chroma = float(np.abs(delta - luma).mean())
    score = max(distance / 32, abs(luma) / 21, chroma / 32)
    if abs(luma) >= 16 and abs(luma) >= chroma * .85:
        label = '畫面明顯變亮' if luma > 0 else '畫面明顯變暗'
        reason = f'相鄰取樣的平均亮度差 {luma:+.0f}（0–255）'
    elif chroma >= 28:
        label = '畫面色彩轉換'
        reason = f'相鄰取樣的平均色度差 {chroma:.0f}（0–255）'
    else:
        label = '畫面內容變化'
        reason = f'相鄰取樣的平均像素差 {distance:.0f}（0–255）'
    return Peak(timestamp,score,label,reason)


def _audio(previous, level, timestamp):
    rise = float(level - previous)
    # Both an absolute level and a rise are needed to avoid flagging quiet noise.
    score = max(0.0, min(rise/9, (float(level)+51)/10))
    return Peak(timestamp,score,'聲音轉強',f'聲音能量由 {previous:.0f} 升至 {level:.0f} dBFS')


def _select(values, limit, duration):
    if not values:
        return []
    scores = np.asarray([p.score for p in values])
    center = np.median(scores)
    threshold = max(1.0, center + 2.5 * np.median(np.abs(scores-center)))
    peaks = [p for i,p in enumerate(values) if p.score >= threshold
             and (not i or p.score > scores[i-1])
             and (i == len(values)-1 or p.score >= scores[i+1])]
    # Favor isolated peaks, and distribute the quota across a long source.
    picked = []
    partitions = min(8, max(1, math.ceil(duration/120)))
    by_part = [[] for _ in range(partitions)]
    for p in peaks:
        by_part[min(partitions-1, int(partitions*p.time/duration))].append(p)
    for group in by_part:
        local = []
        for p in sorted(group,key=lambda e:-e.score):
            if all(abs(p.time - prior.time) >= 1 for prior in local):
                local.append(p)
                if len(local) >= math.ceil(limit/partitions):
                    break
        picked.extend(local)
    return sorted(picked,key=lambda e:-e.score)[:limit]


def _refine(ffmpeg, source, peak, duration):
    # Coarse visual frames are spaced 500 ms apart. Search around the signal
    # in the original footage even if its sidecar was used for coarse sampling.
    start = max(0.0, peak.time - 1.0)
    length = min(duration - start, peak.time + .75 - start)
    if peak.label == '聲音轉強':
        hz = 20
        levels = _rms(ffmpeg,source,start,length,hz)
        local = [_audio(a,b,start+i/hz) for i,(a,b) in enumerate(zip(levels,levels[1:]),1)]
    else:
        hz = 12
        frames = _frames(ffmpeg,source,start,length,hz)
        local = [_visual(a,b,start+i/hz) for i,(a,b) in enumerate(zip(frames,frames[1:]),1)]
    if local:
        best = max(local,key=lambda p:(p.score,-abs(p.time-peak.time)))
        # A slow fade produces a strong half-second difference without a
        # sharp per-frame transition. Retain the measured coarse signal then.
        if best.score >= .75:
            return best
    return peak


def detect(media, ffmpeg, progress=None):
    """Scan the full source and return up to 48 local signal-based edit suggestions."""
    if media.get('type') != 'video':
        raise ValueError('事件掃描需要影片素材')
    duration = _number(media.get('duration'), '素材時長')
    if duration <= 0:
        raise ValueError('素材時長必須為正數')
    source = _local_existing(media['path'])
    executable = _local_existing(ffmpeg)
    preview = _preview_source(source,media)
    if preview != source and preview.stat().st_mtime_ns < source.stat().st_mtime_ns:
        preview = source
    with av.open(str(source), options={'protocol_whitelist':'file,pipe,crypto,data'}) as container:
        has_audio = bool(container.streams.audio)
    if progress:
        progress(0,100)
    visual, audio = [], []
    last_frame = last_level = None
    for start in range(0, math.ceil(duration), CHUNK_SECONDS):
        length = min(CHUNK_SECONDS, duration-start)
        try:
            frames = _frames(executable, preview, start, length, 2)
        except ValueError:
            if preview == source:
                raise
            # A proxy can pass the container check and fail during decoding.
            preview = source
            last_frame = None
            frames = _frames(executable, source, start, length, 2)
        for i, frame in enumerate(frames):
            if last_frame is not None:
                visual.append(_visual(last_frame,frame,start+i/2))
            last_frame = frame
        if has_audio:
            for i, level in enumerate(_rms(executable,source,start,length,4)):
                if last_level is not None:
                    audio.append(_audio(last_level,level,start+i/4))
                last_level = level
        if progress:
            progress(math.floor(65*(start+length)/duration),100)
    candidates = _select(visual,MAX_EVENTS,duration) + _select(audio,MAX_EVENTS,duration)
    refined = []
    for i, peak in enumerate(candidates):
        refined.append(_refine(executable,source,peak,duration))
        if progress:
            progress(65 + math.floor(34*(i+1)/len(candidates)),100)
    chosen = []
    for p in sorted(refined,key=lambda e:-e.score):
        if all(abs(p.time-other.time) >= .75 for other in chosen):
            chosen.append(p)
            if len(chosen) == MAX_EVENTS:
                break
    result = []
    for p in sorted(chosen,key=lambda e:e.time):
        t = min(duration,p.time)
        result.append(dict(time=round(t,3),start=round(max(0,t-1.5),3),
                           end=round(min(duration,t+2),3),label=p.label,reason=p.reason))
    if progress:
        progress(100,100)
    return result
