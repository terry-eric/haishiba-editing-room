"""Control the local Ride Editor. The default CLI route uses only Python's standard library."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request

import ride_connection as connection

COMMANDS = {
    'events': ('footage_events', '/api/events'),
    'event-status': ('footage_event_status', '/api/events/job/'),
    'batch': ('apply_edit_plan', '/api/batch'),
    'transition': ('create_transition_asset', '/api/transition-assets'),
    'project': ('get_project', '/api/project'),
    'projects': ('list_projects', '/api/projects'),
    'templates': ('list_ride_templates', '/api/ride-templates'),
    'import-template': ('import_ride_template', '/api/ride-templates/import'),
    'import-media': ('import_media', '/api/import'),
    'add-clip': ('add_clip', '/api/action'),
    'export-status': ('export_status', '/api/export'),
}


def direct(command, args):
    tool, path = COMMANDS[command]
    data = None
    if command == 'events':
        data = json.dumps(args, ensure_ascii=False).encode('utf8')
    elif command == 'event-status':
        from urllib.parse import quote
        path += quote(args['job_id'], safe='')
    if command in ('batch', 'transition', 'import-template', 'import-media', 'add-clip'):
        payload = dict(args)
        if command == 'add-clip':
            payload['action'] = tool
            payload['in'] = payload.pop('source_in', 0)
            if 'source_out' in payload:
                payload['out'] = payload.pop('source_out')
        data = json.dumps(payload).encode()
    req = Request(connection.BASE_URL + path, data=data, headers={'Content-Type': 'application/json'})
    with build_opener(ProxyHandler({})).open(req, timeout=300 if command=='transition' else 60) as response:
        return json.load(response)


def service_health():
    """Probe the same origin used by the MCP adapter, without starting an editor."""
    import time
    from urllib.request import HTTPRedirectHandler
    class LocalProbe(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    started = time.perf_counter()
    url = connection.BASE_URL + '/api/capabilities'
    req = Request(url, headers={'Accept': 'application/json'})
    try:
        with build_opener(ProxyHandler({}), LocalProbe()).open(req, timeout=2) as response:
            payload = response.read(8193)
            if len(payload) > 8192:
                raise ValueError('服務回傳格式無效')
            caps = json.loads(payload)
        if not isinstance(caps, dict) or not any(caps.get(k) is True for k in ('media_tags', 'portrait_reframe', 'public_assets')):
            raise ValueError('服務未回傳剪輯室功能清單')
        return {'available': True, 'url': connection.BASE_URL,
                'elapsed_ms': round((time.perf_counter()-started)*1000, 1)}
    except (OSError, ValueError, HTTPError, URLError) as exc:
        return {'available': False, 'url': connection.BASE_URL, 'reason': str(exc),
                'elapsed_ms': round((time.perf_counter()-started)*1000, 1)}


def main():
    parser = argparse.ArgumentParser(description='本機剪輯室控制台')
    parser.add_argument('--mode', choices=('cli', 'mcp'), help='僅這次使用指定連線')
    subs = parser.add_subparsers(dest='command', required=True)
    for name in COMMANDS:
        sub = subs.add_parser(name)
        if name == 'batch':
            sub.add_argument('plan', help='剪輯計畫 JSON 檔，或 - 從 stdin 讀取')
        if name == 'events':
            sub.add_argument('action', choices=('scan','list','update','delete','add_clip'))
            sub.add_argument('media_id')
            sub.add_argument('--event-id')
            sub.add_argument('--changes',type=json.loads)
            sub.add_argument('--project-id',required=True)
            sub.add_argument('--revision',type=int)
            sub.add_argument('--start',type=float)
            sub.add_argument('--track',type=int)
        if name == 'event-status':
            sub.add_argument('job_id')
        if name == 'transition':
            sub.add_argument('key')
            sub.add_argument('--component', action='store_true')
            sub.add_argument('--place-at',type=float,help='將合成影片新增到指定秒數的上層影像軌')
            sub.add_argument('--source', dest='sources', action='append', type=json.loads,
                             help='JSON object with media id and optional start in seconds')
            sub.add_argument('--project-id',required=True)
            sub.add_argument('--revision',type=int,required=True)
        if name in ('import-template', 'import-media', 'add-clip'):
            sub.add_argument({'import-template':'id', 'import-media':'path', 'add-clip':'media_id'}[name])
            sub.add_argument('--project-id')
            sub.add_argument('--revision', type=int)
        if name == 'add-clip':
            for key in ('start', 'source-in', 'source-out', 'volume'):
                sub.add_argument('--' + key, type=float)
            sub.add_argument('--track', type=int)
    subs.add_parser('doctor', help='檢查目標服務、預設連線與 MCP 套件')
    screen_cmd = subs.add_parser('screen',help='自動找出專案影片中的事件並儲存建議區段')
    screen_cmd.add_argument('ids', nargs='*', help='素材 ID；省略時篩選目前專案的所有影片')
    mode_cmd = subs.add_parser('mode', help='查看或儲存預設模式')
    mode_cmd.add_argument('selection', nargs='?', choices=('cli', 'mcp'))
    options = vars(parser.parse_args())
    command = options.pop('command')
    override = options.pop('mode')
    if command == 'doctor':
        return {'default_mode': connection.selected_mode(), 'service': service_health(),
                'mcp_runtime_available': bool(connection.find_mcp_python())}
    if command == 'mode':
        return connection.save_mode(options['selection']) if options['selection'] else connection.status()
    options = {k:v for k,v in options.items() if v is not None}
    if command == 'batch':
        path = options['plan']
        options = json.loads(sys.stdin.buffer.read().decode('utf-8-sig') if path == '-' else Path(path).read_text('utf-8-sig'))
        if not isinstance(options, dict):
            raise ValueError('計畫最外層須為 JSON 物件')
    if command == 'import-media':
        options['path'] = str(Path(options['path']).resolve())
    mode = override or connection.selected_mode()
    if command == 'screen':
        from event_screen import screen_project
        return screen_project(lambda name, values: dispatch(mode, name, values), options['ids'], mode)
    return dispatch(mode, command, options)


def dispatch(mode, command, options):
    if mode == 'cli':
        return direct(command, options)
    health = service_health()
    if not health['available']:
        raise ValueError(f"無法確認剪輯室服務，尚未提交操作。{health['reason']}")
    runtime = connection.find_mcp_python()
    if not runtime:
        raise ValueError('找不到 MCP 執行環境')
    try:
        child = subprocess.run([runtime, '-X', 'utf8', str(connection.ROOT / 'ride_stdio.py'), COMMANDS[command][0]],
                               input=json.dumps(options), capture_output=True, encoding='utf-8', timeout=330 if command=='transition' else 90)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('MCP 等候逾時；請先查詢專案狀態再重試') from exc
    if child.returncode:
        raise ValueError(child.stderr.strip() or 'MCP 呼叫失敗')
    return json.loads(child.stdout)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except HTTPError as exc:
        sys.exit(exc.read().decode('utf-8', errors='replace'))
    except (URLError, OSError, ValueError) as exc:
        sys.exit(f'剪輯室連線失敗（{connection.BASE_URL}）：{exc}')
