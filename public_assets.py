"""Search and download public Wikimedia Commons media without uploading user data.

Source metadata is informational and untrusted; every item still requires review
of its original file page and all applicable licence, privacy and other rights.
"""
from __future__ import annotations

import hashlib
import html
import http.client
import ipaddress
import json
import os
import re
import socket
import tempfile
from email.utils import parsedate_to_datetime
import threading
import time
import uuid
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

from export_options import assert_local_path

_API = 'https://commons.wikimedia.org/w/api.php'
_ALLOWED_HOSTS = frozenset({'commons.wikimedia.org', 'upload.wikimedia.org'})
_API_HOST = 'commons.wikimedia.org'
_MAX_API_BYTES = 4 * 1024 * 1024
_MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
_TIMEOUT = 20
_LOCK = threading.RLock()
_CACHE = {}
_CACHE_SECONDS = 300
_RETRY_UNTIL = 0.0
_KINDS = {'all', 'image', 'video', 'audio'}
_MIME_EXTENSIONS = {
    'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp',
    'video/mp4': '.mp4', 'video/webm': '.webm', 'video/ogg': '.ogv',
    'audio/ogg': '.ogg', 'audio/mpeg': '.mp3', 'audio/wav': '.wav',
    'audio/x-wav': '.wav', 'audio/flac': '.flac', 'audio/x-flac': '.flac',
    'audio/webm': '.webm', 'application/ogg': '.ogg',
}
_NOTICE = '授權欄位來自原始資料，請在使用前核對來源頁、署名方式及其他權利；不可僅憑此清單判斷商業用途。'


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'): self.skip += 1
        elif tag in ('br', 'p', 'div', 'li'): self.parts.append(' ')
    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self.skip: self.skip -= 1
        elif tag in ('p', 'div', 'li'): self.parts.append(' ')
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)


def _text(value, max_length=1000):
    if not isinstance(value, str): return ''
    parser = _Text()
    try:
        parser.feed(value[:100000]); parser.close()
        result = ''.join(parser.parts)
    except (ValueError, AssertionError):
        result = value[:100000]
    return re.sub(r'\s+', ' ', ''.join(c for c in result if ord(c) >= 32 and ord(c) != 127)).strip()[:max_length]


def _user_agent():
    # The optional contact should be a real project URL or email supplied by
    # the operator; do not synthesize a user identity or a fictional contact.
    contact = os.environ.get('RIDE_WIKIMEDIA_CONTACT', '').strip()
    if contact and (len(contact) > 160 or not re.fullmatch(r'[\x20-\x7e]+', contact) or any(c in contact for c in '()\r\n')):
        raise ValueError('Wikimedia 連絡資訊格式無效')
    return f'RideEditor/1.0 ({contact or "local desktop editor; contact not configured"}) Python-urllib/3'


def _safe_url(url, *, api=False):
    if not isinstance(url, str) or len(url) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in url):
        raise ValueError('公開素材網址無效')
    parsed = urlsplit(url)
    try: port = parsed.port
    except ValueError: raise ValueError('公開素材網址連接埠無效') from None
    if (parsed.scheme != 'https' or parsed.username is not None or parsed.password is not None or
            parsed.hostname not in ({_API_HOST} if api else _ALLOWED_HOSTS) or port not in (None, 443) or parsed.fragment):
        raise ValueError('只允許 Wikimedia 的 HTTPS 網址')
    return url


def _public_dns(url):
    host = urlsplit(url).hostname
    try: addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError: raise ValueError('無法解析 Wikimedia 服務位置') from None
    if not addresses: raise ValueError('無法解析 Wikimedia 服務位置')
    for entry in addresses:
        try: address = ipaddress.ip_address(entry[4][0].split('%')[0])
        except ValueError: raise ValueError('Wikimedia 服務位置無效') from None
        if not address.is_global: raise ValueError('拒絕連線至非公開網路位置')
    return addresses[0][4][0].split('%')[0]


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        # Resolve and validate in the connection itself, then connect to that
        # exact IP; hostname remains the TLS SNI/certificate-verification name.
        addr = _public_dns('https://' + self.host + '/')
        raw = socket.create_connection((addr, self.port), self.timeout, self.source_address)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


class _PinnedHTTPSHandler(HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PinnedHTTPSConnection, req, context=self._context)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl): return None


_OPENER = build_opener(ProxyHandler({}), _NoRedirect(), _PinnedHTTPSHandler())


def _open(url, *, api=False):
    global _RETRY_UNTIL
    remaining = _RETRY_UNTIL - time.monotonic()
    if remaining == float('inf'): raise ValueError('公開素材服務要求較長時間暫停，本次連線不再重試')
    if remaining > 0: raise ValueError(f'公開素材服務要求稍後再試（約 {int(remaining)+1} 秒）')
    # DNS is checked on every hop; proxy use is disabled. Only official hostnames
    # are accepted, regardless of what the caller or a redirect supplies.
    for attempt in range(4):
        _safe_url(url, api=api)
        _public_dns(url)
        req = Request(url, headers={'User-Agent': _user_agent(), 'Accept': 'application/json' if api else '*/*'})
        try:
            return _OPENER.open(req, timeout=_TIMEOUT)
        except HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308) and attempt < 3:
                location = exc.headers.get('Location')
                exc.close()
                if not location: raise ValueError('公開素材來源轉址無效') from None
                url = urljoin(url, location)
                continue
            if exc.code == 429:
                retry = exc.headers.get('Retry-After', '')
                exc.close()
                try:
                    if retry.isdigit() and len(retry)>8: seconds = float('inf')
                    else: seconds = int(retry) if retry.isdigit() else int((parsedate_to_datetime(retry) - datetime.now(timezone.utc)).total_seconds())
                except (ValueError, TypeError, OverflowError):
                    seconds = 30
                if seconds > 86400:
                    _RETRY_UNTIL=float('inf')
                    raise ValueError('公開素材服務要求較長時間暫停，本次連線不再重試') from None
                seconds=max(1, seconds)
                _RETRY_UNTIL=max(_RETRY_UNTIL, time.monotonic()+seconds)
                raise ValueError(f'公開素材服務要求暫停查詢，請約 {seconds} 秒後重試') from None
            exc.close()
            raise ValueError(f'公開素材服務回應錯誤（HTTP {exc.code}）') from None
        except (URLError, TimeoutError, OSError):
            raise ValueError('無法連接公開素材服務，請檢查網路後重試') from None
    raise ValueError('公開素材來源轉址次數過多')


def _json_request(params):
    url = _API + '?' + urlencode({'action':'query', 'format':'json', 'formatversion':'2', **params})
    with _LOCK:
        with _open(url, api=True) as resp:
            raw = resp.read(_MAX_API_BYTES + 1)
    if len(raw) > _MAX_API_BYTES: raise ValueError('公開素材服務回傳資料過大')
    try: body = json.loads(raw.decode('utf-8'))
    except (UnicodeError, ValueError): raise ValueError('公開素材服務回傳格式無效') from None
    if not isinstance(body, dict) or body.get('error'):
        raise ValueError('公開素材服務無法完成查詢')
    pages = body.get('query', {}).get('pages', [])
    if not isinstance(pages, list): raise ValueError('公開素材服務回傳格式無效')
    return pages


def _kind(mime, media_type='', title=''):
    if not isinstance(mime, str) or mime not in _MIME_EXTENSIONS: return None
    if mime == 'application/ogg':
        suffix = Path(title).suffix.lower() if isinstance(title, str) else ''
        if media_type == 'AUDIO' and suffix in ('.ogg', '.oga'): return 'audio'
        if media_type == 'VIDEO' and suffix in ('.ogg', '.ogv'): return 'video'
        return None
    kind = mime.split('/', 1)[0]
    return kind if kind in ('image','video','audio') else None


def _metadata(page):
    if not isinstance(page, dict) or type(page.get('pageid')) is not int or page['pageid'] <= 0:
        return None
    infos = page.get('imageinfo')
    if not isinstance(infos, list) or not infos or not isinstance(infos[0], dict): return None
    info = infos[0]; mime = info.get('mime'); kind = _kind(mime, info.get('mediatype',''), page.get('title',''))
    if not kind: return None
    ext = info.get('extmetadata') if isinstance(info.get('extmetadata'), dict) else {}
    def field(name, maximum=1000):
        v = ext.get(name)
        return _text(v.get('value'), maximum) if isinstance(v, dict) else ''
    def safe_value(name):
        v = ext.get(name)
        return v.get('value') if isinstance(v, dict) else ''
    try:
        download = _safe_url(info.get('url', ''))
        source = _safe_url(info.get('descriptionurl', ''), api=True)
    except ValueError: return None
    thumbnail = info.get('thumburl', '')
    if thumbnail:
        try: thumbnail = _safe_url(thumbnail)
        except ValueError: thumbnail = ''
    lic_url = safe_value('LicenseUrl')
    if not isinstance(lic_url,str) or len(lic_url)>2048 or not lic_url.startswith('https://'): lic_url=''
    raw_req=safe_value('AttributionRequired')
    required = True if raw_req in (True, 'true', '1', 1) else False if raw_req in (False, 'false', '0', 0) else None
    size=info.get('size')
    if type(size) is not int or size < 0: return None
    return {'id':page['pageid'], 'title':_text(page.get('title',''), 240), 'kind':kind, 'mime':mime,
            'size':size, 'creator':field('Artist'), 'source_page':source, 'license':field('LicenseShortName',200) or field('UsageTerms',200),
            'license_url':lic_url, 'credit':field('Credit'), 'description':field('ImageDescription',1000),
            'download_url':download, 'thumbnail_url':thumbnail, 'attribution_required':required,
            'license_review_required':True, 'notice':_NOTICE,
            'source_sha1':info.get('sha1') if isinstance(info.get('sha1'),str) and re.fullmatch(r'[a-f0-9]{40}',info.get('sha1')) else ''}


def _imageinfo_params():
    return {'prop':'imageinfo', 'iiprop':'url|size|mime|mediatype|sha1|extmetadata', 'iiurlwidth':'320',
            'iiextmetadatafilter':'Artist|Credit|ImageDescription|LicenseShortName|UsageTerms|LicenseUrl|AttributionRequired'}


def search(query, kind='all', limit=10):
    if not isinstance(query,str) or not query.strip() or len(query.strip()) > 120:
        raise ValueError('請輸入 1 至 120 字的公開素材搜尋詞')
    query=query.strip()
    if any(ord(c)<32 or ord(c)==127 for c in query) or re.search(r'(?i)(?:https?://|[a-z]:[\\/]|\\\\)',query):
        raise ValueError('搜尋詞不能包含網址、本機路徑或控制字元')
    if kind not in _KINDS: raise ValueError('不支援的公開素材種類')
    if type(limit) is not int or not 1 <= limit <= 20: raise ValueError('搜尋數量須為 1 至 20')
    # Server-side filetype filters narrow the returned set; MIME is also
    # validated independently, because search results can be incomplete.
    suffix={'image':' filetype:bitmap','video':' filetype:video','audio':' filetype:audio','all':''}[kind]
    key=(query,kind,limit)
    with _LOCK:
        cached=_CACHE.get(key)
        if cached and time.monotonic()-cached[0] < _CACHE_SECONDS:
            return json.loads(json.dumps(cached[1],ensure_ascii=False))
        pages=_json_request({'generator':'search','gsrsearch':query+suffix,'gsrnamespace':'6','gsrlimit':str(limit), **_imageinfo_params()})
        out=[]
        for page in pages:
            item=_metadata(page)
            if item and (kind=='all' or item['kind']==kind): out.append(item)
        result={'results':out,'notice':_NOTICE,'source':'Wikimedia Commons'}
        _CACHE[key]=(time.monotonic(),result)
        if len(_CACHE)>100: _CACHE.pop(next(iter(_CACHE)))
        return json.loads(json.dumps(result,ensure_ascii=False))


def _by_id(page_id):
    if type(page_id) is not int or not 1 <= page_id <= 2**63-1:
        raise ValueError('公開素材識別碼無效')
    pages=_json_request({'pageids':str(page_id),**_imageinfo_params()})
    matches=[_metadata(page) for page in pages]
    item=next((x for x in matches if x and x['id']==page_id),None)
    if not item: raise ValueError('找不到支援的公開素材')
    return item


def download(page_id, managed_root):
    item=_by_id(page_id)
    if not 0 < item['size'] <= _MAX_DOWNLOAD_BYTES:
        raise ValueError('素材大小無效或超過 200 MB 上限')
    if not item['source_sha1']:
        raise ValueError('來源未提供可驗證的檔案雜湊，無法下載')
    path=Path(managed_root).expanduser()
    if not path.is_absolute(): raise ValueError('素材儲存位置必須是本機完整路徑')
    assert_local_path(path)
    path.mkdir(parents=True,exist_ok=True)
    path=path.resolve(strict=True); assert_local_path(path)
    if not path.is_dir(): raise ValueError('素材儲存位置無效')
    temp_path=None; final_path=None
    try:
        sha256=hashlib.sha256(); sha1=hashlib.sha1(); size=0
        with _LOCK:
            with _open(item['download_url']) as resp:
                declared=resp.headers.get('Content-Length')
                if declared and (not declared.isdigit() or int(declared)>_MAX_DOWNLOAD_BYTES):
                    raise ValueError('素材大小超過上限或來源資料不正確')
                with tempfile.NamedTemporaryFile(mode='wb',prefix='.commons-',suffix='.part',dir=path,delete=False) as out:
                    temp_path=Path(out.name)
                    while True:
                        block=resp.read(1024*1024)
                        if not block: break
                        size+=len(block)
                        if size>_MAX_DOWNLOAD_BYTES or size>item['size']: raise ValueError('素材大小與來源資料不一致')
                        out.write(block); sha256.update(block); sha1.update(block)
                    out.flush(); os.fsync(out.fileno())
        if size != item['size'] or sha1.hexdigest() != item['source_sha1']:
            raise ValueError('素材大小或雜湊不符，已停止匯入')
        extension = '.ogv' if item['mime']=='application/ogg' and item['kind']=='video' else _MIME_EXTENSIONS[item['mime']]
        final_path=path / f"commons-{page_id}-{uuid.uuid4().hex[:12]}{extension}"
        sidecar=final_path.with_suffix(final_path.suffix + '.json')
        metadata={**item,'sha256':sha256.hexdigest(),'retrieved_at':datetime.now(timezone.utc).isoformat(),
                  'path':str(final_path),'metadata_path':str(sidecar),'modified':'未修改'}
        # Unique UUID file names plus exclusive sidecar creation prevent overwrite.
        with sidecar.open('x',encoding='utf-8') as out:
            json.dump(metadata,out,ensure_ascii=False,indent=2,allow_nan=False); out.flush(); os.fsync(out.fileno())
        try:
            os.link(temp_path,final_path)
        except Exception:
            sidecar.unlink(missing_ok=True)
            raise
        temp_path.unlink(missing_ok=True); temp_path=None
        return {'asset':metadata}
    finally:
        if temp_path is not None: temp_path.unlink(missing_ok=True)
