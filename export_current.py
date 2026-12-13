"""Export the saved timeline of a running local editor using the installed renderer."""
import argparse
from pathlib import Path
import json
import sys
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def main():
    import backend as editor

    parser = argparse.ArgumentParser(description='用目前已儲存的時間軸匯出完整 H.264 MP4')
    parser.add_argument('port', type=int, choices=(17865, 17866))
    parser.add_argument('project_id')
    parser.add_argument('revision', type=int)
    parser.add_argument('output', type=Path)
    parser.add_argument('--bitrate-kbps', type=int, required=True)
    args = parser.parse_args()
    if args.output.suffix.lower() != '.mp4':
        parser.error('此指令僅支援 MP4')
    opener = build_opener(ProxyHandler({}), LocalOnly())
    with opener.open(f'http://127.0.0.1:{args.port}/api/project', timeout=10) as response:
        p = json.load(response)
    if (p['_project_id'], p['_revision']) != (args.project_id, args.revision):
        parser.error('目前專案或版本已變更，請重新讀取專案')
    used = {c['media_id'] for c in p['clips']}
    for media in p['media']:
        if (media['id'] in used and media['type'] == 'video'
                and Path(media['path']).suffix.lower() == '.mp3'):
            refreshed = editor.probe(media['path'])
            if refreshed['type'] == 'audio':
                media.update({k: v for k, v in refreshed.items() if k != 'id'})
    output = args.output.resolve()
    opts = editor.resolve_export(str(output), {'codec':'h264_nvenc','bitrate_kbps':args.bitrate_kbps},
                                 editor.duration(p), editor.ffmpeg_path(), *editor.project_output_size(p))
    editor.render(p, str(output), opts)
    print(json.dumps(editor.EXPORT))
    return 0 if editor.EXPORT['status']=='completed' else 1


if __name__ == '__main__':
    sys.exit(main())
