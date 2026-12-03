"""Shared local control settings for the updated workspace."""
import importlib.util
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parent
PREFERENCE = ROOT / 'data' / 'control-mode.json'
PORT = 17866
BASE_URL = f'http://127.0.0.1:{PORT}'


def mcp_python():
    if importlib.util.find_spec('mcp.server.mcpserver'):
        return sys.executable
    return None


def find_mcp_python():
    try:
        current = mcp_python()
    except ModuleNotFoundError:
        current = None
    if current:
        return current
    env = ROOT / '.venv'
    python = env / 'Scripts/python.exe'
    if python.is_file() and (env / 'Lib/site-packages/mcp/server/mcpserver').is_dir():
        return str(python)
    return None


def selected_mode():
    try:
        mode = json.loads(PREFERENCE.read_text('utf-8'))['mode']
    except FileNotFoundError:
        return 'cli'
    if mode not in ('cli', 'mcp'):
        raise ValueError('連線模式設定無效')
    return mode


def status():
    return {'mode': selected_mode(), 'mcp_available': bool(find_mcp_python())}


def save_mode(mode):
    if mode not in ('cli', 'mcp'):
        raise ValueError('請選擇 CLI 或 MCP')
    if mode == 'mcp' and not find_mcp_python():
        raise ValueError('找不到 MCP 執行環境，請安裝 mcp-requirements.txt')
    with NamedTemporaryFile('w', dir=PREFERENCE.parent, encoding='utf-8', delete=False) as f:
        temp = Path(f.name)
        json.dump({'mode': mode}, f)
    try:
        os.replace(temp, PREFERENCE)
    finally:
        temp.unlink(missing_ok=True)
    return status()
