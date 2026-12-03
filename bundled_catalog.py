"""Offline catalogue of bundled assets and their original license information."""
from __future__ import annotations
import json
import re
from pathlib import Path

from font_styles import available_bundled_fonts
from lut_support import preset_list

ROOT = Path(__file__).resolve().parent
SOUND_DIR = (ROOT / 'bundled_assets' / 'sounds').resolve()


def _sounds():
    manifest = json.loads((SOUND_DIR / 'manifest.json').read_text(encoding='utf-8'))
    result = []
    for original in manifest['items']:
        item = dict(original)
        if not re.fullmatch(r'[a-z0-9-]{1,64}', item.get('id', '')):
            raise ValueError('內建音效識別碼無效')
        file = (SOUND_DIR / item['file']).resolve()
        if not file.is_relative_to(SOUND_DIR) or not file.is_file() or file.suffix.lower() not in {'.wav', '.ogg'}:
            raise ValueError('內建音效檔案無效')
        item['path'] = str(file)
        item['preview_url'] = '/api/bundled-sound/' + item['id']
        result.append(item)
    if len({x['id'] for x in result}) != len(result):
        raise ValueError('內建音效識別碼重複')
    return result


def sound_path(ident):
    for item in _sounds():
        if item['id'] == ident:
            return Path(item['path'])
    raise ValueError('找不到內建音效')


def catalog():
    return {'sounds': _sounds(), 'fonts': available_bundled_fonts(),
            'luts': [p for p in preset_list()['presets'] if p.get('license')]}
