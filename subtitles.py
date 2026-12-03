"""Local SRT import/export with bounded parsing and no destructive writes."""
from __future__ import annotations

import heapq
import math
import re
from pathlib import Path

from export_options import assert_local_path

MAX_BYTES = 5 * 1024 * 1024
MAX_CUES = 10000
MAX_OVERLAPS = 10000
_TIME = r'(\d{1,3}):(\d{2}):(\d{2})[,.](\d{1,3})'
_TIMING = re.compile(r'^\s*' + _TIME + r'\s*-->\s*' + _TIME + r'\s*$')


def _seconds(parts):
    hours, minutes, seconds = (int(x) for x in parts[:3])
    if minutes > 59 or seconds > 59:
        raise ValueError('字幕時間格式無效：分鐘與秒數必須小於 60')
    return hours * 3600 + minutes * 60 + seconds + int(parts[3].ljust(3, '0')) / 1000


def _text(value):
    if not isinstance(value, str):
        raise ValueError('字幕文字格式無效')
    text = value.replace('\r\n', '\n').replace('\r', '\n').strip()
    if not text or len(text) > 500 or '\x00' in text:
        raise ValueError('每段字幕須有 1 至 500 個字，且不得包含 NUL')
    if re.search(r'\n[\t ]*\n', text):
        raise ValueError('單段字幕不可包含空白行，請拆成多段')
    return text


def _cue(text, start, duration):
    try:
        start, duration = float(start), float(duration)
    except (TypeError, ValueError):
        raise ValueError('字幕時間須為數字') from None
    if not math.isfinite(start) or not math.isfinite(duration):
        raise ValueError('字幕時間須為有限數字')
    if start < 0 or start > 86400 or duration < .05 - 1e-9 or duration > 3600 + 1e-9:
        raise ValueError('字幕開始時間須為 0–86400 秒，單段長度須為 0.05–3600 秒')
    # Match the millisecond precision used by SRT and prevent collapse on export.
    start_ms = round(start * 1000)
    end_ms = round((start + duration) * 1000)
    if end_ms - start_ms < 50:
        raise ValueError('字幕最短長度為 0.05 秒')
    return {'text': _text(text), 'start': start_ms / 1000, 'duration': (end_ms - start_ms) / 1000}


def _prepare(cues):
    if not isinstance(cues, (list, tuple)) or len(cues) > MAX_CUES:
        raise ValueError(f'字幕數量不可超過 {MAX_CUES} 段')
    result = []
    for cue in cues:
        if not isinstance(cue, dict):
            raise ValueError('字幕資料格式無效')
        result.append(_cue(cue.get('text'), cue.get('start'), cue.get('duration')))
    result.sort(key=lambda cue: cue['start'])  # stable for identical starts
    overlaps = []
    active = []
    for i, cue in enumerate(result, start=1):
        while active and active[0][0] <= cue['start'] + 1e-9:
            heapq.heappop(active)
        for _, j in active:
            overlaps.append({'first': j, 'second': i})
            if len(overlaps) > MAX_OVERLAPS:
                raise ValueError(f'重疊字幕組數超過 {MAX_OVERLAPS}，請先調整字幕')
        heapq.heappush(active, (cue['start'] + cue['duration'], i))
    overlaps.sort(key=lambda pair: (pair['first'], pair['second']))
    return result, overlaps


def _subtitle_path(value, *, output=False):
    label = '輸出路徑' if output else '路徑'
    if not isinstance(value, str) or not Path(value).is_absolute() or Path(value).suffix.lower() != '.srt':
        raise ValueError(f'請提供完整的本機 .srt {label}')
    path = Path(value)
    # Check both before and after resolution, matching project-file validation.
    assert_local_path(path)
    resolved = path.resolve()
    assert_local_path(resolved)
    return resolved


def read_srt(path):
    """Read an absolute local .srt file; return time-sorted cues and overlap pairs."""
    file = _subtitle_path(path)
    with file.open('rb') as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('SRT 檔案不可超過 5 MB')
    try:
        text = raw.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
    except UnicodeDecodeError:
        raise ValueError('SRT 檔案必須使用 UTF-8 編碼') from None
    if not text.strip():
        raise ValueError('字幕檔案沒有內容')
    blocks = re.split(r'\n[\t ]*\n+', text.strip())
    if len(blocks) > MAX_CUES:
        raise ValueError(f'字幕數量不可超過 {MAX_CUES} 段')
    cues = []
    for i, block in enumerate(blocks, start=1):
        lines = block.split('\n')
        if lines and re.fullmatch(r'\s*\d+\s*', lines[0]):
            lines = lines[1:]
        match = _TIMING.fullmatch(lines[0]) if lines else None
        if not match or len(lines) < 2:
            raise ValueError(f'第 {i} 段字幕的時間或文字格式無效')
        start = _seconds(match.groups()[:4])
        end = _seconds(match.groups()[4:])
        try:
            cues.append(_cue('\n'.join(lines[1:]), start, end - start))
        except ValueError as e:
            raise ValueError(f'第 {i} 段：{e}') from e
    cues, overlaps = _prepare(cues)
    return {'cues': cues, 'overlaps': overlaps}


def _timestamp(seconds):
    millis = round(seconds * 1000)
    hours, millis = divmod(millis, 3600000)
    minutes, millis = divmod(millis, 60000)
    seconds, millis = divmod(millis, 1000)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}'


def write_srt(path, texts):
    """Write time-sorted text overlays to a new local .srt without overwriting."""
    file = _subtitle_path(path, output=True)
    cues, overlaps = _prepare(texts)
    if not cues:
        raise ValueError('時間軸沒有可匯出的文字')
    data = '\n\n'.join(f'{i}\n{_timestamp(c["start"])} --> {_timestamp(c["start"] + c["duration"])}\n{c["text"]}'
                       for i, c in enumerate(cues, start=1)) + '\n'
    if len(data.encode('utf-8')) > MAX_BYTES:
        raise ValueError('SRT 輸出不可超過 5 MB')
    # Exclusive creation is the correctness boundary; never open an existing file.
    with file.open('x', encoding='utf-8', newline='\n') as f:
        f.write(data)
    return {'path': str(file.resolve()), 'count': len(cues), 'overlaps': overlaps}
