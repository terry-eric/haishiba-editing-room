"""Trusted local catalogue of ride editing examples and source assets."""

from pathlib import Path
import json


EDITOR = Path(__file__).resolve().parent
SOURCE_ROOT = EDITOR.parent
MANIFEST = EDITOR / 'bundled_assets' / 'ride-templates.json'
FORMATS = {'video': '.mp4', 'overlay': '.png', 'matte': '.png', 'audio': '.wav'}
PACK_DIRS = ('ride_fx30_materials', 'ride_fx_templates', 'Ride_Reel_Reference_FX_Media',
             'Ride_Cinematic_PIP_Templates/examples', 'Ride_Picture_in_Picture_Templates/examples',
             'Ride_PIP_10_Transition_Templates/examples')


def _entries():
    return json.loads(MANIFEST.read_text(encoding='utf-8'))


def _source(entry):
    file = (SOURCE_ROOT / entry['file']).resolve()
    if (file.parent not in {SOURCE_ROOT / directory for directory in PACK_DIRS} or
            file.suffix.lower() != FORMATS.get(entry['kind']) or not file.is_file()):
        raise FileNotFoundError('模板的本機素材目前無法使用')
    return file


def catalogue():
    items = []
    for entry in _entries():
        item = {key: value for key, value in entry.items() if key != 'file'}
        try:
            _source(entry)
        except FileNotFoundError:
            item['available'] = False
        else:
            item['available'] = True
            item['preview'] = '/api/ride-templates/' + entry['id']
        items.append(item)
    return {'items': items}


def asset(ident):
    for entry in _entries():
        if entry['id'] == ident:
            return _source(entry), entry['name']
    raise ValueError('找不到特效模板')
