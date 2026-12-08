"""Local project documents and native selection. Media stays at its source path."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from export_options import _DIALOG_LOCK, assert_local_path
from project_workspace import unpack_document

MAX_SIZE = 16 * 1024 * 1024


def _project_path(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('請選擇專案檔案')
    path = Path(value).expanduser()
    if not path.is_absolute() or path.suffix.lower() != '.json':
        raise ValueError('請選擇完整的 .json 專案檔案路徑')
    assert_local_path(path)
    resolved = path.resolve()
    assert_local_path(resolved)
    return resolved


def read_document(value):
    path = _project_path(value)
    if not path.is_file():
        raise ValueError('找不到專案檔案')
    if path.stat().st_size > MAX_SIZE:
        raise ValueError('專案檔案超過大小限制')
    try:
        with path.open('r', encoding='utf-8-sig') as handle:
            document = json.load(handle, parse_constant=lambda _value: (_ for _ in ()).throw(ValueError('數值無效')))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError('專案檔案無法讀取或格式錯誤') from exc
    if not isinstance(document, dict) or document.get('format') != 'local-ride-editor-project' or document.get('version') not in (1, 2):
        raise ValueError('這不是支援的剪輯室專案檔')
    if not isinstance(document.get('project'), dict):
        raise ValueError('專案內容格式錯誤')
    return unpack_document(document['project'],path.parent) if document['version'] == 2 else document['project']


def write_document(value, project):
    path = _project_path(value)
    if not path.parent.is_dir():
        raise ValueError('儲存資料夾不存在')
    encoded = json.dumps({'format':'local-ride-editor-project','version':1,'project':project},
                         ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8')
    if len(encoded) > MAX_SIZE:
        raise ValueError('專案內容超過大小限制')
    created = False
    try:
        with path.open('xb') as handle:
            created = True
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError as exc:
        raise ValueError('檔案已存在，請選擇其他名稱') from exc
    except OSError:
        if created:
            try: path.unlink(missing_ok=True)
            except OSError: pass
        raise
    return {'path':str(path)}


def pick_document(action, initial_directory, suggested_name='剪輯室專案'):
    if action not in ('import', 'export'):
        raise ValueError('檔案選擇方式無效')
    base = Path(initial_directory).expanduser()
    assert_local_path(base)
    base = base.resolve()
    assert_local_path(base)
    if not base.is_absolute() or not base.is_dir():
        raise ValueError('預設資料夾不存在')
    name = str(suggested_name or '剪輯室專案')[:100]
    if not _DIALOG_LOCK.acquire(blocking=False):
        raise ValueError('檔案選擇視窗已開啟')
    code = ('import json,sys,tkinter as tk\n'
            'from tkinter import filedialog\n'
            'root=tk.Tk();root.title("剪輯室檔案選擇");root.geometry("1x1+0+0");root.attributes("-topmost",True);root.update()\n'
            'try:\n'
            ' kw=dict(parent=root,initialdir=sys.argv[2],filetypes=[("剪輯室專案", "*.json")])\n'
            ' p=filedialog.askopenfilename(title="開啟專案檔",**kw) if sys.argv[1]=="import" else filedialog.asksaveasfilename(title="儲存專案檔",initialfile=sys.argv[3],defaultextension=".json",confirmoverwrite=False,**kw)\n'
            ' print(json.dumps({"path":p,"cancelled":not bool(p)},ensure_ascii=True))\n'
            'finally: root.destroy()\n')
    try:
        result = subprocess.run([sys.executable,'-c',code,action,str(base),name], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8',errors='replace',
                                timeout=300,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:
            raise ValueError('無法開啟系統檔案選擇器')
        selected=json.loads(result.stdout)
        if not isinstance(selected,dict) or not isinstance(selected.get('path'),str):
            raise ValueError('無法讀取檔案選擇結果')
        if selected['path']:
            _project_path(selected['path'])
        return {'path':selected['path'],'cancelled':not bool(selected['path'])}
    except subprocess.TimeoutExpired as exc:
        raise ValueError('檔案選擇已逾時，請再試一次') from exc
    except (OSError, ValueError) as exc:
        raise ValueError(str(exc) or '無法開啟系統檔案選擇器') from exc
    finally:
        _DIALOG_LOCK.release()
