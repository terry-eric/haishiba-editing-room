"""Validation and FFmpeg compositing for editable text animation."""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from text_shadow import create_shadow


LIMITS = {
    'from_x': (-1, 1), 'from_y': (-1, 1), 'to_x': (-1, 1), 'to_y': (-1, 1),
    'from_scale': (.1, 4), 'to_scale': (.1, 4),
    'opacity': (0, 1), 'fade_start': (0, 1),
}
OPTIONAL = {'fade_in': (0, 1, 0), 'motion_end': (.02, 1, 1)}
STATIC = dict(from_x=0, from_y=0, to_x=0, to_y=0, from_scale=1, to_scale=1,
              opacity=1, fade_start=1, fade_in=0, motion_end=1)
POSE_FIELDS = {
    'x': (-1, 1, 0), 'y': (-1, 1, 0), 'scale': (.15, 3, 1),
    'opacity': (0, 1, 1), 'angle': (-180, 180, 0), 'mask': (0, 1, 1),
}
EASINGS = {'smooth', 'out', 'in', 'linear'}
REVEALS = {'right', 'left', 'down', 'up', 'center-x', 'center-y'}


def _validation_number(number, minimum, maximum, label):
    if type(number) not in (int, float) or not minimum <= number <= maximum:
        raise ValueError(f'文字動畫參數 {label} 超出範圍')
    return float(number)


def validate_animation(value):
    if value is None:
        return None
    if (not isinstance(value, dict) or not LIMITS.keys() <= value.keys()
            or value.keys() - LIMITS.keys() - OPTIONAL.keys() - {'keyframes', 'reveal'}):
        raise ValueError('文字動畫設定不完整')
    result = {}
    limits = {**{key: (*bounds, None) for key, bounds in LIMITS.items()}, **OPTIONAL}
    for key, (minimum, maximum, default) in limits.items():
        result[key] = _validation_number(value.get(key, default), minimum, maximum, key)
    if result['fade_in'] > result['fade_start']:
        raise ValueError('淡入結束時間不得晚於淡出開始時間')
    if 'keyframes' in value:
        frames = value['keyframes']
        if not isinstance(frames, list) or not 2 <= len(frames) <= 16:
            raise ValueError('文字動畫須有 2 至 16 個關鍵影格')
        normalized = []
        for frame in frames:
            if not isinstance(frame, dict) or frame.keys() - POSE_FIELDS.keys() - {'at', 'ease'}:
                raise ValueError('文字關鍵影格內容無效')
            point = _validation_number(frame.get('at'), 0, 1, 'at')
            ease = frame.get('ease', 'smooth')
            if not isinstance(ease, str) or ease not in EASINGS:
                raise ValueError('文字動畫的緩動方式無效')
            if normalized and point - normalized[-1]['at'] < .001 - 1e-10:
                raise ValueError('文字關鍵影格時間須依序相隔至少 0.1%')
            pose = {key: _validation_number(frame.get(key, default), lo, hi, key)
                    for key, (lo, hi, default) in POSE_FIELDS.items()}
            normalized.append(dict(pose, at=point, ease=ease))
        if normalized[0]['at'] != 0 or normalized[-1]['at'] != 1:
            raise ValueError('文字關鍵影格需從 0% 開始並以 100% 結束')
        result['keyframes'] = normalized
    if 'reveal' in value:
        reveal = value['reveal']
        if not isinstance(reveal, str) or reveal not in REVEALS or 'keyframes' not in result:
            raise ValueError('文字揭示方向無效')
        result['reveal'] = reveal
    return result


def _raster(text, font_file, path, box_padding):
    """Rasterize only the styled text; it stays separate from the footage."""
    font = ImageFont.truetype(str(font_file), max(1, text['size']))
    value = text['text']
    probe = ImageDraw.Draw(Image.new('L', (1, 1)))
    left, top, right, bottom = probe.multiline_textbbox(
        (0, 0), value, font=font, spacing=0)
    left = min(0, left)
    width = max(1, math.ceil(max(right, *(font.getlength(line) for line in value.split('\n'))) - left))
    height = max(1, math.ceil(bottom - top))
    margin = max(
        2, box_padding, text['outline_width'],
        math.ceil((text['shadow_blur'] + 2) * 4 + max(
            abs(text['shadow_offset_x']), abs(text['shadow_offset_y'])) + 5),
    )
    if (width + 2 * margin) * (height + 2 * margin) > 12_000_000:
        raise ValueError('動畫文字過長或過大，請拆成數句或縮小字體')
    layer = Image.new('RGBA', (width + 2 * margin, height + 2 * margin))
    if text['box_opacity']:
        pad = box_padding
        ImageDraw.Draw(layer).rectangle(
            (margin - pad, margin - pad, margin + width + pad - 1, margin + height + pad - 1),
            fill=text['box_color'] + f'{round(text["box_opacity"] * 255):02x}',
        )
    if text['shadow_enabled'] and text['shadow_opacity']:
        shadow_path = path.with_suffix('.shadow.png')
        metrics = create_shadow(text, font_file, shadow_path)
        with Image.open(shadow_path) as shadow:
            offset = margin - metrics['margin']
            layer.alpha_composite(shadow, (
                offset + round(text['shadow_offset_x']), offset + round(text['shadow_offset_y'])))
        shadow_path.unlink()
    glyphs = Image.new('RGBA', layer.size)
    ImageDraw.Draw(glyphs).multiline_text(
        (margin - left, margin - top), value, font=font, spacing=0,
        fill=text['color'], stroke_width=text['outline_width'],
        stroke_fill=text['outline_color'] + 'a6')
    layer.alpha_composite(glyphs)
    layer.save(path)
    return width, height, margin


def _eased(phase, mode):
    if mode == 'out':
        return f'(1-pow(1-({phase}),3))'
    if mode == 'in':
        return f'pow({phase},3)'
    if mode == 'linear':
        return phase
    return f'(({phase})*({phase})*(3-2*({phase})))'


def _curve(animation, key, timeline, length):
    default = POSE_FIELDS[key][2]
    frames = animation.get('keyframes')
    if not frames:
        return f'{default:.12g}'
    if all(frame[key] == frames[0][key] for frame in frames):
        return f'{frames[0][key]:.12g}'
    value = f'{frames[-1][key]:.12g}'
    for a, b in reversed(list(zip(frames, frames[1:]))):
        begin = a['at'] * length
        end = b['at'] * length
        start = a[key]
        distance = b[key] - start
        blend = f'{start:.12g}'
        if distance:
            phase = f'clip((({timeline})-{begin:.12g})/{end-begin:.12g},0,1)'
            blend = f'{blend}+({distance:.12g})*{_eased(phase, b["ease"])}'
        value = f'if(lt({timeline},{end:.12g}),{blend},{value})'
    return value


def _mask(reveal, width, height, margin, progress):
    x, y = f'(X-{margin})/{width}', f'(Y-{margin})/{height}'
    position = {
        'right': x, 'left': f'1-({x})', 'down': y, 'up': f'1-({y})',
        'center-x': f'abs(2*({x})-1)', 'center-y': f'abs(2*({y})-1)',
    }[reveal]
    return f'if(gte({progress},1),1,if(lte({progress},0),0,lt({position},{progress})))'


def _rotation_bounds(width, height, max_angle):
    max_angle = min(math.pi / 2, math.radians(max_angle))

    def extent(primary, secondary):
        angle = min(max_angle, math.atan2(secondary, primary))
        return 2 * math.ceil((primary * math.cos(angle) + secondary * math.sin(angle) + 2) / 2)

    return extent(width, height), extent(height, width)


def append_animation(graph, current, text, index, directory, font, fps, overlay_format, box_padding):
    animation = text.get('animation', STATIC)
    opacity = text.get('opacity', 1) * animation['opacity']
    start, length = text['start'], text['duration']
    name = f'animated_text{index}.png'
    width, height, margin = _raster(text, font, Path(directory) / name, box_padding)
    source, output = f'animated_src{index}', f'text{index}'

    # Match the preview's smoothstep between the starting and ending poses.
    def eased(variable):
        phase = f'clip(({variable})/{length * animation["motion_end"]:.12g},0,1)'
        return f'({phase}*{phase}*(3-2*{phase}))'

    def interpolate(first, last, time):
        if animation[first] == animation[last]:
            return f'{animation[first]:.12g}'
        return f'({animation[first]:.12g}+({animation[last] - animation[first]:.12g})*{eased(time)})'

    def zoom(time):
        base = interpolate('from_scale', 'to_scale', time)
        factor = _curve(animation, 'scale', time, length)
        return f'clip(({base})*({factor}),.1,4)'

    filters = [
        f'movie={name}:dec_threads=1', 'loop=loop=-1:size=1:start=0',
        f'settb=1/{fps}', 'setpts=N', f'trim=duration={length:.12g}', 'format=rgba',
    ]
    if opacity != 1:
        filters.append(f'colorchannelmixer=aa={opacity:.12g}')
    if animation['fade_in'] > 0:
        filters.append(f'fade=t=in:st=0:d={length * animation["fade_in"]:.12g}:alpha=1')
    if animation['fade_start'] < 1:
        fade = length * animation['fade_start']
        filters.append(f'fade=t=out:st={fade:.12g}:d={length - fade:.12g}:alpha=1')
    effects_opacity = _curve(animation, 'opacity', 'T', length)
    if animation.get('reveal') or effects_opacity != '1':
        coverage = (_mask(animation['reveal'], width, height, margin,
                          _curve(animation, 'mask', 'T', length))
                    if animation.get('reveal') else '1')
        filters += [
            'format=gbrap',
            f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='alpha(X,Y)*({effects_opacity})*({coverage})'",
        ]
    frames = animation.get('keyframes', [])
    angle_max = max((abs(frame['angle']) for frame in frames), default=0)
    if angle_max:
        pad_w, pad_h = _rotation_bounds(width + 2 * margin, height + 2 * margin, angle_max)
        if pad_w * pad_h > 16_000_000:
            raise ValueError('旋轉的文字過長或過大，請拆成數句或縮小字體')
        degrees = _curve(animation, 'angle', 't', length)
        filters.append(f"rotate=a='({degrees})*PI/180':ow={pad_w}:oh={pad_h}:fillcolor=none")
    size = zoom('t')
    filters += [
        f"scale=w='max(2,round(iw*{size}))':h='max(2,round(ih*{size}))':eval=frame",
        f'setpts=PTS+{start:.12g}/TB', 'setsar=1',
    ]
    graph.append(','.join(filters) + f'[{source}]')
    time = f't-{start:.12g}'
    phase_scale = zoom(time)
    x, y = text['x'], text['y']
    shift_x = f'{interpolate("from_x", "to_x", time)}+({_curve(animation, "x", time, length)})'
    shift_y = f'{interpolate("from_y", "to_y", time)}+({_curve(animation, "y", time, length)})'
    x_expr = f'W*({x}+{shift_x})-w/2+{width*(.5-x):.12g}*{phase_scale}'
    y_expr = f'H*({y}+{shift_y})-h/2+{height*(.5-y):.12g}*{phase_scale}'
    graph.append(
        f"[{current}][{source}]overlay=x='{x_expr}':y='{y_expr}':"
        f"eof_action=pass:repeatlast=0:enable='gte(t,{start:.12g})*lt(t,{start+length:.12g})'"
        f"{overlay_format}[{output}]"
    )
    return output
