"""Offline Chinese transcription jobs for local video/audio assets.

Only locally installed models/libraries are used. Speech data and temporary
audio never leave the local process. Results are returned for explicit review;
they are not automatically applied to an editor project.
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from media_library import _local_existing
from export_options import assert_local_path

_LOCK = threading.RLock()
_JOBS = {}
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix='local-asr')
_HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_ASR_DATA = Path(__file__).resolve().parent / 'data' / 'asr'
_DEFAULT_OPENCC = _ASR_DATA / 'vendor-opencc'
_MAX_DURATION = 3600
_MAX_JOBS = 4


def _local_component(key, fallback, *, directory):
    value = Path(os.environ.get(key) or fallback).expanduser()
    if not value.is_absolute():
        raise ValueError('本機語音模型與工具路徑必須是完整路徑')
    assert_local_path(value)
    try:
        value = value.resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError('缺少本機語音辨識模型或工具；請先設定本機路徑，不會自動下載') from None
    assert_local_path(value)
    if not (value.is_dir() if directory else value.is_file()):
        raise ValueError('本機語音辨識模型或工具路徑無效')
    return value


def model_paths():
    model = _local_component('RIDE_LOCAL_ASR_MODEL', _ASR_DATA / 'models' / 'whisper-large-v3-turbo', directory=True)
    whisper = _local_component('RIDE_LOCAL_ASR_VENDOR', _ASR_DATA / 'vendor-voice', directory=True)
    opencc = _local_component('RIDE_LOCAL_OPENCC_VENDOR', _DEFAULT_OPENCC, directory=True)
    if not (model / 'model.bin').is_file() or not (model / 'config.json').is_file():
        raise ValueError('本機語音模型檔案不完整；不會自動下載')
    if not (whisper / 'faster_whisper').is_dir() or not (opencc / 'opencc').is_dir():
        raise ValueError('缺少本機語音辨識或繁體轉換套件；不會自動下載')
    return model, whisper, opencc


def availability():
    try:
        model, _, _ = model_paths()
        return {'available': True, 'backend': 'faster_whisper_local', 'model': model.name,
                'devices': ['cpu', 'cuda'], 'language': 'zh-TW',
                'notice': '模型與套件已存在；裝置及依賴能否運作仍需實際辨識。'}
    except ValueError as exc:
        return {'available': False, 'backend': 'faster_whisper_local', 'error': str(exc)}


def _number(value, label):
    if isinstance(value, bool): raise ValueError(f'{label}必須是數字')
    try: value = float(value)
    except (TypeError, ValueError): raise ValueError(f'{label}必須是數字') from None
    if not math.isfinite(value): raise ValueError(f'{label}必須是有限數字')
    return value


def _fingerprint(path):
    stat = path.stat()
    return (stat.st_size, stat.st_mtime_ns)


def _offline_env():
    env = dict(os.environ)
    for key in ('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE', 'HF_HUB_DISABLE_TELEMETRY', 'DO_NOT_TRACK'):
        env[key] = '1'
    return env


def start_transcription(media, project_id, ffmpeg, start=0, end=None, device='cpu'):
    """Start one bounded local job; times are source-relative seconds."""
    if not isinstance(media, dict) or not media.get('id') or not isinstance(project_id, str) or not project_id:
        raise ValueError('必須指定素材及專案')
    if not media.get('has_audio') or media.get('type') not in ('audio', 'video'):
        raise ValueError('此素材沒有可辨識的音訊')
    source = _local_existing(media.get('path', ''))
    model, whisper, opencc = model_paths()
    duration = _number(media.get('duration'), '素材時長')
    start = _number(start, '辨識起點')
    end = duration if end is None else _number(end, '辨識終點')
    if start < 0 or end > duration + .001 or end - start < .05 or end - start > _MAX_DURATION:
        raise ValueError('辨識範圍須位於素材內，長度為 0.05 至 3600 秒')
    if device not in ('cpu', 'cuda'):
        raise ValueError('辨識裝置必須是 cpu 或 cuda')
    if not isinstance(ffmpeg, str) or not ffmpeg:
        raise ValueError('找不到本機 FFmpeg')
    fp = _fingerprint(source)
    ident = uuid.uuid4().hex
    job = {'job_id': ident, 'status': 'running', 'stage': 'waiting', 'progress': 0,
           'media_id': media['id'], 'project_id': project_id, 'source_in': start, 'source_out': end}
    with _LOCK:
        if sum(x['status'] == 'running' for x in _JOBS.values()) >= _MAX_JOBS:
            raise ValueError('語音辨識工作已滿，請等待現有工作完成')
        _JOBS[ident] = job

    def run():
        try:
            with tempfile.TemporaryDirectory(prefix='ride-local-asr-') as folder:
                wav = Path(folder) / 'audio.wav'
                result_path = Path(folder) / 'result.json'
                with _LOCK: job.update(stage='extracting', progress=5)
                command = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin',
                           '-ss', str(start), '-t', str(end-start), '-i', str(source),
                           '-map', '0:a:0', '-vn', '-ac', '1', '-ar', '16000', '-y', str(wav)]
                try:
                    extraction = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                stderr=subprocess.PIPE, timeout=1800, creationflags=_HIDDEN,
                                                env=_offline_env())
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise RuntimeError('無法從本機素材擷取音訊，或處理逾時') from exc
                if extraction.returncode or not wav.is_file() or wav.stat().st_size <= 44:
                    raise RuntimeError('無法從本機素材擷取音訊')
                with _LOCK: job.update(stage='recognizing', progress=15)
                worker = Path(__file__).with_name('local_asr_worker.py')
                command = [sys.executable, str(worker), str(wav), str(result_path), str(model), str(whisper), str(opencc), device]
                try:
                    completed = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                               stderr=subprocess.PIPE, timeout=7200, creationflags=_HIDDEN,
                                               env=_offline_env())
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise RuntimeError('本機語音辨識無法啟動或已逾時') from exc
                if completed.returncode or not result_path.is_file():
                    raise RuntimeError('本機語音辨識失敗；請檢查模型、套件和所選裝置，或改用 CPU')
                result = json.loads(result_path.read_text(encoding='utf-8'))
                segments = result.get('segments')
                if not isinstance(segments, list) or len(segments) > 10000:
                    raise RuntimeError('本機語音辨識結果格式無效')
                if _fingerprint(source) != fp:
                    raise ValueError('辨識期間素材檔案已變更，請重新辨識')
                for seg in segments:
                    for key in ('start', 'end'):
                        seg[key] = round(float(seg[key]) + start, 3)
                    for word in seg.get('uncertain_words', []):
                        for key in ('start', 'end'):
                            if word.get(key) is not None: word[key] = round(float(word[key]) + start, 3)
                result.update(source_in=start, source_out=end, source_fingerprint={'size': fp[0], 'mtime_ns': fp[1]})
                with _LOCK: job.update(status='completed', stage='completed', progress=100, result=result)
        except Exception as exc:
            with _LOCK: job.update(status='failed', stage='failed', error=str(exc)[:500])
    _EXECUTOR.submit(run)
    return {'job_id': ident, 'status': 'running', 'media_id': media['id'], 'project_id': project_id}


def transcription_status(job_id):
    with _LOCK:
        if not isinstance(job_id, str) or job_id not in _JOBS:
            raise ValueError('找不到語音辨識工作')
        return copy.deepcopy(_JOBS[job_id])
