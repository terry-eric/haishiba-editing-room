"""Bounded local footage analysis jobs; results contain text and numbers only."""
from __future__ import annotations

import copy
import math
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from screen_cache import measure
from local_analysis import analyze_media
from continuous_analysis import analyze_interval, validate_interval
from local_vision import describe_frames
from media_library import _local_existing

_LOCK = threading.RLock()
_JOBS = {}
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix='local-analysis')


def source_fingerprint(media):
    path = _local_existing(media.get('path', ''))
    stat = path.stat()
    return {'path': os.path.normcase(str(path)), 'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}


def start_analysis(media, project_id, ffmpeg, data_dir, include_descriptions=False):
    if type(include_descriptions) is not bool:
        raise ValueError('本機畫面描述選項必須是 true 或 false')
    if media.get('type') != 'video':
        raise ValueError('候選分析目前只支援影片')
    fingerprint = source_fingerprint(media)
    ident = uuid.uuid4().hex
    job = {'job_id': ident, 'status': 'running', 'stage': 'waiting', 'progress': 0,
           'media_id': media['id'], 'project_id': project_id, 'fingerprint': fingerprint}
    with _LOCK:
        if sum(j['status'] == 'running' for j in _JOBS.values()) >= 4:
            raise ValueError('本機分析工作已滿，請等候現有工作完成')
        _JOBS[ident] = job

    def progress(done, total):
        with _LOCK:
            job.update(stage='analyzing', progress=min(75, int(75 * done / max(total, 1))))

    def run():
        try:
            with _LOCK: job['stage'] = 'analyzing'
            result, hit, elapsed = measure(data_dir, media, ffmpeg, ('candidates',),
                lambda: analyze_media(copy.deepcopy(media), ffmpeg, progress=progress))
            with _LOCK: job.update(cache_hit=hit, technical_ms=elapsed)
            result['descriptions_requested'] = include_descriptions
            if include_descriptions and result.get('candidates'):
                with _LOCK: job.update(stage='describing', progress=80)
                candidates = result['candidates']
                selected = sorted(candidates, key=lambda c: c.get('score', 0), reverse=True)[:4]
                stamps = [(float(c['start']) + float(c['end'])) / 2 for c in selected]
                try:
                    vision = describe_frames(copy.deepcopy(media), stamps, ffmpeg, data_dir)
                    with _LOCK: job['vision_cache_hit'] = vision.get('cache_hit', False)
                    samples = vision.get('samples', [])
                    if len(samples) != len(selected):
                        raise RuntimeError('本機視覺模型未完成所有選定畫面的描述')
                    for candidate, sample in zip(selected, samples):
                        description = str(sample.get('description', '')).strip()
                        if not description: raise RuntimeError('本機視覺模型回傳空白描述')
                        candidate['description'] = description[:1000]
                    result['vision'] = {k: vision.get(k) for k in ('backend', 'model', 'device')}
                except Exception as exc:
                    result['vision_error'] = str(exc)[:500]
            if source_fingerprint(media) != fingerprint:
                raise ValueError('分析期間素材檔案已變更，請重新分析')
            result['source_fingerprint'] = fingerprint
            with _LOCK: job.update(status='completed', stage='completed', progress=100, result=result)
        except Exception as exc:
            with _LOCK: job.update(status='failed', stage='failed', error=str(exc)[:500])

    _EXECUTOR.submit(run)
    return {'job_id': ident, 'status': 'running', 'media_id': media['id'], 'project_id': project_id}


def analysis_status(ident):
    with _LOCK:
        if not isinstance(ident, str) or ident not in _JOBS:
            raise ValueError('找不到分析工作')
        job = copy.deepcopy(_JOBS[ident])
    job.pop('fingerprint', None)
    return job


def start_continuous_analysis(media, project_id, ffmpeg, start, end, sample_fps=8, spatial_scope='full'):
    """Start a read-only continuous interval check using the shared local worker."""
    start, end, sample_fps, _ = validate_interval(media, start, end, sample_fps)
    if spatial_scope not in ('full', 'portrait_center'):
        raise ValueError('畫面分析範圍無效')
    fingerprint = source_fingerprint(media)
    ident = uuid.uuid4().hex
    job = {'job_id': ident, 'status': 'running', 'stage': 'waiting', 'progress': 0,
           'media_id': media['id'], 'project_id': project_id, 'fingerprint': fingerprint}
    with _LOCK:
        if sum(j['status'] == 'running' for j in _JOBS.values()) >= 4:
            raise ValueError('本機分析工作已滿，請等候現有工作完成')
        _JOBS[ident] = job

    def progress(done, total):
        with _LOCK:
            job.update(stage='analyzing', progress=min(99, int(100 * done / max(total, 1))))

    def run():
        try:
            with _LOCK: job['stage'] = 'analyzing'
            data_dir = Path(__file__).resolve().parent / 'data'
            result, hit, elapsed = measure(data_dir, media, ffmpeg, ('interval', start, end, sample_fps, spatial_scope),
                lambda: analyze_interval(copy.deepcopy(media), ffmpeg, start, end, sample_fps, progress, spatial_scope))
            with _LOCK: job.update(cache_hit=hit, technical_ms=elapsed)
            if source_fingerprint(media) != fingerprint:
                raise ValueError('分析期間素材檔案已變更，請重新分析')
            with _LOCK: job.update(status='completed', stage='completed', progress=100, result=result)
        except Exception as exc:
            with _LOCK: job.update(status='failed', stage='failed', error=str(exc)[:500])

    _EXECUTOR.submit(run)
    return {'job_id': ident, 'status': 'running', 'media_id': media['id'], 'project_id': project_id}


def validate_saved_analysis(value, media):
    """Validate persisted candidate ranges; preserve descriptions and measurements."""
    if not isinstance(value, dict) or not isinstance(value.get('candidates'), list):
        raise ValueError('候選分析資料無效')
    candidates = value['candidates']
    if len(candidates) > 20:
        raise ValueError('候選片段數量過多')
    duration = float(media['duration'])
    for candidate in candidates:
        if not isinstance(candidate, dict): raise ValueError('候選片段資料無效')
        try: start, end = float(candidate['start']), float(candidate['end'])
        except (TypeError, ValueError, KeyError): raise ValueError('候選時間無效') from None
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end > duration + .001 or end-start < .05:
            raise ValueError('候選時間超出素材範圍')
        for key in ('reason', 'description'):
            if key in candidate and (not isinstance(candidate[key], str) or len(candidate[key]) > 1000):
                raise ValueError('候選文字資料無效')
        for key in ('score','brightness','black_ratio','sharpness','motion'):
            if key == 'motion' and candidate.get(key) is None: continue
            if key in candidate and (isinstance(candidate[key], bool) or not isinstance(candidate[key], (int,float)) or not math.isfinite(candidate[key])):
                raise ValueError('候選指標無效')
    return copy.deepcopy(value)
