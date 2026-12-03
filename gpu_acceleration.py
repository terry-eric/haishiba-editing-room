"""Local, capability-tested CUDA support for the editor's export pipeline."""
from functools import lru_cache
import subprocess


@lru_cache(maxsize=4)
def cuda_available(ffmpeg: str) -> bool:
    """Check actual upload, CUDA scaling and download, not just filter listings."""
    try:
        result = subprocess.run(
            [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin',
             '-f', 'lavfi', '-i', 'color=black:s=128x128:r=1:d=1',
             '-vf', 'format=yuv420p,hwupload_cuda,scale_cuda=64:64,hwdownload,format=yuv420p',
             '-frames:v', '1', '-f', 'null', '-'],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=20,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
