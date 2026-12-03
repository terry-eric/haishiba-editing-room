"""Local 3D .cube LUT validation and built-in preset discovery."""
from pathlib import Path
import math

PRESET_DIR = Path(__file__).resolve().parent / 'luts'
PRESETS = [('warm', '暖陽'), ('cool', '冷調'), ('film', '電影感')]
SLAY_PRESETS = [
    ('slay-01-amber', 'slay 琥珀暖色'),
    ('slay-02-fade', 'slay 柔霧褪色'),
    ('slay-03-neon', 'slay 霓虹冷色'),
    ('slay-04-film', 'slay 底片電影'),
    ('slay-05-portrait', 'slay 柔和人像'),
]
SLAY_SOURCE_COMMIT = 'a1709044efe115640dde1dee17d4185fc059af0d'
DAEDAL_PRESETS = [
    ('DAEDAL_01_Natural_Vivid', '自然鮮明'),
    ('DAEDAL_02_Alpine', '高山'),
    ('DAEDAL_03_Coastal', '海岸'),
    ('DAEDAL_04_Golden_Light', '金色陽光'),
    ('DAEDAL_05_Green_Forest', '綠色森林'),
    ('DAEDAL_06_Overcast_Fix', '陰天調整'),
    ('DAEDAL_07_Urban_Concrete', '城市水泥'),
    ('DAEDAL_08_Street_Night', '街頭夜景'),
    ('DAEDAL_09_Autumn', '秋色'),
    ('DAEDAL_10_Nordic_Doc', '北歐紀實'),
    ('DAEDAL_11_Clean_Doc', '清晰紀實'),
    ('DAEDAL_12_Desert_Road', '沙漠公路'),
]
DAEDAL_SOURCE_URL = 'https://daedal.art/resources/travel-and-documentary-pack/'
MAX_BYTES = 16 * 1024 * 1024
MAX_SIZE = 65


def preset_list():
    presets = [{'id': ident, 'name': name, 'path': str((PRESET_DIR / (ident + '.cube')).resolve())}
               for ident, name in PRESETS if (PRESET_DIR / (ident + '.cube')).is_file()]
    for ident, name in SLAY_PRESETS:
        path = PRESET_DIR / 'slay' / (ident + '.cube')
        if not path.is_file():
            continue
        source_url = f'https://github.com/slaycamera/luts/blob/{SLAY_SOURCE_COMMIT}/luts/{ident}.cube'
        presets.append({
            'id': ident, 'name': name, 'path': str(path.resolve()),
            'author': 'slay', 'source_url': source_url,
            'license': 'CC BY 4.0', 'license_url': 'https://creativecommons.org/licenses/by/4.0/',
            'modified': False,
            'attribution': (f'LUT: {ident} by slay | {source_url} | '
                            'CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ | '
                            'LUT 未修改'),
        })
    for ident, name in DAEDAL_PRESETS:
        path = PRESET_DIR / 'daedal' / (ident + '.cube')
        if not path.is_file():
            continue
        presets.append({
            'id': ident, 'name': f'DAEDAL {name}（Rec.709）', 'path': str(path.resolve()),
            'author': 'DAEDAL', 'source_url': DAEDAL_SOURCE_URL,
            'license': 'CC0 1.0', 'license_url': 'https://creativecommons.org/publicdomain/zero/1.0/',
            'modified': False, 'input_color_space': 'Rec.709',
            'attribution': (f'LUT: {ident} by DAEDAL | {DAEDAL_SOURCE_URL} | '
                            'CC0 1.0 https://creativecommons.org/publicdomain/zero/1.0/ | '
                            'LUT 未修改（非強制署名）'),
        })
    return {'presets': presets}


def load_cube(path):
    """Read a finite red-fastest 3D .cube file. No path is interpreted as an FFmpeg expression."""
    if not isinstance(path, str) or not path.strip():
        raise ValueError('請提供 LUT 的完整本機路徑')
    p = Path(path).expanduser()
    if not p.is_absolute() or p.suffix.lower() != '.cube':
        raise ValueError('LUT 必須是完整路徑的 .cube 檔案')
    try:
        p = p.resolve(strict=True)
        if not p.is_file() or p.stat().st_size > MAX_BYTES:
            raise ValueError('LUT 檔案不存在或超過 16 MB')
        text = p.read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError) as exc:
        raise ValueError('無法讀取 LUT 檔案') from exc
    size = None
    dmin = [0., 0., 0.]
    dmax = [1., 1., 1.]
    values = []
    seen_values = False
    for line in text.splitlines():
        line = line.split('#', 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        key = parts[0].upper()
        if key == 'TITLE':
            continue
        if key == 'LUT_1D_SIZE':
            raise ValueError('目前只支援 3D .cube LUT，不支援 1D 或混合 LUT')
        if key == 'LUT_3D_SIZE':
            if size is not None or seen_values or len(parts) != 2:
                raise ValueError('LUT_3D_SIZE 格式無效')
            try:
                size = int(parts[1])
            except ValueError as exc:
                raise ValueError('LUT_3D_SIZE 格式無效') from exc
            if size < 2 or size > MAX_SIZE:
                raise ValueError('3D LUT 尺寸必須為 2 到 65')
        elif key in ('DOMAIN_MIN', 'DOMAIN_MAX'):
            if seen_values or len(parts) != 4:
                raise ValueError('LUT 輸入範圍格式無效')
            try:
                nums = [float(v) for v in parts[1:]]
            except ValueError as exc:
                raise ValueError('LUT 輸入範圍格式無效') from exc
            if not all(math.isfinite(v) for v in nums):
                raise ValueError('LUT 輸入範圍必須是有限數字')
            if key == 'DOMAIN_MIN': dmin = nums
            else: dmax = nums
        else:
            if size is None or len(parts) != 3:
                raise ValueError('LUT 資料格式無效；僅支援 3D .cube')
            try:
                rgb = [float(v) for v in parts]
            except ValueError as exc:
                raise ValueError('LUT 色彩資料必須是數字') from exc
            if not all(math.isfinite(v) and -16 <= v <= 16 for v in rgb):
                raise ValueError('LUT 色彩資料超出支援範圍')
            values.extend(rgb)
            seen_values = True
            if len(values) > size**3 * 3:
                raise ValueError('LUT 色彩資料數量過多')
    if size is None or len(values) != size**3 * 3:
        raise ValueError('3D LUT 色彩資料數量不正確')
    if any(lo >= hi for lo, hi in zip(dmin, dmax)):
        raise ValueError('LUT 輸入範圍的最大值必須大於最小值')
    return {'size': size, 'domain_min': dmin, 'domain_max': dmax, 'data': values}


def write_cube(cube, path):
    """Write normalized validated data under a safe temporary filename for FFmpeg."""
    values = cube['data']
    with open(path, 'w', encoding='ascii', newline='\n') as f:
        f.write('LUT_3D_SIZE %d\n' % cube['size'])
        # FFmpeg builds differ in their handling of DOMAIN_MIN/MAX. Normalize the
        # input explicitly in the filter graph, so the on-disk table uses [0, 1].
        f.write('DOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n')
        for i in range(0, len(values), 3):
            f.write(' '.join(format(v, '.9g') for v in values[i:i+3]) + '\n')


def ffmpeg_domain_filter(cube):
    """Map the .cube domain to 0..1 explicitly, matching the WebGL preview."""
    lo, hi = cube['domain_min'], cube['domain_max']
    if lo == [0., 0., 0.] and hi == [1., 1., 1.]: return ''
    expr = []
    for channel, minimum, maximum in zip('rgb', lo, hi):
        expr.append(f"{channel}='clip((val/maxval-({minimum:.9g}))/({maximum-minimum:.9g})*maxval,0,maxval)'")
    return 'lutrgb=' + ':'.join(expr) + ','
