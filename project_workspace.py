"""Save a self-contained copy of the project's timeline and source files."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import threading
import uuid
from pathlib import Path, PurePosixPath

from export_options import assert_local_path, default_export_filename, default_project_directory
from project_manager import ProjectManager


FORMAT = 'local-ride-editor-project'
DOCUMENT = '專案.json'
LOCK = threading.Lock()
MAX_DOCUMENT = 16 * 1024 * 1024


def local_path(value, *, directory=False):
    if not isinstance(value, (str, Path)) or not value:
        raise ValueError('請輸入完整的本機資料夾路徑')
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError('請輸入完整的本機路徑')
    assert_local_path(path)
    result = path.resolve()
    assert_local_path(result)
    if directory and not result.is_dir():
        raise ValueError('專案的上層資料夾不存在，請先選擇現有的本機資料夾')
    return result


def _settings_path(data, ident):
    if not isinstance(ident,str) or not re.fullmatch(r'(?:legacy|[0-9a-f]{32})',ident):
        raise ValueError('專案識別碼無效')
    return Path(data) / 'project-folders' / f'{ident}.json'


def _read_settings(data, ident):
    path = _settings_path(data, ident)
    try:
        state = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError('讀不到專案儲存位置設定') from exc
    if not isinstance(state, dict):
        raise ValueError('專案儲存位置設定無效')
    return state


def location(data, ident, name):
    state = _read_settings(data, ident)
    default = default_project_directory()
    base = state.get('base') or default
    folder = state.get('folder') or str(Path(base)/default_export_filename(name))
    return {'default_base':default,'base':base,'folder':folder,
            'document':str(Path(folder)/DOCUMENT),'saved':bool(state.get('folder'))}


def configure(data, ident, name, base):
    with LOCK:
        default = local_path(default_project_directory())
        selected = str(default if base is None or local_path(base) == default else local_path(base,directory=True))
        state = _read_settings(data, ident)
        if state.get('base') != selected:
            ProjectManager._write_atomic(_settings_path(data, ident), {'base':selected})
        return location(data, ident, name)


def _references(project):
    for media in project['media']:
        yield media, 'path', '素材'
    for item in [*project['clips'], project.get('global_grade', {})]:
        if item.get('lut_path'):
            yield item, 'lut_path', 'LUT'


def unpack_document(project, parent):
    """Resolve bundle-relative assets, confining them to the bundle directory."""
    if (not all(isinstance(project.get(k),list) and all(isinstance(item,dict) for item in project[k])
                for k in ('media','clips')) or not isinstance(project.get('global_grade',{}),dict)):
        raise ValueError('專案素材或時間軸格式無效')
    parent = local_path(parent, directory=True)
    for item, key, directory in _references(project):
        raw = item.get(key)
        if not isinstance(raw, str) or not raw or '\\' in raw or ':' in raw:
            raise ValueError('專案資料夾內的素材路徑不合法')
        rel = PurePosixPath(raw)
        if len(rel.parts) != 2 or rel.parts[0] != directory or '..' in rel.parts:
            raise ValueError('專案資料夾內的素材路徑不合法')
        file = local_path(parent.joinpath(*rel.parts))
        if not file.is_relative_to(parent / directory):
            raise ValueError('專案素材不能連結到資料夾外')
        item[key] = str(file)
    return project


def _reserve_folder(base, title):
    for number in range(1, 1000):
        folder = base / (title if number == 1 else f'{title} ({number})')
        try:
            folder.mkdir()
            return folder
        except FileExistsError:
            continue
    raise ValueError('同名資料夾太多，請更改專案名稱或儲存位置')


def _save_root(state):
    default = local_path(default_project_directory())
    base = local_path(state.get('base') or default)
    if base == default and not base.exists():
        # Only create the application folder below the known Desktop (or the
        # existing local fallback selected by default_project_directory).
        local_path(base.parent,directory=True)
        base.mkdir(exist_ok=True)
    return local_path(base,directory=True)


def _owns(folder, token):
    path = folder / DOCUMENT
    try:
        if path.is_symlink() or path.resolve().parent != folder or path.stat().st_size > MAX_DOCUMENT:
            return False
        doc = json.loads(path.read_text(encoding='utf-8'))
        return isinstance(doc, dict) and doc.get('workspace') == token and doc.get('format') == FORMAT
    except (OSError, UnicodeError, ValueError):
        return False


def _copy_if_needed(source, stat, target):
    if source == target:
        return False
    if target.is_file():
        old = target.stat()
        if old.st_size == stat.st_size and old.st_mtime_ns == stat.st_mtime_ns:
            return False
        raise ValueError(f'專案素材名稱已被其他檔案使用：{target.name}')
    created = False
    try:
        with source.open('rb') as input_file, target.open('xb') as output:
            created = True
            shutil.copyfileobj(input_file, output, length=4 * 1024 * 1024)
        current = source.stat()
        if (current.st_size, current.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
            raise ValueError(f'素材已變更，請重新儲存：{source.name}')
        shutil.copystat(source, target)
        return True
    except BaseException:
        if created:
            target.unlink(missing_ok=True)
        raise


def save_bundle(data, ident, snapshot):
    project = copy.deepcopy(snapshot)
    ids = {clip['media_id'] for clip in project['clips']}
    project['media'] = [media for media in project['media'] if media['id'] in ids]
    sources = []
    for owner, key, kind in _references(project):
        source = local_path(owner[key])
        if not source.is_file():
            raise ValueError(f'找不到時間軸用到的素材：{source.name}')
        sources.append((owner, key, kind, source, source.stat()))

    with LOCK:
        state = _read_settings(data, ident)
        base = _save_root(state)
        token = state.get('token')
        folder = local_path(state['folder']) if state.get('folder') else None
        created_files = []
        created_dirs = []
        if not folder or folder.parent != base or not token or not _owns(folder, token):
            folder = _reserve_folder(base, default_export_filename(project['name']))
            created_dirs.append(folder)
            token = uuid.uuid4().hex
        try:
            entries = {}
            for kind in dict.fromkeys(['素材', *(kind for _,_,kind,_,_ in sources)]):
                target_dir = folder/kind
                if target_dir.resolve() != target_dir:
                    raise ValueError(f'專案資料夾的 {kind} 不能是連結')
                if not target_dir.exists():
                    target_dir.mkdir()
                    created_dirs.append(target_dir)
                if not target_dir.is_dir():
                    raise ValueError(f'找不到專案的 {kind} 資料夾')
            for owner, key, kind, source, stat in sources:
                parent = folder/kind
                if source.parent == parent:
                    target = source
                else:
                    signature = f'{os.path.normcase(str(source))}|{stat.st_size}|{stat.st_mtime_ns}'
                    suffix = hashlib.sha256(signature.encode('utf-8')).hexdigest()[:16]
                    stem = default_export_filename(source.stem)[:60].rstrip(' .') or '素材'
                    target = parent / f'{stem}-{suffix}{source.suffix}'
                if target.resolve() != target:
                    raise ValueError('專案素材位置不能是連結')
                entries[target] = (source, stat)
                owner[key] = f'{kind}/{target.name}'
            required = sum(stat.st_size for target, (_,stat) in entries.items() if not target.exists())
            if shutil.disk_usage(folder).free < required:
                raise ValueError(f'專案素材約需 {required/1024**3:.2f} GiB，儲存磁碟空間不足')
            doc = dict(format=FORMAT, version=2, workspace=token, project=project)
            if len(json.dumps(doc,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')) > MAX_DOCUMENT:
                raise ValueError('專案內容超過大小限制')
            for target, (source,stat) in entries.items():
                if _copy_if_needed(source,stat,target):
                    created_files.append(target)
            ProjectManager._write_atomic(folder/DOCUMENT,doc)
        except BaseException:
            for target in reversed(created_files):
                target.unlink(missing_ok=True)
            for directory in reversed(created_dirs):
                try:
                    directory.rmdir()
                except OSError:
                    pass
            raise
        ProjectManager._write_atomic(_settings_path(data, ident),
                                     {'base':str(base), 'folder':str(folder), 'token':token})
        return {'folder':str(folder),'document':str(folder/DOCUMENT),
                'media_count':len(project['media']), 'copied_count':len(created_files)}
