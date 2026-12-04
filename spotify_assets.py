"""Read local spotDL pairs and fetch a single Spotify track on demand."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from export_options import assert_local_path

_TRACK = re.compile(
    r'https://open\.spotify\.com/(?:intl-[a-z0-9-]+/)?track/([a-z0-9]{22})/?(?:[?#]\S*)?',
    re.I,
)
_TIME = re.compile(r'\[(\d{1,4}):([0-5]\d)(?:[.:](\d{1,3}))?\]')
_WORD_TIME = re.compile(r'<\d{1,4}:[0-5]\d(?:[.:]\d{1,3})?>')
_OFFSET = re.compile(r'^\s*\[offset:\s*([+-]?\d{1,9})\]\s*$', re.I | re.M)
_DOWNLOAD = threading.Lock()
_TAG_LOOKUP = '''
import json, sys
from mutagen.id3 import ID3, ID3NoHeaderError
url, folder, files = json.load(sys.stdin)
from pathlib import Path
for filename in files:
    try:
        source = ID3(Path(folder) / filename).get("WOAS")
    except (ID3NoHeaderError, OSError, ValueError):
        continue
    if source and source.url == url:
        print(json.dumps(filename))
        break
'''


def library_path() -> Path:
    folder = Path(os.environ.get('RIDE_SPOTDL_LIBRARY') or Path.home() / 'Music' / 'spotDL').expanduser()
    assert_local_path(folder)
    folder = folder.resolve()
    assert_local_path(folder)
    return folder


def spotdl_executable() -> Path | None:
    configured = os.environ.get('RIDE_SPOTDL_EXE')
    local = os.environ.get('LOCALAPPDATA')
    candidates = [configured] if configured else [
        Path(local) / 'spotDL' / 'venv' / 'Scripts' / 'spotdl.exe' if local else None,
        shutil.which('spotdl'),
    ]
    for candidate in candidates:
        if candidate:
            path = Path(candidate)
            assert_local_path(path)
            if path.is_absolute() and path.is_file():
                path = path.resolve()
                assert_local_path(path)
                return path
    return None


def _files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(
        (file for file in folder.iterdir()
         if file.suffix.lower() == '.mp3' and not file.is_symlink()
         and file.resolve().parent == folder and file.is_file() and file.stat().st_size),
        key=lambda file: file.name.casefold(),
    )


def _read_lyrics(path: Path) -> str:
    if path.is_symlink() or path.resolve().parent != path.parent or not path.is_file():
        return ''
    with path.open('rb') as stream:
        raw = stream.read(256 * 1024 + 1)
    if len(raw) > 256 * 1024:
        return ''
    return raw.decode('utf-8-sig', errors='replace')


def read_lrc(path: Path) -> list[tuple[float, str]]:
    """Return timed lines only; a blank timed line ends the preceding cue."""
    data = _read_lyrics(path)
    offset_match = _OFFSET.search(data)
    # LRC positive offsets show lyrics earlier.
    offset = int(offset_match[1]) / 1000 if offset_match else 0
    events: dict[float, list[str]] = {}
    for row in data.splitlines():
        row = row.lstrip()
        times = []
        while tag := _TIME.match(row):
            minutes, seconds, fraction = tag.groups()
            timestamp = 60 * int(minutes) + int(seconds) + float(f'0.{fraction or 0}')
            times.append(round(max(0, timestamp - offset), 3))
            row = row[tag.end():]
        line = _WORD_TIME.sub('', row).strip()[:500]
        for timestamp in times:
            lines = events.setdefault(timestamp, [])
            if line and line not in lines:
                lines.append(line)
    return [(timestamp, '\n'.join(lines)[:500]) for timestamp, lines in sorted(events.items())]


def _entry(audio: Path) -> dict:
    lyrics = read_lrc(audio.with_suffix('.lrc'))
    return {
        'filename': audio.name,
        'title': re.sub(r' \[[a-zA-Z0-9]{22}\]$', '', audio.stem),
        'has_lyrics': any(line for _, line in lyrics),
    }


def list_tracks() -> dict:
    folder = library_path()
    return {
        'tracks': [_entry(path) for path in _files(folder)],
        'can_download': spotdl_executable() is not None,
    }


def track_path(filename: str) -> Path:
    if not isinstance(filename, str) or not filename or Path(filename).name != filename:
        raise ValueError('請從本機音樂清單選擇歌曲')
    for file in _files(library_path()):
        if file.name == filename:
            return file
    raise ValueError('找不到歌曲，請重新讀取本機音樂清單')


def _existing_track(files: list[Path], track_id: str, url: str, exe: Path) -> Path | None:
    for file in files:
        if file.stem.endswith(f' [{track_id}]'):
            return file
    # The Windows launcher uses the human-readable filename and keeps the
    # Spotify link in ID3 WOAS. Read it using spotDL's own Mutagen install.
    python = exe.with_name('python.exe')
    if not files or not python.is_file():
        return None
    try:
        result = subprocess.run(
            [str(python), '-X', 'utf8', '-c', _TAG_LOOKUP],
            input=json.dumps([url, str(files[0].parent), [file.name for file in files]]),
            capture_output=True, text=True, encoding='utf-8', timeout=10, check=False,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        name = json.loads(result.stdout) if result.returncode == 0 and result.stdout.strip() else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return next((file for file in files if file.name == name), None)


def download_track(url: str) -> dict:
    match = _TRACK.fullmatch(url.strip()) if isinstance(url, str) else None
    if not match:
        raise ValueError('請貼上 Spotify 單曲連結（open.spotify.com/track/…）')
    track_id = match[1]
    canonical = f'https://open.spotify.com/track/{track_id}'
    exe = spotdl_executable()
    if exe is None:
        raise ValueError('找不到 spotDL，請在這台電腦安裝 spotDL，或從下方選擇已下載的音樂')
    if not _DOWNLOAD.acquire(blocking=False):
        raise ValueError('已有一首歌曲正在下載，請等它完成')
    try:
        folder = library_path()
        existing = _existing_track(_files(folder), track_id, canonical, exe)
        if existing:
            return {'track': _entry(existing), 'reused': True}
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.spotdl-', dir=folder) as working:
            staging = Path(working)
            # spotDL sanitizes every component of an output template. Keep
            # the staging directory out of that template by setting cwd.
            template = '{artists} - {title} [{track-id}].{output-ext}'
            command = [
                str(exe), 'download', canonical, '--format', 'mp3', '--lyrics', 'synced',
                '--generate-lrc', '--output', template, '--overwrite', 'skip', '--simple-tui',
            ]
            for attempt in range(2):
                subprocess.run(
                    command, cwd=staging, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=80, check=False,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
                matches = [file for file in _files(staging) if file.stem.endswith(f' [{track_id}]')]
                if len(matches) == 1:
                    break
                if attempt == 0:
                    time.sleep(3)
            else:
                raise ValueError('spotDL 未取得音檔。請確認曲目和網路可用後重試')
            audio = matches[0]
            lyrics = audio.with_suffix('.lrc')
            destination = folder / audio.name
            if lyrics.is_file() and not destination.with_suffix('.lrc').exists():
                lyrics.rename(destination.with_suffix('.lrc'))
            audio.rename(destination)
            return {'track': _entry(destination), 'reused': False}
    except subprocess.TimeoutExpired as exc:
        raise ValueError('spotDL 下載逾時，請稍後重試') from exc
    finally:
        _DOWNLOAD.release()
