"""Decode small source-relative reference frames for local AI shot selection."""
from pathlib import Path
import hashlib
import json
import math
import os
import tempfile
import zipfile

import av
import numpy as np


def sample_footage(path, times, *, cache_dir=None, width=90, height=160):
    path = Path(path).resolve(strict=True)
    times = tuple(float(t) for t in times)
    if not all(type(n) is int and 0 < n <= 4096 for n in (width, height)):
        raise ValueError('預覽尺寸須介於 1 與 4096 之間')
    if cache_dir is None:
        cache_dir = Path(__file__).resolve().parent / 'data' / 'shot-samples'
    if not times or not all(math.isfinite(t) and t >= 0 for t in times):
        raise ValueError('取樣時間必須為非負有限數字')
    st = path.stat()
    identity = [1, str(path), st.st_ino, st.st_size, st.st_mtime_ns, times, width, height]
    target = Path(cache_dir) / (hashlib.sha256(json.dumps(identity).encode()).hexdigest() + '.npz')
    if target.is_file():
        try:
            with np.load(target, allow_pickle=False) as saved:
                frames = saved['frames']
                if frames.shape == (len(times), height, width, 3) and frames.dtype == np.uint8:
                    return frames, float(saved['duration'])
        except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
            pass
    with av.open(str(path)) as cap:
        stream = cap.streams.video[0]
        stream.thread_type = 'FRAME'
        stream.thread_count = 4
        origin = stream.start_time or 0
        base = float(stream.time_base)
        duration = float(stream.duration * stream.time_base) if stream.duration else cap.duration / 1e6
        rate = float(stream.average_rate or 30)
        decoded = {}
        cursor = None
        iterator = None
        for t in sorted(set(times)):
            if t >= duration:
                raise ValueError(f'取樣時間超過素材長度：{t}')
            if cursor is None or t - cursor > 1.5:
                cap.seek(origin + int(t / base), stream=stream)
                iterator = cap.decode(stream)
                cursor = None
            while cursor is None or cursor + .5/rate < t:
                frame = next(iterator, None)
                if frame is None: raise ValueError(f'未取得 {t} 秒的影格')
                if frame.pts is not None: cursor = (frame.pts-origin)*base
            decoded[t] = frame.reformat(width=width,height=height,format='rgb24').to_ndarray()
        frames = np.stack([decoded[t] for t in times])
    target.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as file:
        tmp = Path(file.name)
    try:
        with tmp.open('wb') as file:
            np.savez(file, frames=frames, duration=duration)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return frames, duration


def main():
    """Build one contact sheet per source, keeping candidate-list order."""
    import argparse
    from concurrent.futures import ThreadPoolExecutor
    from PIL import Image, ImageDraw

    parser = argparse.ArgumentParser(description='AI 批次挑片。JSON 清單每項包含 path 及 times（素材內秒數）。')
    parser.add_argument('manifest', type=Path)
    parser.add_argument('output_dir', type=Path)
    parser.add_argument('--cache-dir', type=Path)
    args = parser.parse_args()
    jobs = json.loads(args.manifest.read_text(encoding='utf-8-sig'))
    if not isinstance(jobs, list) or not jobs:
        parser.error('需要非空的素材清單')
    args.output_dir.mkdir(parents=True, exist_ok=True)

    def screen(item):
        i, row = item
        times = row['times']
        frames, duration = sample_footage(row['path'], times, cache_dir=args.cache_dir)
        columns = min(6, len(times))
        sheet = Image.new('RGB', (90 * columns, 180 * ((len(times)+columns-1)//columns)))
        draw = ImageDraw.Draw(sheet)
        for j, (frame, at) in enumerate(zip(frames, times)):
            x, y = (j % columns) * 90, (j // columns) * 180
            sheet.paste(Image.fromarray(frame), (x, y))
            draw.text((x+2, y+161), f'{at:.2f}s', fill='white')
        dest = args.output_dir / f'{i+1:04d}.jpg'
        sheet.save(dest, quality=93)
        return dict(path=row['path'], duration=duration, sheet=str(dest.resolve()))

    with ThreadPoolExecutor(max_workers=4) as workers:
        print(json.dumps(list(workers.map(screen, enumerate(jobs)))))


if __name__ == '__main__':
    main()
