"""Animate and composite the nine catalog mattes using their preview frames."""
from contextlib import contextmanager
from pathlib import Path

import av
from PIL import Image


def movie(key):
    return Path(__file__).resolve().parent / 'frontend' / 'mattes' / (key + '.mp4')


@contextmanager
def renderer(preset, effects, size):
    if preset.key in effects:
        yield effects[preset.key]
        return
    with av.open(str(movie(preset.key))) as container:
        frames = container.decode(video=0)
        def composite(painter, before, after, third, time, read):
            try:
                f = next(frames)
            except StopIteration as exc:
                raise ValueError('動態遮罩長度不足') from exc
            mask = Image.fromarray(f.to_ndarray(format='gray')).resize(size, Image.Resampling.BILINEAR)
            return Image.composite(after, before, mask)
        yield composite
