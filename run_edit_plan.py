"""Apply a guarded timeline plan locally. Usage: python run_edit_plan.py PORT plan.json"""
import argparse
import json
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def apply_plan(plan, post):
    project_id = plan['project_id']
    revision = plan['revision']
    operations = plan['operations']
    allowed = {'add_clip', 'update_clip', 'replace_clip_media', 'split', 'delete_clip', 'add_text',
               'update_text', 'delete_text', 'update_texts_shadow', 'update_text_animation', 'update_text_styles',
               'global_grade', 'settings'}
    if not isinstance(project_id, str) or not project_id.strip() or type(revision) is not int:
        raise ValueError('需要已讀取的專案 ID 和版本')
    if not isinstance(operations,list) or not 1 <= len(operations) <= 500:
        raise ValueError('需要 1 至 500 項時間軸操作')
    for op in operations:
        if not isinstance(op,dict) or op.get('action') not in allowed or {'revision','project_id'}.intersection(op):
            raise ValueError('操作或版本欄位無效')
    try:
        return post('/api/batch', plan)
    except HTTPError as error:
        if error.code != 404 or json.load(error).get('error') != '找不到 API':
            raise
    created = []
    for index, op in enumerate(operations):
        try:
            result = post('/api/action', dict(op,project_id=project_id,revision=revision))['project']
            if result['_project_id'] != project_id:
                raise RuntimeError('回傳的專案 ID 不符')
            revision = result['_revision']
            if op['action'] in ('split','add_clip','add_text'):
                items = result['texts'] if op['action']=='add_text' else result['clips']
                created.append({'index':index,'id':items[-1]['id']})
        except Exception as error:
            detail = error.read().decode('utf-8','replace') if isinstance(error,HTTPError) else str(error)
            raise RuntimeError(f'前 {index} 項已確認。第 {index+1} 項請核對專案後再繼續。{detail}') from error
    return {'_project_id':project_id,'_revision':revision,'applied':len(operations),'created':created}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('port',type=int,choices=(17865,17866))
    parser.add_argument('plan',help='JSON 檔案，或 - 讀取標準輸入')
    args=parser.parse_args()
    opener=build_opener(ProxyHandler({}), LocalOnly())
    def post(endpoint, body):
        request=Request(f'http://127.0.0.1:{args.port}'+endpoint, data=json.dumps(body).encode(),
                        headers={'Content-Type':'application/json'})
        with opener.open(request,timeout=120) as response:
            return json.load(response)
    try:
        raw=sys.stdin.buffer.read() if args.plan=='-' else Path(args.plan).read_bytes()
        print(json.dumps(apply_plan(json.loads(raw.decode('utf-8-sig')),post),ensure_ascii=False))
    except HTTPError as exc:
        sys.exit(f'HTTP {exc.code}: {exc.read().decode("utf-8","replace")}')
    except (OSError,RuntimeError,KeyError,ValueError) as exc:
        sys.exit(str(exc))
