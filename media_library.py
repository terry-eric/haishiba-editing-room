"""Local media screening helpers. No media are uploaded or modified."""
from __future__ import annotations

import datetime as dt
import hashlib
import math
import os
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageOps
from export_options import assert_local_path

_EXTENSIONS = frozenset({'.mp4', '.mov', '.mkv', '.m4v', '.avi', '.webm', '.gif', '.apng',
                         '.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg',
                         '.jpg', '.jpeg', '.png', '.webp'})
_MAX_FILES = 1000
_CACHE_LOCK = threading.RLock()
_FRAME_LOCKS = {}
_THUMBNAILS = {}
_THUMBNAIL_EXECUTOR = ThreadPoolExecutor(max_workers=3, thread_name_prefix='screening-thumbnail')
_HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def _local_existing(value, *, directory=False):
    if not isinstance(value, (str, Path)) or not str(value).strip():
        raise ValueError('請提供本機完整路徑')
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError('請提供本機完整路徑')
    assert_local_path(path)
    path = path.resolve(strict=True)
    assert_local_path(path)
    if not (path.is_dir() if directory else path.is_file()):
        raise ValueError('找不到指定資料夾' if directory else '找不到本機素材')
    return path


def _number(value, label):
    if isinstance(value, bool):
        raise ValueError(f'{label}必須是數字')
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'{label}必須是數字') from None
    if not math.isfinite(value):
        raise ValueError(f'{label}必須是有限數字')
    return value


def screening(media):
    """Return normalized screening defaults without mutating legacy projects."""
    duration = _number(media.get('duration'), '素材時長')
    if duration <= 0:
        raise ValueError('素材時長無效')
    old = media.get('screening') or {}
    if not isinstance(old, dict):
        raise ValueError('素材篩選資料無效')
    result = {'verdict': old.get('verdict', 'unmarked'), 'rating': old.get('rating', 0), 'note': old.get('note', ''),
              'tags': old.get('tags', []), 'source_in': old.get('source_in', 0), 'source_out': old.get('source_out', duration)}
    return _validated_screening(result, duration)


def _validated_screening(value, duration):
    if value['verdict'] not in ('unmarked', 'favorite', 'reject'):
        raise ValueError('素材標記無效')
    note = value['note']
    if not isinstance(note, str) or len(note) > 500:
        raise ValueError('篩選說明必須為 500 字以內的文字')
    tags = value['tags']
    if not isinstance(tags, list) or len(tags) > 20:
        raise ValueError('分類標籤必須是最多 20 個項目的清單')
    normalized_tags = []
    seen = set()
    for tag in tags:
        if not isinstance(tag, str):
            raise ValueError('分類標籤必須是文字')
        tag = tag.strip()
        if not tag or len(tag) > 40 or any(ord(c) < 32 or ord(c) == 127 for c in tag):
            raise ValueError('分類標籤需介於 1 到 40 字，且不能包含控制字元')
        key = tag.casefold()
        if key not in seen:
            normalized_tags.append(tag)
            seen.add(key)
    rating = _number(value['rating'], '評分')
    if not rating.is_integer() or not 0 <= rating <= 5:
        raise ValueError('評分必須為 0 至 5 的整數')
    start = _number(value['source_in'], '入點')
    end = _number(value['source_out'], '出點')
    if start < 0 or end > duration + 1e-6 or end - start < .05:
        raise ValueError('素材入出點須位於來源範圍，且至少相隔 0.05 秒')
    return {'verdict': value['verdict'], 'rating': int(rating), 'note': note,
            'tags': normalized_tags, 'source_in': start, 'source_out': min(end, duration)}


def set_screening(media, changes):
    """Validate all requested changes before mutating an in-memory media item."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError('請提供篩選設定')
    allowed = {'verdict', 'rating', 'source_in', 'source_out', 'note', 'tags'}
    if set(changes) - allowed:
        raise ValueError('不支援的素材篩選設定')
    value = screening(media)
    value.update(changes)
    result = _validated_screening(value, _number(media.get('duration'), '素材時長'))
    media['screening'] = result
    return result


def _creation_time(path):
    """Read embedded capture time where present, without guessing a timezone."""
    if path.suffix.lower() in {'.jpg', '.jpeg', '.png', '.webp'}:
        try:
            with Image.open(path) as im:
                exif = im.getexif()
                value = exif.get(36867) or exif.get(306)
                if value:
                    return str(value)[:80]
        except (OSError, ValueError):
            return None
    else:
        try:
            import av
            with av.open(str(path)) as container:
                value = container.metadata.get('creation_time')
                if value:
                    return str(value)[:80]
        except Exception:
            return None
    return None


def media_details(media):
    """Read size and dates for both newly imported and existing local media."""
    path = _local_existing(media['path'])
    st = path.stat()
    return {'size_bytes': st.st_size,
            'modified_at': dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).isoformat(),
            'captured_at': _creation_time(path)}


def collect_folder(folder, probe, known_paths=()):
    """Probe supported direct children; return per-file results without editing a project.

    This deliberately excludes DJI .LRF proxy sidecars and never follows a
    symlink outside the selected folder. More than 1,000 candidates is rejected
    before probing rather than partially importing an unannounced subset.
    """
    root = _local_existing(folder, directory=True)
    candidates = sorted((p for p in root.iterdir() if p.suffix.lower() in _EXTENSIONS),
                        key=lambda p: p.name.casefold())
    if len(candidates) > _MAX_FILES:
        raise ValueError(f'資料夾中可匯入的素材超過 {_MAX_FILES} 個，請分批處理')
    known = {os.path.normcase(str(Path(p))) for p in known_paths if isinstance(p, (str, Path))}
    result = {'media': [], 'skipped': [], 'errors': [], 'examined': len(candidates)}
    for entry in candidates:
        try:
            path = _local_existing(entry)
            if not path.is_relative_to(root):
                raise ValueError('素材連結指向所選資料夾以外')
            key = os.path.normcase(str(path))
            if key in known:
                result['skipped'].append(str(path))
                continue
            record = probe(str(path))
            if not isinstance(record, dict):
                raise ValueError('無法讀取素材資料')
            record.update(media_details(record))
            record['screening'] = screening(record)
            result['media'].append(record)
            known.add(key)
        except Exception as exc:
            result['errors'].append({'path': str(entry), 'error': str(exc)})
    return result


def _frame_params(media, seconds, max_edge, rotation):
    if media.get('type') not in ('video', 'image'):
        raise ValueError('此素材沒有可擷取的畫面')
    source = _local_existing(media.get('path', ''))
    timestamp = _number(seconds, '畫面時間')
    duration = _number(media.get('duration'), '素材時長')
    if timestamp < 0 or (media['type'] == 'video' and timestamp >= duration):
        raise ValueError('畫面時間須位於素材長度內')
    if media['type'] == 'image':
        timestamp = 0.0
    edge = _number(max_edge, '預覽尺寸')
    if not edge.is_integer() or not 64 <= edge <= 1024:
        raise ValueError('預覽尺寸須為 64 至 1024 像素')
    angle = _number(rotation, '旋轉角度')
    if not angle.is_integer() or int(angle) not in (0, 90, 180, 270):
        raise ValueError('旋轉角度須為 0、90、180 或 270')
    return source, timestamp, int(edge), int(angle)


def _preview_source(source, media):
    """Reuse a compatible same-folder DJI proxy without changing source identity."""
    if media.get('type') != 'video' or source.suffix.lower() != '.mp4':
        return source
    try:
        import av
        duration = _number(media.get('duration'), '素材時長')
        for extension in ('.LRF', '.lrf'):
            candidate = source.with_suffix(extension)
            if not candidate.is_file():
                continue
            proxy = _local_existing(candidate)
            if proxy.parent != source.parent:
                continue
            with av.open(str(proxy), options={'protocol_whitelist':'file,pipe,crypto,data'}) as container:
                stream = next((s for s in container.streams.video
                               if not (s.disposition & av.stream.Disposition.attached_pic)), None)
                length = float(container.duration / av.time_base) if container.duration else 0
                if stream and stream.codec_context.name == 'h264' and abs(length - duration) <= .5:
                    return proxy
    except Exception:
        # A missing, inaccessible or damaged proxy must not block the source.
        pass
    return source


def extract_frame(media, seconds, ffmpeg, data_dir, max_edge=960, rotation=0):
    """Return a low-bandwidth local JPEG cache path at a source-relative time.

    The source file is never changed. Seeking and encoding run without a shell;
    cache identity includes file stats, requested time, resolution and rotation.
    """
    source, timestamp, edge, angle = _frame_params(media, seconds, max_edge, rotation)
    st = source.stat()
    preview = _preview_source(source, media)
    preview_stat = preview.stat()
    identity = (f'{source}\0{st.st_size}\0{st.st_mtime_ns}\0{preview}\0'
                f'{preview_stat.st_size}\0{preview_stat.st_mtime_ns}\0{timestamp:.6f}\0{edge}\0{angle}')
    key = hashlib.sha256(identity.encode('utf-8')).hexdigest()
    cache = Path(data_dir).resolve() / 'screening-frames'
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / (key + '.jpg')
    with _CACHE_LOCK:
        lock = _FRAME_LOCKS.setdefault(key, threading.Lock())
    with lock:
        if not target.is_file():
            fd, tmp_name = tempfile.mkstemp(prefix='.frame-', suffix='.jpg', dir=cache)
            os.close(fd)
            temporary = Path(tmp_name)
            try:
                if media['type'] == 'image':
                    with Image.open(source) as image:
                        image = ImageOps.exif_transpose(image).convert('RGB')
                        if angle:
                            image = image.rotate(-angle, expand=True)
                        image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
                        image.save(temporary, 'JPEG', quality=85, optimize=True)
                else:
                    rotate = {0: '', 90: 'transpose=clock,', 180: 'hflip,vflip,',
                              270: 'transpose=cclock,'}[angle]
                    filters = rotate + f'scale={edge}:{edge}:force_original_aspect_ratio=decrease'
                    args = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-nostdin',
                            '-ss', f'{timestamp:.6f}', '-i', str(preview), '-map', '0:v:0',
                            '-vf', filters, '-frames:v', '1', '-q:v', '3', '-y', str(temporary)]
                    result = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                            timeout=45, creationflags=_HIDDEN)
                    if result.returncode or not temporary.is_file() or not temporary.stat().st_size:
                        raise ValueError('無法擷取此時間的畫面')
                # Validate before publishing a completed cache file.
                with Image.open(temporary) as image:
                    image.verify()
                os.replace(temporary, target)
            except subprocess.TimeoutExpired as exc:
                raise ValueError('擷取畫面逾時') from exc
            finally:
                temporary.unlink(missing_ok=True)
        with Image.open(target) as image:
            width, height = image.size
    return {'path': str(target), 'time': timestamp, 'width': width, 'height': height,
            'using_proxy': preview != source}


def thumbnail_status(media, ffmpeg, data_dir):
    """Start or read an asynchronous thumbnail extraction job."""
    if media.get('type') not in ('video', 'image'):
        return {'status': 'unavailable'}
    source = _local_existing(media.get('path', ''))
    st = source.stat()
    preview = _preview_source(source, media)
    preview_stat = preview.stat()
    identity = (f'{source}\0{st.st_size}\0{st.st_mtime_ns}\0{preview}\0'
                f'{preview_stat.st_size}\0{preview_stat.st_mtime_ns}')
    key = hashlib.sha256(identity.encode('utf-8')).hexdigest()
    with _CACHE_LOCK:
        result = _THUMBNAILS.get(key)
        if result:
            return dict(result)
        _THUMBNAILS[key] = {'status': 'running'}
    def run():
        try:
            duration = _number(media.get('duration'), '素材時長')
            stamp = min(1.0, duration * .1) if media['type'] == 'video' else 0.0
            data = extract_frame(dict(media), stamp, ffmpeg, data_dir, max_edge=360)
            state = {'status': 'ready', **data}
        except Exception as exc:
            state = {'status': 'failed', 'error': str(exc)}
        with _CACHE_LOCK:
            _THUMBNAILS[key] = state
    _THUMBNAIL_EXECUTOR.submit(run)
    return {'status': 'running'}
