"""Validate local export settings and generate FFmpeg output arguments.

The editor always renders the whole timeline graph first. Output-side seeking
then cuts both streams together, preserving effects and audio synchronization.
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import sys
import json
import threading
from functools import lru_cache
from pathlib import Path

_CODECS = {
    'raw_rgb': {'encoder': 'rawvideo', 'label': '未壓縮 RGB + PCM', 'formats': ('mov',), 'audio': 'pcm_f32le'},
    'h264': {'encoder': 'libx264', 'label': 'H.264 (CPU)', 'formats': ('mp4', 'mov', 'mkv'), 'audio': 'aac'},
    'hevc': {'encoder': 'libx265', 'label': 'H.265 / HEVC (CPU)', 'formats': ('mp4', 'mov', 'mkv'), 'audio': 'aac'},
    'h264_nvenc': {'encoder': 'h264_nvenc', 'label': 'H.264 (NVIDIA GPU)', 'formats': ('mp4', 'mov', 'mkv'), 'audio': 'aac'},
    'hevc_nvenc': {'encoder': 'hevc_nvenc', 'label': 'H.265 / HEVC (NVIDIA GPU)', 'formats': ('mp4', 'mov', 'mkv'), 'audio': 'aac'},
    'vp9': {'encoder': 'libvpx-vp9', 'label': 'VP9 (CPU)', 'formats': ('webm', 'mkv'), 'audio': 'libopus'},
}
_FORMATS = ('mp4', 'mov', 'mkv', 'webm')
_DIALOG_LOCK = threading.Lock()
_WINDOWS_RESERVED = re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', re.I)


def assert_local_path(value: str | Path) -> None:
    """Reject Windows UNC and mapped network drives before accessing a path.

    Call again after resolving symlinks so a local-looking link to a network
    target is rejected too. This check is a no-op outside Windows.
    """
    if os.name != 'nt':
        return
    path = Path(value)
    raw = str(path)
    if raw.startswith(('\\\\', '//')):
        raise ValueError('請選擇本機磁碟，不能使用網路資料夾')
    drive = path.drive
    if drive:
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(drive + '\\') == 4:  # DRIVE_REMOTE
            raise ValueError('請選擇本機磁碟，不能使用網路磁碟機')


def _known_windows_directory(folder: int) -> str | None:
    """Return a Windows shell folder without accessing it."""
    if os.name == 'nt':
        try:
            import ctypes
            buffer = ctypes.create_unicode_buffer(32768)
            if ctypes.windll.shell32.SHGetFolderPathW(None, folder, None, 0, buffer) == 0:
                return buffer.value
        except (AttributeError, OSError, ValueError):
            pass
    return None


def _existing_local_directory(value: str | Path | None) -> str | None:
    """Validate locality before accessing and after resolving a candidate."""
    if not value:
        return None
    try:
        path = Path(value).expanduser()
        if not path.is_absolute():
            return None
        assert_local_path(path)
        resolved = path.resolve()
        assert_local_path(resolved)
        return str(resolved) if resolved.is_dir() else None
    except (ValueError, OSError, RuntimeError):
        return None


def default_export_directory() -> str:
    """Return a safe existing local directory, preferring the Videos folder."""
    known = _known_windows_directory(14)
    try:
        home = Path.home()
    except (RuntimeError, OSError):
        home = None
    candidates = [known, home / 'Videos' if home else None, home,
                  os.environ.get('LOCALAPPDATA'), Path(__file__).parent]
    for candidate in candidates:
        local = _existing_local_directory(candidate)
        if local:
            return local
    raise ValueError('找不到可用的本機資料夾，請選擇本機磁碟上的儲存位置')


def default_project_directory() -> str:
    """Suggest a shared project directory on the user's actual Desktop."""
    local = _existing_local_directory(_known_windows_directory(16))
    if not local:
        try:
            local = _existing_local_directory(Path.home() / 'Desktop')
        except (OSError, RuntimeError):
            local = None
    return str(Path(local or default_export_directory()) / '灰柴剪輯室')


def default_export_filename(name: str) -> str:
    """Suggest a valid filename without ever changing the user's project name."""
    name = name if isinstance(name, str) else ''
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', '_', name).strip(' .')[:120].rstrip(' .')
    if not name or _WINDOWS_RESERVED.match(name):
        return '我的影片'
    return name


def pick_export_directory(initial_path: str | None = None, purpose: str = 'export') -> dict:
    """Open one native folder chooser in a child process after an explicit UI click."""
    if initial_path is not None and not isinstance(initial_path, str):
        raise ValueError('資料夾路徑無效')
    titles = {'export':'選擇影片儲存資料夾', 'media':'選擇素材資料夾', 'project':'選擇專案的上層資料夾'}
    if purpose not in titles:
        raise ValueError('資料夾用途無效')
    title = titles[purpose]
    initial = _existing_local_directory(initial_path)
    if not initial and purpose == 'project':
        project_directory = Path(default_project_directory())
        initial = _existing_local_directory(project_directory) or str(project_directory.parent)
    initial = initial or default_export_directory()
    if not _DIALOG_LOCK.acquire(blocking=False):
        raise ValueError('資料夾選擇視窗已開啟')
    code = (
        'import json,sys,tkinter as tk\n'
        'from tkinter import filedialog\n'
        'root=tk.Tk(); root.title("剪輯室檔案選擇"); root.geometry("1x1+0+0"); root.attributes("-topmost", True); root.update()\n'
        'try:\n'
        ' p=filedialog.askdirectory(parent=root,title=sys.argv[2],initialdir=sys.argv[1],mustexist=True)\n'
        ' print(json.dumps({"path":p},ensure_ascii=True),flush=True)\n'
        'finally: root.destroy()\n'
    )
    try:
        result = subprocess.run([sys.executable, '-c', code, initial, title], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding='utf-8', errors='replace', timeout=300,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            raise ValueError('無法開啟資料夾選擇視窗，請直接輸入資料夾路徑')
        try:
            selected = json.loads(result.stdout)['path']
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError('無法讀取選擇結果，請直接輸入資料夾路徑') from exc
        if not selected:
            return {'path': '', 'cancelled': True}
        assert_local_path(selected)
        selected_path = Path(selected).resolve()
        assert_local_path(selected_path)
        if not selected_path.is_dir(): raise ValueError('選擇的資料夾不存在')
        return {'path': str(selected_path), 'cancelled': False}
    except subprocess.TimeoutExpired as exc:
        raise ValueError('資料夾選擇逾時，請重新選擇') from exc
    finally:
        _DIALOG_LOCK.release()


def _validate_filename(path: Path) -> None:
    name = path.name
    if not name or len(name) > 255 or re.search(r'[\x00-\x1f<>:"/\\|?*]', name):
        raise ValueError('檔名不能包含 / \\ : * ? " < > | 或控制字元，且長度不可超過 255 字')
    if name.endswith((' ', '.')) or _WINDOWS_RESERVED.match(name):
        raise ValueError('檔名不可使用 Windows 保留名稱，或以空白、句點結尾')


def validate_output_rotation(value):
    """Clockwise angles are positive; counterclockwise ones are negative."""
    if type(value) is not int or not -180 <= value <= 180:
        raise ValueError('全片旋轉角度須為 -180° 至 180° 的整數')
    return value


def rotated_frame_size(width, height, angle):
    """Return the even-sized bounds that contain the full rotated frame."""
    turn = abs(angle)
    if turn in (0, 180):
        return width, height
    if turn == 90:
        return height, width
    radians = math.radians(turn)
    cosine, sine = abs(math.cos(radians)), math.sin(radians)
    rotated_width = 2 * math.ceil((width * cosine + height * sine) / 2)
    rotated_height = 2 * math.ceil((height * cosine + width * sine) / 2)
    return rotated_width, rotated_height


def project_output_size(project):
    width, height = rotated_frame_size(project['width'], project['height'], project.get('output_rotation', 0))
    limit = max(width, height)
    if limit <= 3840:
        return width, height
    return max(64, 2 * math.floor(width * 1920 / limit)), max(64, 2 * math.floor(height * 1920 / limit))


def maximum_export_size(width, height):
    factor = 3840 / max(width, height)
    return tuple(max(64, min(3840, 2 * round(size * factor / 2))) for size in (width, height))


def render_canvas_size(project, options):
    """Compose a master at export resolution before rotating or reframing it."""
    width, height = project['width'], project['height']
    if options['codec'] != 'raw_rgb':
        return width, height
    rotated = rotated_frame_size(width, height, project.get('output_rotation', 0))
    ratios = options['output_width'] / rotated[0], options['output_height'] / rotated[1]
    factor = max(ratios) if options['output_fit'] == 'cover' else min(ratios)
    factor = min(max(1, factor), 3840 / max(width, height))
    return tuple(max(64, min(3840, 2 * round(size * factor / 2))) for size in (width, height))


def export_size(request: dict, width: int, height: int) -> tuple[int, int]:
    """Validate optional export-only dimensions, preserving project settings."""
    w, h = request.get('output_width'), request.get('output_height')
    if w is None and h is None:
        return int(width), int(height)
    if w is None or h is None:
        raise ValueError('請同時提供輸出寬度與高度')
    vals = []
    for value in (w, h):
        value = _number(value, '輸出解析度')
        if not value.is_integer() or value < 64 or value > 3840 or int(value) % 2:
            raise ValueError('輸出寬度與高度須為 64 至 3840 之間的偶數像素')
        vals.append(int(value))
    return vals[0], vals[1]


@lru_cache(maxsize=4)
def _available_encoders(ffmpeg: str) -> frozenset[str]:
    try:
        result = subprocess.run([ffmpeg, '-hide_banner', '-encoders'], check=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding='utf-8', errors='replace',
                                timeout=15, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f'無法檢查 FFmpeg 編碼器：{exc}') from exc
    return frozenset(m.group(1) for line in result.stdout.splitlines()
                     if (m := re.match(r'^\s*[VAS][A-Z.]{5}\s+(\S+)', line)))


@lru_cache(maxsize=32)
def _encoder_works(ffmpeg: str, encoder: str, width: int = 1280, height: int = 720) -> bool:
    """A listed hardware encoder may still lack a usable GPU or driver."""
    try:
        proc = subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
                               '-i', f'color=black:s={width}x{height}:r=1:d=1',
                               '-frames:v', '1', '-c:v', encoder, '-f', 'null', '-'],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=20,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def capabilities(ffmpeg: str) -> dict:
    available = _available_encoders(str(ffmpeg))
    codecs = [{'id': name, 'label': spec['label'], 'formats': list(spec['formats'])}
              for name, spec in _CODECS.items()
              if spec['encoder'] in available and spec['audio'] in available
              and (not name.endswith('_nvenc') or _encoder_works(str(ffmpeg), spec['encoder']))]
    supported = [fmt for fmt in _FORMATS if any(fmt in c['formats'] for c in codecs)]
    return {'formats': supported, 'codecs': codecs, 'bitrate_kbps_min': 100,
            'bitrate_kbps_max': 100000, 'range_units': 'seconds',
            'default_codec': 'raw_rgb', 'default_format': 'mov', 'limit_audio_peak': True}


def _number(value, name: str) -> float:
    if isinstance(value, bool): raise ValueError(f'{name} 必須是數字')
    try: result = float(value)
    except (TypeError, ValueError): raise ValueError(f'{name} 必須是數字') from None
    if not math.isfinite(result): raise ValueError(f'{name} 必須是有限數字')
    return result


def export_range(request: dict, total: float) -> tuple[float, float]:
    total = _number(total, '專案長度')
    if total <= 0:
        raise ValueError('時間軸沒有內容')
    start = _number(request.get('range_start', 0), '輸出起點')
    end_value = request.get('range_end')
    end = total if end_value is None else _number(end_value, '輸出終點')
    if start < 0 or end > total + 1e-6 or end <= start or end - start < .05:
        raise ValueError('輸出範圍需位於時間軸內，且至少為 0.05 秒')
    return start, min(end, total)


def resolve_export(path: str, request: dict | None, total: float, ffmpeg: str,
                   width: int = 1280, height: int = 720) -> dict:
    """Resolve and validate the output extension, codec, bitrate and timeline range."""
    request = request or {}
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise ValueError('請提供完整的影片輸出路徑')
    assert_local_path(path)
    target = Path(path).resolve()
    assert_local_path(target)
    _validate_filename(target)
    container = target.suffix.lower().lstrip('.')
    if container not in _FORMATS:
        raise ValueError('輸出格式須為 MP4、MOV、MKV 或 WebM')
    if target.exists(): raise ValueError('輸出檔案已存在，請使用其他檔名')
    if not target.parent.is_dir(): raise ValueError('輸出資料夾不存在')

    default = {'webm': 'vp9', 'mov': 'raw_rgb'}.get(container, 'h264')
    if container == 'mov' and request.get('bitrate_kbps') is not None:
        default = 'h264'
    codec = request.get('codec') or default
    if not isinstance(codec, str) or codec not in _CODECS: raise ValueError('不支援的影片編碼器')
    spec = _CODECS[codec]
    if container not in spec['formats']: raise ValueError('影片格式與編碼器不相容')
    available = _available_encoders(str(ffmpeg))
    if spec['encoder'] not in available or spec['audio'] not in available:
        raise ValueError(f'{spec["label"]} 或對應音訊編碼器在這台電腦無法使用')
    if codec == 'raw_rgb':
        width, height = maximum_export_size(width, height)
    output_width, output_height = export_size(request, width, height)
    output_fit = request.get('output_fit', 'contain')
    if output_fit not in ('contain', 'cover'):
        raise ValueError('畫面填滿方式須為完整顯示或置中裁切')
    gpu_processing = request.get('gpu_processing', False)
    if not isinstance(gpu_processing, bool):
        raise ValueError('GPU 畫面處理設定必須為開啟或關閉')
    if codec == 'raw_rgb' and gpu_processing:
        raise ValueError('未壓縮 RGB 匯出使用 CPU，請關閉 GPU 縮放')
    limit_audio_peak = request.get('limit_audio_peak', codec != 'raw_rgb')
    if type(limit_audio_peak) is not bool:
        raise ValueError('限制音訊峰值必須為開啟或關閉')
    if codec == 'raw_rgb' and limit_audio_peak:
        raise ValueError('未壓縮 PCM 匯出保留原混音，請關閉限制音訊峰值')
    if codec.endswith('_nvenc') and not _encoder_works(str(ffmpeg), spec['encoder'], output_width, output_height):
        raise ValueError(f'{spec["label"]} 在此畫面尺寸無法使用，請選 CPU 編碼器或調整尺寸')

    start, end = export_range(request, total)

    bitrate = request.get('bitrate_kbps')
    if bitrate is not None:
        if codec == 'raw_rgb':
            raise ValueError('未壓縮 RGB 不使用目標位元率')
        bitrate = _number(bitrate, '影片位元率')
        if bitrate < 100 or bitrate > 100000 or not bitrate.is_integer():
            raise ValueError('影片位元率須為 100–100000 kbps 的整數')
        bitrate = int(bitrate)
    return {'path': str(target), 'container': container, 'codec': codec,
            'bitrate_kbps': bitrate, 'range_start': start, 'range_end': end,
            'duration': end - start, 'output_width': output_width, 'output_height': output_height,
            'output_fit': output_fit, 'gpu_processing': gpu_processing,
            'limit_audio_peak': limit_audio_peak}


def output_args(options: dict) -> list[str]:
    """Build FFmpeg output-side flags from a previously validated result."""
    spec = _CODECS[options['codec']]
    args = ['-ss', f'{options["range_start"]:.9g}', '-t', f'{options["duration"]:.9g}',
            '-c:v', spec['encoder'], '-pix_fmt', 'rgb24' if options['codec'] == 'raw_rgb' else 'yuv420p']
    if options['codec'] == 'raw_rgb':
        args += ['-tag:v', 'raw ']
    elif options['codec'] == 'vp9':
        args += ['-deadline', 'good', '-cpu-used', '4']
        if options['bitrate_kbps'] is None: args += ['-crf', '32', '-b:v', '0']
    elif options['codec'].endswith('_nvenc'):
        args += ['-preset', 'p4']
    else:
        args += ['-preset', 'veryfast']
    if options['bitrate_kbps'] is not None: args += ['-b:v', f'{options["bitrate_kbps"]}k']
    args += ['-c:a', spec['audio']]
    if options['container'] in ('mp4', 'mov'): args += ['-movflags', '+faststart']
    args += ['-f', 'matroska' if options['container'] == 'mkv' else options['container']]
    return args
