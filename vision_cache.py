"""Local, cross-project cache of completed visual descriptions. No images are stored."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3


def _identity(file):
    path = Path(file).resolve(strict=True)
    info = path.stat()
    return (os.path.normcase(str(path)), info.st_ino, info.st_size, info.st_mtime_ns)


def cache_key(source, preview, decoder, model_files, prompt, stamps):
    # Bump this version when resize, decoder or inference settings change.
    try:
        inputs = [source, preview, *model_files]
        if decoder is not None:
            inputs.append(decoder)
        payload = [1, [_identity(p) for p in inputs], prompt, stamps]
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode('utf8')).hexdigest()
    except OSError:
        # The normal decoder/model call reports source failures to its caller.
        return None


def _database(data_dir):
    return sqlite3.connect(data_dir / 'vision-descriptions.sqlite3', timeout=.2)


def lookup(data_dir, key, stamps):
    if key is None or not (data_dir / 'vision-descriptions.sqlite3').is_file():
        return None
    try:
        with closing(_database(data_dir)) as db:
            row = db.execute('SELECT result FROM descriptions WHERE key=?', (key,)).fetchone()
        if row is None:
            return None
        result = json.loads(row[0])
        samples = result['samples']
        if (result['backend'] != 'qwen3_vl_local' or not isinstance(result['model'], str)
                or result['device'] not in ('gpu_preferred', 'cpu_fallback')
                or not isinstance(samples, list) or len(samples) != len(stamps)):
            return None
        if any(sample['time'] != stamp or not isinstance(sample['description'], str)
               or not sample['description'].strip() for sample, stamp in zip(samples, stamps)):
            return None
        return result
    except (sqlite3.Error, KeyError, ValueError, TypeError):
        return None


def store(data_dir, key, result):
    if key is None:
        return
    try:
        with closing(_database(data_dir)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS descriptions (key TEXT PRIMARY KEY, result TEXT NOT NULL)')
            db.execute('INSERT OR REPLACE INTO descriptions VALUES (?,?)', (key, json.dumps(result)))
    except sqlite3.Error:
        pass
