"""Render reusable transitions independently of their catalogue example footage."""
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
import math
import subprocess
import threading
import uuid

from PIL import Image
from fx30_effects import EFFECTS, PRESETS as BASE_PRESETS, Painter, Preset
import matte_playback
import ride_templates

MATTES = [Preset(int(entry['id'].split('-')[-1]), entry['id'], entry['name'], entry['group'],
                 entry['description'], ('before','after'))
          for entry in ride_templates.catalogue()['items'] if entry['kind'] == 'matte']
PRESETS = [*BASE_PRESETS, *MATTES]

BY_KEY = {p.key: p for p in PRESETS}
RENDER_LOCK = threading.Lock()
FPS = 30
FRAMES = 72


def component(preset):
    if preset in MATTES:
        file = matte_playback.movie(preset.key)
        if not file.is_file(): raise ValueError('動態遮罩影片遺失')
        return file, '動態遮罩 · ' + preset.name
    folder = Path(__file__).resolve().parent / 'transition_parts'
    for ext, label in [('.mov', '透明光效'), ('.mp4', '動態遮罩')]:
        file = folder / (preset.key + ext)
        if file.is_file():
            return file, label + ' · ' + preset.name
    raise ValueError('此轉場需要取樣前後鏡頭')


def size_for(project):
    w, h = project['width'], project['height']
    scale = min(1, 1280 / max(w, h))
    return tuple(max(4, 2 * round(v * scale / 2)) for v in (w, h))


def collect(project, request):
    preset = BY_KEY.get(request.get('key'))
    if not preset:
        raise ValueError('找不到轉場')
    ids = request.get('sources')
    if not isinstance(ids, list) or len(ids) not in ({2, 3} if len(preset.clips) == 3 else {2}):
        raise ValueError('請選擇轉場使用的前後素材')
    sources = []
    library = {m['id']: m for m in project['media']}
    for info in ids:
        if not isinstance(info, dict):
            raise ValueError('素材來源無效')
        media = library.get(info.get('id'))
        if not media or media['type'] not in ('video', 'image'):
            raise ValueError('請從目前專案選擇影片或圖片')
        start = float(info.get('start', 0))
        if not math.isfinite(start) or start < 0 or start >= media['duration']:
            raise ValueError('素材起點超出可用範圍')
        sources.append((media['path'], start, media['type']))
    return preset, sources


def prepare(ffmpeg, source, index, folder, size):
    path, start, kind = source
    w, h = size
    scale = f'scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1'
    args = ['-ss', str(start)] if kind == 'video' else []
    mask = str(folder / f'{index}-%03d.jpg')
    # The furthest source lookup among the 30 presets is under 2.5 seconds.
    cmd = [ffmpeg, '-nostdin', '-loglevel', 'error', *args, '-i', path, '-an',
           '-vf', f'fps={FPS},{scale},tpad=stop_mode=clone:stop_duration=3',
           '-frames:v', '76', '-q:v', '2', '-threads', '2', '-start_number', '0', mask]
    if kind == 'image':
        cmd[cmd.index('-vf') + 1] = scale
        cmd[cmd.index('-frames:v') + 1] = '1'
    proc = subprocess.run(cmd, capture_output=True, timeout=90)
    if proc.returncode or not (folder / f'{index}-000.jpg').is_file():
        raise ValueError('無法解碼素材：' + Path(path).name)
    return len(list(folder.glob(f'{index}-*.jpg'))) - 1


def create(ffmpeg, project, request, output_dir):
    preset, sources = collect(project, request)
    if not RENDER_LOCK.acquire(blocking=False):
        raise ValueError('已有轉場正在產生，請稍後再試')
    destination = output_dir / f'{preset.key}-{uuid.uuid4().hex}.mp4'
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix='ride-transition-') as tmp:
            folder = Path(tmp)
            size = size_for(project)
            ends = [prepare(ffmpeg, src, i, folder, size) for i, src in enumerate(sources)]
            @lru_cache(maxsize=8)
            def frame(i, n):
                with Image.open(folder / f'{i}-{n:03}.jpg') as im:
                    return im.convert('RGB')
            def read(i, seconds):
                return frame(i, min(ends[i], max(0, round(seconds * FPS))))
            paint = Painter(*size)
            cmd = [ffmpeg, '-nostdin', '-loglevel', 'error', '-n', '-f', 'rawvideo',
                   '-pix_fmt', 'rgb24', '-s', f'{size[0]}x{size[1]}', '-r', str(FPS),
                   '-i', 'pipe:0', '-an', '-c:v', 'libx264', '-threads', '3', '-preset', 'veryfast',
                   '-crf', '17', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(destination)]
            with matte_playback.renderer(preset, EFFECTS, size) as effect, (folder/'encode.log').open('wb') as errors, subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errors) as proc:
                try:
                    for n in range(FRAMES):
                        t = n / FPS
                        a, b = read(0,t), read(1,t)
                        c = None
                        if len(preset.clips) == 3:
                            c = read(2,t) if len(sources) == 3 else paint.affine_zoom(a,1.17)
                        proc.stdin.write(effect(paint,a,b,c,t,read).tobytes())
                    proc.stdin.close()
                    if proc.wait(timeout=60):
                        raise ValueError('轉場編碼失敗')
                finally:
                    if proc.poll() is None:
                        proc.kill()
        return destination, preset.name
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    finally:
        RENDER_LOCK.release()
