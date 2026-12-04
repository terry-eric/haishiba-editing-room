"""Project-local provenance for custom timeline LUTs and graded source media."""
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from export_options import assert_local_path


def _lut_path(value):
    if not isinstance(value, str) or not value or len(value) > 4096 or '\x00' in value:
        raise ValueError('LUT 路徑無效')
    path = Path(value)
    if not path.is_absolute() or path.suffix.lower() != '.cube':
        raise ValueError('請提供完整的 .cube 路徑')
    assert_local_path(path)
    return str(path)


def _text(record, key, limit):
    value = record.get(key, '')
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError('LUT 來源資料格式無效')
    return value.strip()


def _record(raw, visual_ids):
    if not isinstance(raw, dict) or raw.get('kind') not in ('timeline', 'baked'):
        raise ValueError('LUT 標註類型無效')
    item = {key: _text(raw, key, limit) for key, limit in (
        ('name', 200), ('source', 300), ('source_url', 2048), ('license', 150),
    )}
    if not item['name'] or not (item['source'] or item['source_url']):
        raise ValueError('請填寫 LUT 名稱及來源或來源網址')
    if item['source_url']:
        url = urlsplit(item['source_url'])
        if url.scheme not in ('http', 'https') or not url.hostname or url.username is not None or url.password is not None:
            raise ValueError('請提供 HTTP 或 HTTPS 來源網址')
    item['kind'] = raw['kind']
    if item['kind'] == 'timeline':
        item['path'] = _lut_path(raw.get('path'))
    else:
        ident = raw.get('id')
        if not isinstance(ident, str) or len(ident) != 32 or any(c not in '0123456789abcdef' for c in ident):
            raise ValueError('底色 LUT 識別碼無效')
        ids = raw.get('media_ids')
        if not isinstance(ids, list) or not ids or len(ids) > 10000 or not all(
            isinstance(i, str) and i in visual_ids for i in ids
        ):
            raise ValueError('請選擇專案裡已套色的影片或圖片素材')
        item.update(id=ident, media_ids=list(dict.fromkeys(ids)))
    return item


def _key(item):
    if item['kind'] == 'timeline':
        return ('timeline', os.path.normcase(item['path']))
    return ('baked', item['id'])


def validate_lut_sources(records, media):
    if not isinstance(records, list) or len(records) > 10000:
        raise ValueError('專案 LUT 標註格式無效')
    visual_ids = {item['id'] for item in media if item['type'] in ('video', 'image')}
    validated = [_record(item, visual_ids) for item in records]
    if len({_key(item) for item in validated}) != len(validated):
        raise ValueError('專案 LUT 標註重複')
    return validated


def update_lut_source(project, raw, *, remove=False):
    records = project.get('lut_sources', [])
    if not isinstance(raw, dict):
        raise ValueError('LUT 來源資料格式無效')
    kind = raw.get('kind')
    if kind == 'timeline':
        path = _lut_path(raw.get('path'))
        key = (kind, os.path.normcase(path))
        if not remove and not any(
            os.path.normcase(clip.get('lut_path', '')) == key[1] and clip.get('lut_intensity', 1) > 0
            for clip in project['clips']
        ):
            raise ValueError('目前時間軸沒有使用這個 LUT')
    elif kind == 'baked':
        ident = raw.get('id')
        if ident is not None and not any(_key(item) == (kind, ident) for item in records):
            raise ValueError('找不到要修改的底色 LUT 標註')
        key = (kind, ident or uuid4().hex)
        raw = {**raw, 'id': key[1]}
    else:
        raise ValueError('LUT 標註類型無效')

    updated = [item for item in records if _key(item) != key]
    if not remove:
        updated.append(raw)
    project['lut_sources'] = validate_lut_sources(updated, project['media'])
