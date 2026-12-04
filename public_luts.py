"""Metadata for the optional public LUT library."""
import json
from pathlib import Path
from urllib.parse import quote

MANIFEST = Path(__file__).resolve().parent / 'bundled_assets' / 'public-luts.json'
DAEDAL_RELEASE = 'https://github.com/luciansofronie/daedal-downloads/releases/download/packs-v1'
CC0 = 'https://creativecommons.org/publicdomain/zero/1.0/'
STRIPED_REPO = 'stripedpurple/color-grading-luts'


def manifest():
    return json.loads(MANIFEST.read_text(encoding='utf-8'))


def striped_source(pack, item):
    return f"{pack['revision']}/{quote(item['folder'])}/{quote(item['file'])}"


def public_presets(root):
    config = manifest()
    for pack in config['daedal']:
        for item in pack['presets']:
            path = root / pack['directory'] / item['file']
            if not path.is_file():
                continue
            yield {
                'id': item['id'], 'name': item['name'], 'path': str(path.resolve()),
                'group': pack['group'], 'author': 'DAEDAL', 'source_url': pack['source_url'],
                'license': 'CC0 1.0', 'license_url': CC0, 'input_color_space': 'Rec.709',
                'modified': False,
                'attribution': (f"LUT：{path.stem} — DAEDAL | {pack['source_url']} | "
                                f'CC0 1.0 {CC0}（非強制署名）'),
            }
    pack = config['striped_purple']
    github = f'https://github.com/{STRIPED_REPO}/blob'
    license_url = f"{github}/{pack['revision']}/LICENSE"
    for item in pack['presets']:
        path = root / pack['directory'] / item['file']
        if not path.is_file():
            continue
        source = f'{github}/{striped_source(pack, item)}'
        yield {
            'id': item['id'], 'name': item['name'], 'path': str(path.resolve()),
            'group': pack['group'], 'author': 'Striped Purple', 'source_url': source,
            'license': 'MIT', 'license_url': license_url,
            'attribution': (f'LUT：{path.stem} | {source} | '
                            f'MIT © 2020 Nixua {license_url}（散布 LUT 檔案時請附上授權全文）'),
        }
