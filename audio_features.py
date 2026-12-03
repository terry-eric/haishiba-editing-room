"""Offline audio processing, waveform extraction, and music source separation.

This module never uploads source media. Long-running jobs use daemon threads;
callers must guard project state before starting and import results explicitly.
"""
from __future__ import annotations

import hashlib
import math
import os
import subprocess
import tempfile
import threading
import uuid
import wave
from pathlib import Path

import numpy as np

_LOCK = threading.RLock()
_WAVES: dict[str, dict] = {}
_SEPARATIONS: dict[str, dict] = {}
_CREATIONFLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def validate_audio_options(clip: dict, media: dict) -> None:
    try:
        denoise = float(clip.get('denoise', 0))
    except (TypeError, ValueError) as exc:
        raise ValueError('降噪強度必須為 0 至 1') from exc
    if not math.isfinite(denoise) or not 0 <= denoise <= 1:
        raise ValueError('降噪強度必須為 0 至 1')
    normalize = clip.get('normalize', False)
    if not isinstance(normalize, bool):
        raise ValueError('音量標準化必須為啟用或關閉')
    if not media.get('has_audio') and (denoise or normalize):
        raise ValueError('此素材沒有音訊')
    clip['denoise'] = denoise
    clip['normalize'] = normalize


def processing_filters(clip: dict) -> str:
    """FFmpeg filters inserted after tempo adjustment and before fades/volume.

    afftdn is spectral noise reduction, not speech-specific isolation.
    Single-pass EBU loudnorm is an approximation and not a loudness guarantee.
    """
    filters = []
    strength = float(clip.get('denoise', 0))
    if strength > 0:
        filters.append(f'afftdn=nr={1+strength*29:.8g}:nf=-35')
    if clip.get('normalize', False):
        filters += ['loudnorm=I=-16:TP=-1.5:LRA=11', 'aresample=48000']
    return ''.join(',' + value for value in filters)


def _media_key(media: dict) -> str:
    path = Path(media['path']).resolve(strict=True)
    st = path.stat()
    raw = f'{path}\0{st.st_size}\0{st.st_mtime_ns}\0{media.get("duration",0)}'
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def waveform_status(media: dict, ffmpeg: str, bins: int = 1200) -> dict:
    """Return nonblocking mono peak waveform status, starting generation once."""
    if not media.get('has_audio'):
        return {'status': 'unavailable', 'error': '素材沒有音訊'}
    key = _media_key(media)
    with _LOCK:
        state = _WAVES.get(key)
        if state is None:
            state = {'status': 'running'}
            _WAVES[key] = state
            threading.Thread(target=_waveform_worker, args=(key, dict(media), ffmpeg, bins), daemon=True).start()
        return dict(state)


def _waveform_worker(key: str, media: dict, ffmpeg: str, bins: int):
    process = None
    try:
        duration = float(media.get('duration', 0))
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError('素材時長無效')
        total = max(1, math.ceil(duration * 8000))
        peaks = np.zeros(bins, dtype=np.float32)
        cmd = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-i', media['path'],
               '-map', '0:a:0', '-vn', '-ac', '1', '-ar', '8000', '-f', 'f32le', 'pipe:1']
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_CREATIONFLAGS)
        offset = 0
        while True:
            data = process.stdout.read(65536)
            if not data:
                break
            if len(data) % 4:
                raise RuntimeError('音訊波形資料不完整')
            samples = np.abs(np.frombuffer(data, dtype='<f4'))
            indexes = np.minimum((np.arange(offset, offset + len(samples), dtype=np.int64) * bins) // total, bins - 1)
            np.maximum.at(peaks, indexes, np.nan_to_num(samples, nan=0.0, posinf=1.0, neginf=0.0))
            offset += len(samples)
        if process.wait() or not offset:
            raise RuntimeError('無法讀取音訊以產生波形')
        result = {'status': 'ready', 'peaks': np.clip(peaks, 0, 1).round(4).tolist(), 'duration': duration}
    except Exception as exc:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()
        result = {'status': 'failed', 'error': str(exc)}
    with _LOCK:
        _WAVES[key] = result


def start_separation(media: dict, ffmpeg: str, data_dir: Path) -> dict:
    """Start local Hybrid Demucs vocals/accompaniment separation in a thread."""
    if not media.get('has_audio'):
        raise ValueError('素材沒有音訊')
    path = Path(media['path']).resolve(strict=True)
    if not path.is_file():
        raise ValueError('找不到本機素材')
    key = uuid.uuid4().hex
    with _LOCK:
        if any(job.get('status') == 'running' for job in _SEPARATIONS.values()):
            raise ValueError('已有聲音分離工作正在進行')
        _SEPARATIONS[key] = {'status': 'running', 'progress': 0, 'media_id': media.get('id')}
    threading.Thread(target=_separate_worker, args=(key, dict(media), ffmpeg, Path(data_dir)), daemon=True).start()
    return {'job_id': key, 'status': 'running', 'progress': 0}


def separation_status(job_id: str) -> dict:
    with _LOCK:
        state = _SEPARATIONS.get(job_id)
        if state is None:
            raise ValueError('找不到聲音分離工作')
        return {'job_id': job_id, **state}


def _separate_worker(job_id: str, media: dict, ffmpeg: str, data_dir: Path):
    try:
        import torch
        from torchaudio.pipelines import HDEMUCS_HIGH_MUSDB_PLUS
        from torchaudio.models import hdemucs_high

        # Model weights are installed under the editor's own directory. Refuse
        # to implicitly download anything when a user starts a separation.
        model_root = data_dir / 'models' / 'hub'
        model_path = model_root / 'torchaudio' / 'models' / 'hdemucs_high_trained.pt'
        if not model_path.is_file() or model_path.stat().st_size != 334697255:
            raise RuntimeError('本機聲音分離模型尚未安裝完整')
        digest = hashlib.sha256()
        with model_path.open('rb') as model_file:
            while block := model_file.read(1024*1024):
                digest.update(block)
        if digest.hexdigest() != 'a004b2790d73ffeaa535db458a1a79b539dfdbafbccc31f275d07e632ebd7816':
            raise RuntimeError('本機聲音分離模型校驗失敗')
        bundle = HDEMUCS_HIGH_MUSDB_PLUS
        # Instantiate the documented architecture directly and load only the
        # verified local state dict. This path cannot trigger a download.
        model = hdemucs_high(sources=['drums','bass','other','vocals'])
        model.load_state_dict(torch.load(model_path, map_location='cpu', weights_only=True))
        device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
        model.to(device).eval()
        sr = int(bundle.sample_rate)
        output_dir = data_dir / 'separated'
        output_dir.mkdir(parents=True, exist_ok=True)
        final_v = output_dir / f'{job_id}_vocals.wav'
        final_b = output_dir / f'{job_id}_accompaniment.wav'
        with tempfile.TemporaryDirectory(prefix='separation-', dir=output_dir) as temp:
            root = Path(temp)
            source = root / 'source.wav'
            result = subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
                                     '-i', media['path'], '-map', '0:a:0', '-vn', '-ac', '2', '-ar', str(sr),
                                     '-c:a', 'pcm_s16le', str(source)], stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, creationflags=_CREATIONFLAGS)
            if result.returncode:
                raise RuntimeError('無法解碼來源音訊')
            with wave.open(str(source), 'rb') as inp, wave.open(str(root/'vocals.wav'), 'wb') as out_v, wave.open(str(root/'accompaniment.wav'), 'wb') as out_b:
                if inp.getnchannels() != 2 or inp.getsampwidth() != 2 or inp.getframerate() != sr:
                    raise RuntimeError('解碼音訊格式不正確')
                for output in (out_v, out_b):
                    output.setnchannels(2); output.setsampwidth(2); output.setframerate(sr)
                frames = inp.getnframes()
                if frames <= 0:
                    raise ValueError('來源音訊為空')
                # A one-second crossfade joins eight-second model windows.
                window, overlap = 8*sr, sr
                step = window - overlap
                previous = None
                position = 0
                while position < frames:
                    inp.setpos(position)
                    raw = inp.readframes(min(window, frames-position))
                    arr = np.frombuffer(raw, dtype='<i2').astype(np.float32).reshape(-1,2).T / 32768.0
                    n = arr.shape[1]
                    ref = arr.mean(axis=0)
                    mean, std = float(ref.mean()), max(float(ref.std()), 1e-6)
                    with torch.inference_mode():
                        normalized = (arr-mean)/std
                        if n < 2*sr:
                            normalized = np.pad(normalized, ((0,0),(0,2*sr-n)))
                        x = torch.from_numpy(normalized).unsqueeze(0).to(device)
                        stems = model(x)[0].detach().to('cpu').numpy()[:,:,:n] * std
                    vocals = stems[3] + mean
                    accompaniment = stems[0] + stems[1] + stems[2]
                    current = [vocals, accompaniment]
                    last = position + n >= frames
                    if previous is not None:
                        blend_n = min(overlap, n, previous[0].shape[1])
                        weight = np.linspace(0, 1, blend_n, endpoint=False, dtype=np.float32)[None,:]
                        for out, prev, cur in zip((out_v,out_b), previous, current):
                            _write_pcm(out, prev[:,:blend_n]*(1-weight) + cur[:,:blend_n]*weight)
                        begin = blend_n
                    else:
                        begin = 0
                    end = n if last else max(begin, n-overlap)
                    for out, cur in zip((out_v,out_b), current):
                        _write_pcm(out, cur[:,begin:end])
                    previous = None if last else [cur[:,end:].copy() for cur in current]
                    position += step
                    with _LOCK:
                        _SEPARATIONS[job_id]['progress'] = min(98, int(min(position,frames)/frames*100))
                    if last:
                        break
            os.replace(root/'vocals.wav', final_v)
            os.replace(root/'accompaniment.wav', final_b)
        with _LOCK:
            _SEPARATIONS[job_id] = {'status':'completed','progress':100,'vocals':str(final_v),'accompaniment':str(final_b),'device':str(device),'media_id':media.get('id')}
    except Exception as exc:
        with _LOCK:
            _SEPARATIONS[job_id] = {'status':'failed','error':str(exc)}


def _write_pcm(output, channels: np.ndarray):
    data = np.clip(channels.T, -1, 0.9999695)
    output.writeframesraw((data*32768).astype('<i2').tobytes())
