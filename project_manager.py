"""Local project catalog and bounded in-memory undo/redo history.

All calls are serialized by the editor's project lock. Project IDs are generated
internally and never treated as arbitrary paths; legacy project.json remains a
first-class project so upgrading does not move or overwrite it.
"""
from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import time
import uuid
from pathlib import Path


class ProjectConflict(ValueError):
    """A caller attempted to edit an out-of-date project state."""


class ProjectManager:
    HISTORY_LIMIT = 80

    def __init__(self, data: Path):
        self.data = Path(data)
        self.directory = self.data / 'projects'
        self.pointer = self.data / 'current-project.json'
        self.current_id = 'legacy'
        self.revision = int(time.time() * 1000)
        self.undo_stack = []
        self.redo_stack = []
        if self.pointer.exists():
            try:
                record = json.loads(self.pointer.read_text(encoding='utf-8'))
                ident = record['id']
                if not self.path_for(ident).is_file():
                    raise ValueError('目前專案檔不存在')
                self.current_id = ident
            except (OSError, ValueError, TypeError, KeyError) as exc:
                raise RuntimeError('目前專案資訊無法讀取，為保護資料已停止啟動') from exc

    def path_for(self, ident: str) -> Path:
        if ident == 'legacy':
            return self.data / 'project.json'
        if not isinstance(ident, str) or not re.fullmatch(r'[0-9a-f]{32}', ident):
            raise ValueError('專案識別碼無效')
        return self.directory / f'{ident}.json'

    @staticmethod
    def _write_atomic(path: Path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix='.project-', suffix='.tmp', dir=path.parent)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump(value, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def load(self, ident: str):
        path = self.path_for(ident)
        if not path.is_file():
            raise ValueError('找不到指定專案')
        try:
            project = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, UnicodeError, ValueError) as exc:
            raise ValueError('專案檔案無法讀取') from exc
        if (not isinstance(project, dict) or not isinstance(project.get('name'), str)
                or not all(isinstance(project.get(k), list) for k in ('media', 'clips', 'texts'))
                or not all(isinstance(project.get(k), (int, float)) for k in ('width','height','fps'))):
            raise ValueError('專案檔案格式無效')
        return project

    def save(self, project):
        self._write_atomic(self.path_for(self.current_id), project)

    def view_meta(self):
        return {'_project_id': self.current_id, '_revision': self.revision,
                '_can_undo': bool(self.undo_stack), '_can_redo': bool(self.redo_stack)}

    def check(self, request):
        ident = request.get('project_id')
        revision = request.get('revision')
        if ident is not None and ident != self.current_id:
            raise ProjectConflict('專案已切換，請重新整理後再操作')
        if revision is not None and revision != self.revision:
            raise ProjectConflict('專案已更新，請重新整理後再操作')

    def record(self, previous, current):
        if previous != current:
            self.undo_stack.append(copy.deepcopy(previous))
            del self.undo_stack[:-self.HISTORY_LIMIT]
            self.redo_stack.clear()
            self.revision += 1

    def capture(self):
        return (copy.deepcopy(self.undo_stack), copy.deepcopy(self.redo_stack), self.revision)

    def restore(self, snapshot):
        self.undo_stack, self.redo_stack, self.revision = snapshot

    def undo(self, project):
        if not self.undo_stack:
            raise ValueError('沒有可復原的操作')
        result = self.undo_stack.pop()
        self.redo_stack.append(copy.deepcopy(project))
        del self.redo_stack[:-self.HISTORY_LIMIT]
        self.revision += 1
        return result

    def redo(self, project):
        if not self.redo_stack:
            raise ValueError('沒有可重做的操作')
        result = self.redo_stack.pop()
        self.undo_stack.append(copy.deepcopy(project))
        del self.undo_stack[:-self.HISTORY_LIMIT]
        self.revision += 1
        return result

    def list(self, active):
        candidates = ['legacy'] if self.path_for('legacy').is_file() else []
        if self.directory.is_dir():
            candidates.extend(p.stem for p in self.directory.glob('*.json')
                              if re.fullmatch(r'[0-9a-f]{32}', p.stem))
        if self.current_id not in candidates:
            candidates.append(self.current_id)
        records = []
        for ident in candidates:
            try:
                project = active if ident == self.current_id else self.load(ident)
                records.append({'id': ident, 'name': project['name'], 'current': ident == self.current_id})
            except ValueError:
                records.append({'id': ident, 'name': '無法讀取的專案', 'current': False, 'error': True})
        return {'projects': records, 'current_id': self.current_id}

    def switch(self, request, active, fresh):
        self.check(request)
        action = request.get('action')
        if action == 'open':
            ident = request.get('id')
            if ident == self.current_id:
                return active
            next_project = self.load(ident)
        elif action in ('new', 'save_as'):
            name = request.get('name', '未命名專案' if action == 'new' else active['name'])
            if not isinstance(name, str) or not name.strip() or len(name) > 100:
                raise ValueError('專案名稱需介於 1 到 100 字')
            next_project = fresh() if action == 'new' else copy.deepcopy(active)
            next_project['name'] = name.strip()
            ident = uuid.uuid4().hex
            path = self.path_for(ident)
            self.directory.mkdir(parents=True, exist_ok=True)
            # Exclusive creation guarantees that no existing project is overwritten.
            try:
                with path.open('x', encoding='utf-8') as handle:
                    json.dump(next_project, handle, ensure_ascii=False, indent=2)
                    handle.flush()
                    os.fsync(handle.fileno())
            except FileExistsError as exc:
                raise ValueError('無法建立專案，請再試一次') from exc
        else:
            raise ValueError('不支援的專案操作')
        self._write_atomic(self.pointer, {'id': ident})
        self.current_id = ident
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.revision += 1
        return next_project

    def import_copy(self, request, project):
        """Create a validated imported copy without replacing any existing project."""
        self.check(request)
        ident = uuid.uuid4().hex
        path = self.path_for(ident)
        path.parent.mkdir(parents=True, exist_ok=True)
        created = False
        try:
            with path.open('x', encoding='utf-8') as handle:
                created = True
                json.dump(project, handle, ensure_ascii=False, indent=2, allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
            self._write_atomic(self.pointer, {'id': ident})
        except BaseException:
            try:
                if created: path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        self.current_id = ident
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.revision += 1
        return project
