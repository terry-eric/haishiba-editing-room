"""Start the local editor and open it in the default browser."""
import argparse
import sys
import urllib.error
import urllib.request
import webbrowser

URL = 'http://127.0.0.1:17865/'

def existing_editor():
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(URL + 'api/health', timeout=1) as response:
            return response.headers.get('Server', '').startswith('LocalEditor/')
    except (urllib.error.URLError, TimeoutError, OSError):
        return False

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--no-browser', action='store_true', help='Start the editor without opening a browser.')
args = parser.parse_args()

if existing_editor():
    print(f'剪輯室已在執行：{URL}')
    if not args.no_browser:
        webbrowser.open(URL)
    sys.exit(0)

try:
    from backend import Handler, ThreadingHTTPServer
    server = ThreadingHTTPServer(('127.0.0.1', 17865), Handler)
except ModuleNotFoundError as exc:
    print(f'缺少 Python 套件：{exc.name}。請先參考 README.md 安裝必要套件。')
    sys.exit(1)
except OSError as exc:
    print(f'無法啟動本機服務（連接埠可能已被其他程式使用）：{exc}')
    sys.exit(1)

print(f'剪輯室已啟動：{URL}\n保持這個視窗開啟；按 Ctrl+C 可停止。', flush=True)
if not args.no_browser:
    webbrowser.open(URL)
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
finally:
    server.server_close()
