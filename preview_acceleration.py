"""Create browser-compatible preview proxies, preferring NVIDIA hardware.

All media remains on the local machine. CUDA filters and hardware decoding are
optional: unsupported codecs, pixel formats, rotations or drivers fall back to
the original software pipeline. A successful command is required before the
caller promotes the temporary file to its final destination.
"""
from __future__ import annotations

import subprocess
import re
from pathlib import Path


def render_proxy(ffmpeg: str, source: str, temporary: Path, gpu_processing: bool = False) -> str:
    """Render a proxy into *temporary*. Return ``cuda`` or ``cpu``.

    When requested, CUDA decoding yields device frames resized by scale_cuda and
    encoded by NVENC. Audio remains on the CPU. On failure, the incomplete
    temporary file is removed before the software fallback is attempted.
    """
    if type(gpu_processing) is not bool:
        raise ValueError('GPU 預覽選項必須是 true 或 false')
    temp = Path(temporary)
    common = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y']
    maps = ['-map', '0:v:0', '-map', '0:a:0?']
    factor = r'trunc(iw*min(1\,720/max(iw\,ih))/2)*2'
    height = r'trunc(ih*min(1\,720/max(iw\,ih))/2)*2'
    audio = ['-c:a', 'aac', '-b:a', '96k', '-movflags', '+faststart', str(temp)]
    gpu = (common + ['-hwaccel', 'cuda', '-hwaccel_output_format', 'cuda', '-i', str(source)] + maps
           + ['-vf', f'scale_cuda=w={factor}:h={height}:format=nv12', '-c:v', 'h264_nvenc',
              '-preset', 'p1', '-cq', '28'] + audio)
    cpu = (common + ['-i', str(source)] + maps
           + ['-vf', f'scale={factor}:{height}', '-c:v', 'libx264', '-preset', 'ultrafast',
              '-crf', '28', '-pix_fmt', 'yuv420p'] + audio)

    def run(args):
        return subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              text=True, encoding='utf-8', errors='replace',
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    # FFmpeg may silently ignore a display matrix (rotation or mirroring) on
    # CUDA frames. Inspect only the container headers, then conservatively use
    # the software path when orientation metadata or an uncertain probe occurs.
    # FFmpeg's header-only invocation returns nonzero because it has no output.
    safe_for_cuda = False
    if gpu_processing:
        try:
            probe = subprocess.run([str(ffmpeg), '-hide_banner', '-i', str(source)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   text=True, encoding='utf-8', errors='replace', timeout=15,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            header = probe.stderr or ''
            has_orientation = 'displaymatrix' in header.lower() or bool(re.search(r'^\s*rotate\s*:', header, re.I | re.M))
            safe_for_cuda = bool(re.search(r'Stream #0:[^\n]*Video:', header)) and not has_orientation
        except (OSError, subprocess.TimeoutExpired):
            pass
    if safe_for_cuda:
        try:
            result = run(gpu)
            if result.returncode == 0 and temp.is_file() and temp.stat().st_size:
                return 'cuda'
        except OSError:
            # The software attempt below will report an actionable error if FFmpeg
            # itself cannot be started.
            pass
    temp.unlink(missing_ok=True)
    try:
        result = run(cpu)
        if result.returncode or not temp.is_file() or not temp.stat().st_size:
            raise RuntimeError((result.stderr or '預覽檔案未建立')[-700:])
        return 'cpu'
    except Exception:
        temp.unlink(missing_ok=True)
        raise
