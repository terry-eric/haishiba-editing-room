"""A restricted registry of local fonts shared by browser preview and rendering."""
from __future__ import annotations

import json
import os
from pathlib import Path

_FONT_DIR = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
_BUNDLED_FONT = Path(__file__).resolve().parent / 'assets' / 'fonts' / 'noto-sans-tc' / 'NotoSansTC.ttf'
_ASSET_FONTS = Path(__file__).resolve().parent / 'assets' / 'fonts'
_BUNDLED_FONTS = (
    ('bundled_noto_sans_tc', 'Noto Sans TC（內建）', _BUNDLED_FONT,
     'Adobe；The Noto Project Authors', 'https://github.com/google/fonts/tree/main/ofl/notosanstc'),
    ('bundled_noto_serif_tc', 'Noto Serif TC 宋體（內建）', _ASSET_FONTS / 'noto-serif-tc' / 'NotoSerifTC.ttf',
     'Google；Adobe', 'https://github.com/google/fonts/tree/main/ofl/notoseriftc'),
    ('bundled_lxgw_wenkai_tc', '霞鶩文楷 TC（內建）', _ASSET_FONTS / 'lxgw-wenkai-tc' / 'LXGWWenKaiTC-Regular.ttf',
     'The LXGW WenKai Project Authors', 'https://github.com/google/fonts/tree/main/ofl/lxgwwenkaitc'),
    ('bundled_lxgw_wenkai_tc_bold', '霞鶩文楷 TC 粗體（內建）', _ASSET_FONTS / 'lxgw-wenkai-tc' / 'LXGWWenKaiTC-Bold.ttf',
     'The LXGW WenKai Project Authors', 'https://github.com/google/fonts/tree/main/ofl/lxgwwenkaitc'),
    ('bundled_iansui', '芫荽 Iansui（內建）', _ASSET_FONTS / 'iansui' / 'Iansui-Regular.ttf',
     'The Iansui Project Authors', 'https://github.com/google/fonts/tree/main/ofl/iansui'),
)
_CANDIDATES = (
    ('msjh', '微軟正黑體', 'msjh.ttc'),
    ('msjh_bold', '微軟正黑體 粗體', 'msjhbd.ttc'),
    ('msjh_light', '微軟正黑體 細體', 'msjhl.ttc'),
    ('noto_sans_tc', 'Noto Sans TC', 'NotoSansTC-VF.ttf'),
    ('noto_serif_tc', 'Noto Serif TC', 'NotoSerifTC-VF.ttf'),
    ('kaiu', '標楷體', 'kaiu.ttf'),
    ('mingliu', '細明體', 'mingliu.ttc'),
    ('arial', 'Arial', 'arial.ttf'),
    ('arial_bold', 'Arial Bold', 'arialbd.ttf'),
    ('arial_black', 'Arial Black', 'ariblk.ttf'),
    ('arial_italic', 'Arial Italic', 'ariali.ttf'),
    ('arial_bold_italic', 'Arial Bold Italic', 'arialbi.ttf'),
    ('times', 'Times New Roman', 'times.ttf'),
    ('times_bold', 'Times New Roman Bold', 'timesbd.ttf'),
    ('times_italic', 'Times New Roman Italic', 'timesi.ttf'),
    ('courier', 'Courier New', 'cour.ttf'),
)

def available_fonts():
    """Only return installed fonts explicitly listed above, never arbitrary paths."""
    fonts = [{'id': ident, 'label': label} for ident, label, name in _CANDIDATES
             if (_FONT_DIR / name).is_file()]
    fonts.extend({'id': ident, 'label': label} for ident, label, path, _author, _source in _BUNDLED_FONTS if path.is_file())
    return fonts


def used_font_ids(data_dir, available, current):
    """Read font IDs only from saved projects and their checkpoints."""
    registered = {font['id'] for font in available}
    used = set()

    def read(project):
        if not isinstance(project, dict) or not isinstance(project.get('texts'), list):
            return
        for text in project['texts']:
            if isinstance(text, dict):
                font = text.get('font_id', 'msjh')
                if isinstance(font, str) and font in registered:
                    used.add(font)

    read(current)
    roots = (data_dir.glob('project.json'), (data_dir / 'projects').glob('*.json'),
             (data_dir / 'checkpoints').glob('*/*.json'))
    for entries in roots:
        for path in entries:
            try:
                if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
                    continue
                item = json.loads(path.read_text(encoding='utf-8-sig'))
            except (OSError, ValueError):
                continue
            read(item)
            if isinstance(item, dict):
                read(item.get('project'))
    return [font['id'] for font in available if font['id'] in used]


def available_bundled_fonts():
    """Public metadata for bundled, unmodified fonts whose files are present."""
    return [{'id': ident, 'name': label, 'author': author, 'source_url': source,
             'license': 'SIL Open Font License 1.1',
             'license_url': 'https://openfontlicense.org/open-font-license-official-text/',
             'attribution': '影片中的文字不需署名；字體檔隨附版權及 OFL 授權。'}
            for ident, label, path, author, source in _BUNDLED_FONTS if path.is_file()]

def font_path(font_id):
    for ident, _label, path, _author, _source in _BUNDLED_FONTS:
        if font_id == ident and path.is_file():
            return path
    for ident, _label, name in _CANDIDATES:
        path = _FONT_DIR / name
        if ident == font_id and path.is_file():
            return path
    raise ValueError('找不到指定的本機字體')

def default_font():
    fonts = available_fonts()
    if not fonts:
        raise ValueError('找不到支援的本機字體')
    return fonts[0]['id']
