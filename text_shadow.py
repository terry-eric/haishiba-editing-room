"""Create local, alpha-blurred text-shadow assets for timeline rendering."""
from __future__ import annotations

import math
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont


SHADOW_FIELDS = ('shadow_enabled', 'shadow_color', 'shadow_opacity',
                 'shadow_blur', 'shadow_offset_x', 'shadow_offset_y', 'shadow_layers')


def create_shadow(text: dict, font_path: Path, target: Path) -> dict:
    """Draw only the offset shadow, never an outline or rectangular backdrop.

    The PNG is a short-lived render asset; the original caption remains a
    separate drawtext layer. Both use the editor's project-pixel coordinates.
    """
    font = ImageFont.truetype(str(font_path), int(text['size']))
    value = text['text']
    probe = ImageDraw.Draw(Image.new('L', (1, 1)))
    left, top, right, bottom = probe.multiline_textbbox((0, 0), value, font=font, spacing=0)
    line_width = max((font.getlength(s) for s in value.split('\n')), default=0)
    width = max(1, math.ceil(max(line_width, right) - min(0, left)))
    height = max(1, math.ceil(bottom-top))
    blur = float(text['shadow_blur'])
    layers = int(text.get('shadow_layers', 1))
    margin = (max(8, math.ceil(blur * 4) + 2) if layers == 1
              else max(8, math.ceil((blur + 1.5) * 4) + 4))
    if (width+margin*2)*(height+margin*2) > 50_000_000:
        raise ValueError('陰影文字過長或過大，請縮短文字或縮小字體')
    mask = Image.new('L', (width+margin*2, height+margin*2), 0)
    alpha = round(float(text['shadow_opacity'])*255)
    ImageDraw.Draw(mask).multiline_text((margin-min(0,left), margin-top), value,
                                         font=font, fill=alpha, spacing=0)
    base = mask
    mask = base.filter(ImageFilter.GaussianBlur(radius=blur)) if blur else base.copy()
    if layers == 2:
        # The second, softer shadow is displaced further in the same direction,
        # not symmetrically around the letters. Composite alpha masks only:
        # no outline and no rectangle are introduced behind the text.
        def extra(value):
            return 2 if value > 0 else -2 if value < 0 else 0
        dx=extra(float(text['shadow_offset_x']))
        dy=extra(float(text['shadow_offset_y']))
        if dx == 0 and dy == 0: dx=dy=2
        soft=base.filter(ImageFilter.GaussianBlur(radius=blur+1.5)).point(lambda x: round(x*.75))
        shifted=Image.new('L',base.size,0)
        shifted.paste(soft,(dx,dy))
        mask=ImageChops.screen(mask,shifted)
    color = text['shadow_color']
    rgb = tuple(int(color[i:i+2], 16) for i in (1,3,5))
    layer = Image.new('RGBA', mask.size, (*rgb, 0))
    layer.putalpha(mask)
    layer.save(target)
    return {'width':width, 'height':height, 'margin':margin}
