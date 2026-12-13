"""Read GIF exposures and save local, lossless copies after frame edits."""
from bisect import bisect_left, bisect_right
from itertools import accumulate
from pathlib import Path
import io

from PIL import GifImagePlugin, Image, ImageOps

from export_options import assert_local_path


SUFFIXES = {'.gif', '.apng'}
MAX_FRAMES = 1000
MAX_DELAY = 60_000
MAX_DECODED_PIXELS = 96_000_000
MAX_SHEET_FRAMES = 60


def local_file(value):
    assert_local_path(value)
    path = Path(value).resolve(strict=True)
    assert_local_path(path)
    if not path.is_file():
        raise ValueError('請選擇本機檔案')
    return path


def is_gif_media(media):
    return media['type'] == 'video' and Path(media['path']).suffix.lower() in SUFFIXES


def fingerprint(path):
    stat = path.stat()
    return f'{stat.st_mtime_ns}:{stat.st_size}'


def read_animation(path):
    with Image.open(path) as image:
        expected = 'GIF' if path.suffix.lower() == '.gif' else 'PNG'
        if image.format != expected or image.info.get('default_image'):
            raise ValueError('無法讀取這個動畫檔案')
        width, height = image.size
        delays = []
        for index in range(MAX_FRAMES + 1):
            try:
                image.seek(index)
            except EOFError:
                break
            if index == MAX_FRAMES:
                raise ValueError(f'GIF 一次最多支援 {MAX_FRAMES} 格')
            delay = round(image.info.get('duration', 0))
            # FFmpeg and common GIF players use 100 ms for missing or very short GIF delays.
            delays.append(100 if expected == 'GIF' and delay < 20 else max(1, delay))
    return width, height, delays


def frame_image(path, index):
    with Image.open(path) as image:
        if image.format == 'PNG' and not image.is_animated and index != 0:
            raise EOFError('找不到這一格')
        image.seek(index)
        return ImageOps.exif_transpose(image).convert('RGBA')


def preview_png(path, index):
    image = frame_image(path, index)
    image.thumbnail((720, 720), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()


def sheet_frames(path, columns, rows, margin, durations):
    if (type(columns) is not int or type(rows) is not int
            or not 1 <= columns <= 10 or not 1 <= rows <= 10
            or not 2 <= columns * rows <= MAX_SHEET_FRAMES):
        raise ValueError('格線須為 2 至 60 格，每列與每欄最多 10 格')
    if type(margin) is not int or not 0 <= margin <= 100:
        raise ValueError('每格裁邊須為 0 至 100 像素')
    count = columns * rows
    delays = [durations] * count if type(durations) is int else durations
    if (not isinstance(delays, list) or len(delays) != count
            or any(type(ms) is not int or not 20 <= ms <= MAX_DELAY or ms % 10 for ms in delays)):
        raise ValueError('請為全部影格或每格指定 20 至 60000 毫秒，使用 10 毫秒的倍數')
    with Image.open(path) as source:
        if source.is_animated or source.width * source.height > MAX_DECODED_PIXELS:
            raise ValueError('請使用尺寸在支援範圍內的單張格線圖片')
        image = ImageOps.exif_transpose(source)
        width, height = image.width // columns, image.height // rows
        if min(width, height) <= 2 * margin:
            raise ValueError('裁邊後的影格尺寸不足')
        # Use one cell size and distribute any remainder over the grid boundaries.
        frames = []
        for row in range(rows):
            for column in range(columns):
                x = image.width * column // columns + margin
                y = image.height * row // rows + margin
                frames.append(image.crop((x, y, x + width - 2 * margin, y + height - 2 * margin)).convert('RGBA'))
    return frames, delays


def write_gif(frames, delays, target):
    samples = Image.new('RGB', (128 * min(len(frames), 8), 128 * ((len(frames) + 7) // 8)))
    transparent = any(frame.getchannel('A').getextrema()[0] < 128 for frame in frames)
    for index, frame in enumerate(frames):
        tile = frame.convert('RGB')
        tile.thumbnail((128, 128), Image.Resampling.LANCZOS)
        samples.paste(tile, (128 * (index % 8), 128 * (index // 8)))
    palette = samples.quantize(colors=255 if transparent else 256)
    frame_options = {'disposal': 1}
    header_options = {'loop': 0, 'optimize': False}
    if transparent:
        header_options.update(background=255, transparency=255)
        frame_options.update(disposal=2, transparency=255)
    with target.open('xb') as output:
        for index, (frame, delay) in enumerate(zip(frames, delays)):
            indexed = frame.convert('RGB').quantize(palette=palette)
            if transparent:
                indexed = indexed.point([*range(255), 0])
                indexed.paste(255, mask=frame.getchannel('A').point(lambda alpha: 255 if alpha < 128 else 0))
            if index == 0:
                header, _ = GifImagePlugin.getheader(indexed, info=header_options)
                output.writelines(header)
            # Write one exposure at a time, including identical adjacent cels.
            output.writelines(GifImagePlugin.getdata(indexed, duration=delay, **frame_options))
        output.write(b';')


def validate_plan(items, delays, width, height):
    if not isinstance(items, list) or not len(delays) <= len(items) <= MAX_FRAMES:
        raise ValueError(f'GIF 一次最多支援 {MAX_FRAMES} 格')
    if len(items) * width * height > MAX_DECODED_PIXELS:
        raise ValueError('這段 GIF 的影格數與尺寸超出逐格編輯容量')
    plan = []
    next_index = 0
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('逐格編輯格式無效')
        delay = item.get('duration_ms')
        if type(delay) is not int or not 1 <= delay <= MAX_DELAY:
            raise ValueError('每格停留時間須為 1 到 60000 毫秒')
        if set(item) in ({'index', 'duration_ms'}, {'index', 'duration_ms', 'image_id'}):
            if type(item['index']) is not int or item['index'] != next_index or next_index >= len(delays):
                raise ValueError('原始影格順序已改變，請重新開啟逐格編輯')
            if 'image_id' in item and (not isinstance(item['image_id'], str) or not item['image_id']):
                raise ValueError('請為替換影格指定素材庫圖片')
            next_index += 1
        elif set(item) == {'image_id', 'duration_ms'}:
            if not next_index or not isinstance(item['image_id'], str) or not item['image_id']:
                raise ValueError('請在選取的影格後插入圖片')
        else:
            raise ValueError('逐格編輯格式無效')
        plan.append(item)
    if next_index != len(delays):
        raise ValueError('原始影格不完整，請重新開啟逐格編輯')
    if sum(item['duration_ms'] for item in plan) > 86_400_000:
        raise ValueError('GIF 總長度超過剪輯室支援範圍')
    return plan


def write_animation(source, plan, images, size, target):
    """Use APNG for the edited copy to preserve every source pixel and millisecond."""
    with Image.open(source) as original:
        frames = []
        for item in plan:
            if 'image_id' not in item:
                original.seek(item['index'])
                frame = original.convert('RGBA')
            else:
                frame = ImageOps.contain(frame_image(images[item['image_id']], 0), size, Image.Resampling.LANCZOS)
                canvas = Image.new('RGBA', size)
                canvas.paste(frame, ((size[0] - frame.width) // 2, (size[1] - frame.height) // 2))
                frame = canvas
            frames.append(frame)
        frames[0].save(target, format='PNG', save_all=True, append_images=frames[1:],
                       duration=[item['duration_ms'] for item in plan], loop=1, disposal=1, blend=0)


def time_mapper(delays, plan):
    """Map source cuts onto the edited copy, including insertions after an included frame."""
    edges = [0, *accumulate(delays)]
    revised_start, revised_delays = [], []
    cursor = 0
    for item in plan:
        if 'index' in item:
            revised_start.append(cursor)
            revised_delays.append(item['duration_ms'])
        cursor += item['duration_ms']

    def remap(seconds):
        milliseconds = round(seconds * 1000, 8)
        if milliseconds >= edges[-1]:
            return cursor / 1000
        index = max(0, bisect_right(edges, milliseconds) - 1)
        fraction = (milliseconds - edges[index]) / delays[index]
        return (revised_start[index] + fraction * revised_delays[index]) / 1000

    return remap


def trim_filter(delays, start, end):
    """Retain the exposure already visible at a cut inside a held frame."""
    starts = [0, *accumulate(delays)][:-1]
    first = max(0, bisect_right(starts, round(start * 1000, 8)) - 1)
    last = bisect_left(starts, round(end * 1000, 8))
    offset = start - starts[first] / 1000
    return f"trim=start_frame={first}:end_frame={last},setpts='max(0,PTS-STARTPTS-{offset:.10g}/TB)',"
