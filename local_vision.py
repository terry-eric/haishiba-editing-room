"""Local-only, bounded Qwen3-VL descriptions for imported media.

No endpoint or network provider is supported. Frame images are written only to
a temporary local directory, passed to a local executable, and then removed.
Descriptions are inherently approximate and should not be treated as facts.
"""
from __future__ import annotations

import math
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from PIL import Image, ImageOps

from media_library import _frame_params, _preview_source
from export_options import assert_local_path
import vision_cache

_LOCK = threading.Lock()
_HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_PROMPT = ('用繁體中文客觀描述這一張影片畫面，最多兩句。只描述可見內容；'
           '不要推測畫面之外的事件，不要評價整段影片是否穩定。')


def _defaults():
    """Use the editor's local model directory, never a temporary work folder."""
    base = Path(__file__).resolve().parent / 'data' / 'models' / 'vision'
    return (base / 'runtime' / 'llama-mtmd-cli.exe',
            base / 'Qwen3VL-4B-Instruct-Q4_K_M.gguf',
            base / 'mmproj-Qwen3VL-4B-Instruct-F16.gguf')


def model_paths():
    """Read explicit local config, or fall back to the previously verified model."""
    defaults = _defaults()
    names = ('RIDE_LOCAL_VISION_BIN', 'RIDE_LOCAL_VISION_MODEL', 'RIDE_LOCAL_VISION_MMPROJ')
    paths = []
    for key, default in zip(names, defaults):
        raw = os.environ.get(key) or default
        if raw is None:
            raise ValueError('找不到本機視覺模型；請設定模型及執行檔路徑。')
        path = Path(raw).expanduser()
        if not path.is_absolute():
            raise ValueError('本機視覺模型路徑必須是絕對路徑。')
        assert_local_path(path)
        try:
            path = path.resolve(strict=True)
        except OSError:
            raise ValueError('找不到本機視覺模型或執行檔，請檢查設定。') from None
        assert_local_path(path)
        if not path.is_file():
            raise ValueError('本機視覺模型或執行檔不是檔案。')
        paths.append(path)
    return tuple(paths)


def availability():
    """Report whether the configured local components exist; do not start a model."""
    try:
        binary, model, _ = model_paths()
        return {'available': True, 'backend': 'qwen3_vl_local', 'model': model.name,
                'runtime': binary.name}
    except ValueError as exc:
        return {'available': False, 'backend': 'qwen3_vl_local', 'error': str(exc)}


def _environment():
    # llama.cpp honors many LLAMA_ARG_* environment variables, including remote
    # RPC/model destinations. Never inherit them for the local-only execution.
    result = {key: value for key, value in os.environ.items()
              if not key.upper().startswith(('LLAMA_ARG_', 'GGML_RPC_'))}
    result['LLAMA_ARG_OFFLINE'] = '1'
    return result


def _run(args, timeout, cancelled, *, text_output=False):
    started = time.monotonic()
    try:
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, creationflags=_HIDDEN,
                                   env=_environment())
    except OSError as exc:
        raise RuntimeError('無法啟動本機分析程式，請檢查模型和 FFmpeg 設定。') from exc
    try:
        while True:
            if cancelled and cancelled():
                raise InterruptedError('本機分析已取消')
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                raise TimeoutError('本機分析逾時')
            try:
                stdout, stderr = process.communicate(timeout=min(.4, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode:
            # Don't return model logs: they may contain local paths or prompt data.
            raise RuntimeError('本機分析程式無法處理這個素材或模型。')
        if text_output:
            return stdout.decode('utf-8', errors='replace').strip()
        return None
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def describe_frames(media, times, ffmpeg, data_dir, *, cancelled=None, timeout=180):
    """Describe 1–4 source-relative time points using local inference only.

    ``media`` is the editor's media record; no raw frame bytes are returned.
    A callback may cancel a running subprocess. ``timeout`` bounds each
    inference; frame extraction has a separate 45-second bound.
    """
    if not isinstance(times, (list, tuple)) or not 1 <= len(times) <= 4:
        raise ValueError('請指定 1 至 4 個素材時間點。')
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 1 <= timeout <= 600:
        raise ValueError('本機分析逾時設定無效。')
    binary, model, mmproj = model_paths()
    validated = []
    for value in times:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError('素材時間點必須是有限數字。')
        source, stamp, _, _ = _frame_params(media, value, 640, 0)
        if media.get('type') == 'image' and float(value) != 0:
            raise ValueError('圖片僅能分析時間 0。')
        validated.append((source, stamp))
    source = validated[0][0]
    data_dir = Path(data_dir).resolve()
    assert_local_path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    acquired = False
    try:
        while not acquired:
            if cancelled and cancelled():
                raise InterruptedError('本機分析已取消')
            acquired = _LOCK.acquire(timeout=.2)
        stamps = [stamp for _, stamp in validated]
        decoder = None if media.get('type') == 'image' else ffmpeg

        def current_key():
            return vision_cache.cache_key(source, _preview_source(source, media), decoder,
                                          (binary, model, mmproj), _PROMPT, stamps)

        preview = _preview_source(source, media)
        key = vision_cache.cache_key(source, preview, decoder, (binary, model, mmproj), _PROMPT, stamps)
        result = vision_cache.lookup(data_dir, key, stamps)
        if cancelled and cancelled():
            raise InterruptedError('本機分析已取消')
        if result is not None:
            return {**result, 'cache_hit': True}
        with tempfile.TemporaryDirectory(prefix='local-vision-', dir=data_dir) as folder:
            samples = []
            device = 'gpu_preferred'
            for index, (_, stamp) in enumerate(validated):
                frame = Path(folder) / f'frame-{index}.png'
                if media.get('type') == 'image':
                    with Image.open(source) as image:
                        image = ImageOps.exif_transpose(image).convert('RGB')
                        image.thumbnail((640, 640), Image.Resampling.LANCZOS)
                        image.save(frame, 'PNG')
                else:
                    arguments = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-nostdin',
                                 '-protocol_whitelist', 'file,pipe,crypto,data', '-ss', f'{stamp:.6f}',
                                 '-i', str(preview), '-map', '0:v:0', '-vf',
                                 'scale=640:640:force_original_aspect_ratio=decrease', '-frames:v', '1',
                                 '-y', str(frame)]
                    _run(arguments, 45, cancelled)
                if not frame.is_file() or not frame.stat().st_size:
                    raise RuntimeError('無法擷取本機素材畫面。')
                common = [str(binary), '--offline', '-m', str(model), '--mmproj', str(mmproj),
                          '--image', str(frame), '-p', _PROMPT, '-n', '128', '--temp', '0', '-c', '4096']
                if device == 'gpu_preferred':
                    try:
                        answer = _run(common + ['--device', 'Vulkan0', '-ngl', '99'], timeout,
                                      cancelled, text_output=True)
                    except RuntimeError:
                        # A machine without Vulkan support can still use the CPU.
                        device = 'cpu_fallback'
                if device == 'cpu_fallback':
                    answer = _run(common + ['--device', 'none', '-ngl', '0', '--no-mmproj-offload'], timeout,
                                  cancelled, text_output=True)
                if not answer:
                    raise RuntimeError('本機視覺模型未回傳描述。')
                samples.append({'time': stamp, 'description': answer[:2000]})
            result = {'backend': 'qwen3_vl_local', 'model': model.name, 'device': device,
                      'samples': samples}
            if cancelled and cancelled():
                raise InterruptedError('本機分析已取消')
            if key is not None:
                if current_key() != key:
                    raise ValueError('畫面描述期間素材或模型已變更，請重新分析')
                vision_cache.store(data_dir, key, result)
            return {**result, 'cache_hit': False}
    finally:
        if acquired:
            _LOCK.release()
