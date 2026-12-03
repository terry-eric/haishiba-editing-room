"""Per-project checkpoints for reviewing all changes, including user edits.

Checkpoint files contain only editor project data and local media paths; the
source media themselves are never copied, modified, or transmitted.  Callers
must serialize these functions with the editor's project lock, perform a fresh
project-id/revision guard, and validate a loaded snapshot with the editor's
normal project validator before applying it to a live project.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
import re
import tempfile
import uuid
from pathlib import Path

from project_files import MAX_SIZE

MAX_CHECKPOINTS = 20
MAX_DIFF_ITEMS = 200
_ID = re.compile(r'[0-9a-f]{32}\Z')


def _project_id(value):
    if value != 'legacy' and (not isinstance(value, str) or not _ID.fullmatch(value)):
        raise ValueError('專案識別碼無效')
    return value


def _checkpoint_id(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError('檢查點識別碼無效')
    return value


def _folder(data_dir, project_id):
    ident = _project_id(project_id)
    root = Path(data_dir).resolve()
    container = root/'checkpoints'
    candidate = container/ident
    if container.is_symlink() or candidate.is_symlink():
        raise ValueError('檢查點目錄不能是連結')
    folder = candidate.resolve()
    if not folder.is_relative_to(root):
        raise ValueError('檢查點位置無效')
    return folder


def _canonical(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                          allow_nan=False).encode('utf-8')
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError('專案資料無法儲存為檢查點') from exc


def _validate_project(project):
    """Validate minimum record structure; caller performs full project validation."""
    if not isinstance(project, dict) or not isinstance(project.get('name'), str):
        raise ValueError('檢查點專案資料無效')
    if any(k in project for k in ('duration', '_project_id', '_revision', '_can_undo', '_can_redo')):
        raise ValueError('檢查點包含暫時性的專案狀態')
    for kind in ('media', 'clips', 'texts'):
        rows = project.get(kind)
        if not isinstance(rows, list):
            raise ValueError('檢查點專案資料無效')
        identifiers = set()
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id']:
                raise ValueError('檢查點項目識別碼無效')
            if row['id'] in identifiers:
                raise ValueError('檢查點項目識別碼重複')
            identifiers.add(row['id'])
    if any(isinstance(project.get(k), bool) or not isinstance(project.get(k), (int, float))
           for k in ('width', 'height', 'fps')):
        raise ValueError('檢查點專案設定無效')
    return project


def _metadata(document):
    return {k: document[k] for k in ('id', 'project_id', 'label', 'created_at')}


def create_checkpoint(data_dir, project_id, project, label='檢查點'):
    """Create an exclusive, verified snapshot belonging to one project."""
    ident = _project_id(project_id)
    if not isinstance(label, str) or not label.strip() or len(label.strip()) > 100:
        raise ValueError('檢查點名稱需介於 1 到 100 字')
    snapshot = copy.deepcopy(_validate_project(project))
    payload = _canonical(snapshot)
    folder = _folder(data_dir, ident)
    folder.mkdir(parents=True, exist_ok=True)
    existing = [p for p in folder.glob('*.json') if _ID.fullmatch(p.stem)]
    if len(existing) >= MAX_CHECKPOINTS:
        raise ValueError(f'此專案的檢查點已達 {MAX_CHECKPOINTS} 個上限')
    for _ in range(4):
        checkpoint_id = uuid.uuid4().hex
        document = {'version': 1, 'id': checkpoint_id, 'project_id': ident,
                    'label': label.strip(), 'created_at': dt.datetime.now(dt.timezone.utc).isoformat(),
                    'sha256': hashlib.sha256(payload).hexdigest(), 'project': snapshot}
        encoded = _canonical(document)
        if len(encoded) > MAX_SIZE:
            raise ValueError('專案太大，無法建立檢查點')
        path = folder/(checkpoint_id+'.json')
        temporary = None
        try:
            fd, temporary_name = tempfile.mkstemp(prefix='.checkpoint-', suffix='.tmp', dir=folder)
            temporary = Path(temporary_name)
            with os.fdopen(fd, 'wb') as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            # Atomic publish with no overwrite. Windows rename refuses an
            # existing destination and also works on filesystems without links.
            if os.name == 'nt': os.rename(temporary, path)
            else: os.link(temporary, path)
            return _metadata(document)
        except FileExistsError:
            continue
        finally:
            if temporary is not None:
                try: temporary.unlink(missing_ok=True)
                except OSError: pass
    raise ValueError('無法建立檢查點，請再試一次')


def read_checkpoint(data_dir, project_id, checkpoint_id):
    """Return a checked isolated snapshot; caller must fully validate it before restore."""
    ident, cid = _project_id(project_id), _checkpoint_id(checkpoint_id)
    folder = _folder(data_dir, ident)
    path = folder/(cid+'.json')
    if path.is_symlink() or not path.is_file():
        raise ValueError('找不到檢查點')
    if path.stat().st_size > MAX_SIZE:
        raise ValueError('檢查點檔案過大')
    try:
        with path.open('rb') as handle:
            content = handle.read(MAX_SIZE+1)
        if len(content) > MAX_SIZE:
            raise ValueError('檢查點檔案過大')
        value = json.loads(content.decode('utf-8'),
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError('數值無效')))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError('檢查點檔案無法讀取或格式錯誤') from exc
    if (not isinstance(value, dict) or value.get('version') != 1 or value.get('id') != cid
            or value.get('project_id') != ident or not isinstance(value.get('label'), str)
            or not 1 <= len(value['label']) <= 100 or not isinstance(value.get('created_at'), str)):
        raise ValueError('檢查點不屬於目前專案或格式無效')
    snapshot = _validate_project(value.get('project'))
    digest = hashlib.sha256(_canonical(snapshot)).hexdigest()
    if value.get('sha256') != digest:
        raise ValueError('檢查點內容已損壞或遭到變更')
    return {'metadata': _metadata(value), 'project': copy.deepcopy(snapshot)}


def list_checkpoints(data_dir, project_id):
    """List only the current project's checkpoint metadata, including corruption indicators."""
    ident = _project_id(project_id)
    folder = _folder(data_dir, ident)
    if not folder.is_dir():
        return []
    rows = []
    for path in folder.glob('*.json'):
        if not _ID.fullmatch(path.stem): continue
        try:
            rows.append(read_checkpoint(data_dir, ident, path.stem)['metadata'])
        except ValueError:
            rows.append({'id': path.stem, 'project_id': ident, 'label': '無法讀取的檢查點',
                         'created_at': '', 'error': True})
    return sorted(rows, key=lambda row: row['created_at'], reverse=True)


def delete_checkpoint(data_dir, project_id, checkpoint_id):
    """Delete one checked checkpoint in this project, never its media or project."""
    ident, cid = _project_id(project_id), _checkpoint_id(checkpoint_id)
    metadata = read_checkpoint(data_dir, ident, cid)['metadata']
    path = _folder(data_dir, ident)/(cid+'.json')
    # Read validation rejects symlink files, different project IDs and damaged
    # documents. This is called under the same application project lock.
    if path.is_symlink() or not path.is_file():
        raise ValueError('找不到檢查點')
    try:
        path.unlink()
    except OSError as exc:
        raise ValueError('無法刪除檢查點') from exc
    return metadata


def _label(row, kind, media_names):
    value = (row.get('name') if kind == 'media' else row.get('text') if kind == 'texts'
             else media_names.get(row.get('media_id')))
    return str(value or row.get('id', ''))[:40]


def _position(row):
    return {k: copy.deepcopy(row[k]) for k in ('start', 'in', 'out', 'duration', 'track') if k in row}


def _value(value):
    """Keep scalar changes useful while bounding nested and long values."""
    if isinstance(value, str):
        return value if len(value) <= 200 else value[:200] + '…'
    if isinstance(value, (list, dict)):
        return {'items': len(value), 'summary': '內容已變更'}
    return copy.deepcopy(value)


def _section(before, after, kind, before_media, after_media):
    old = {row['id']: row for row in before}; new = {row['id']: row for row in after}
    added = [{'id': ident, 'label': _label(row, kind, after_media), 'after': _position(row)}
             for ident, row in new.items() if ident not in old]
    removed = [{'id': ident, 'label': _label(row, kind, before_media), 'before': _position(row)}
               for ident, row in old.items() if ident not in new]
    modified = []
    for ident, row in new.items():
        previous = old.get(ident)
        if previous is None or previous == row: continue
        fields = sorted(key for key in set(previous) | set(row) if previous.get(key) != row.get(key))
        # A missing field and an explicit null are different edits.
        fields = sorted(set(fields) | (set(previous) ^ set(row)))
        modified.append({'id': ident, 'label': _label(row, kind, after_media), 'fields': fields,
                         'before': _position(previous), 'after': _position(row)})
    counts = {'added': len(added), 'removed': len(removed), 'modified': len(modified)}
    return {'added': added[:MAX_DIFF_ITEMS], 'removed': removed[:MAX_DIFF_ITEMS],
            'modified': modified[:MAX_DIFF_ITEMS], 'counts': counts,
            'truncated': any(count > MAX_DIFF_ITEMS for count in counts.values())}


def compare_checkpoint(data_dir, project_id, checkpoint_id, current_project):
    """Compare a saved snapshot with the full current project, without mutating either."""
    current = _validate_project(current_project)
    saved = read_checkpoint(data_dir, project_id, checkpoint_id)
    before = saved['project']
    # Include all root settings, including future keys, without echoing large
    # nested structures into the change list.
    reserved = {'media', 'clips', 'texts'}
    fields = sorted((set(before) | set(current)) - reserved)
    settings = [{'field': key, 'before': _value(before.get(key)),
                 'after': _value(current.get(key))}
                for key in fields if before.get(key) != current.get(key)
                or (key in before) != (key in current)]
    before_media = {row['id']: row.get('name') for row in before['media']}
    after_media = {row['id']: row.get('name') for row in current['media']}
    sections = {kind: _section(before[kind], current[kind], kind, before_media, after_media)
                for kind in ('media', 'clips', 'texts')}
    return {'checkpoint': saved['metadata'],
            'scope': '檢查點後的所有修改，包含使用者與 AI',
            'settings': settings, 'truncated': any(s['truncated'] for s in sections.values()),
            **sections}
