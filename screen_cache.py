"""Persistent cache for local technical measurements across Ride Editor projects."""
import json
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import time

from media_library import _preview_source


def file_identity(path):
    path = Path(path).resolve(strict=True)
    stat = path.stat()
    return [os.path.normcase(str(path)), stat.st_size, stat.st_mtime_ns, stat.st_ino]


def analysis_key(media, ffmpeg, variant):
    source = Path(media['path'])
    preview = _preview_source(source, media) if variant == ('candidates',) else source
    return json.dumps([1, variant, file_identity(source), file_identity(preview),
                       file_identity(ffmpeg), media['duration']], separators=(',', ':'))


def database(data):
    return sqlite3.connect(Path(data) / 'technical-analysis-v1.sqlite3', timeout=1)


def measure(data, media, ffmpeg, variant, compute):
    """Only cache complete technical results. Vision runs separately."""
    start = time.perf_counter()
    key = analysis_key(media, ffmpeg, variant)
    try:
        with closing(database(data)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS measurements (key TEXT PRIMARY KEY, result TEXT NOT NULL)')
            row = db.execute('SELECT result FROM measurements WHERE key=?', (key,)).fetchone()
            if row:
                result = json.loads(row[0])
                if isinstance(result, dict) and isinstance(result.get('candidates' if variant == ('candidates',) else 'windows'), list):
                    result['media_id'] = media['id']
                    return result, True, round((time.perf_counter() - start) * 1000, 2)
    except (sqlite3.Error, ValueError):
        pass
    result = compute()
    if analysis_key(media, ffmpeg, variant) != key:
        raise ValueError('分析期間來源或代理檔已變更，請重新分析')
    if not result.get('errors'):
        try:
            stored = {k: v for k, v in result.items() if k != 'media_id'}
            with closing(database(data)) as db, db:
                db.execute('INSERT OR REPLACE INTO measurements VALUES (?,?)', (key, json.dumps(stored)))
        except sqlite3.Error:
            pass
    return result, False, round((time.perf_counter() - start) * 1000, 2)
