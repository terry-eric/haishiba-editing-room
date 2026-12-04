"""Local source sampling and short temporal checks for editorial screening."""

import math
from statistics import median

import av
import numpy as np
from PIL import Image

from editorial_rank import decide
from media_library import _local_existing, _preview_source

VERSION = 1
ONSET = '動作起勢候選'


def _video(container):
    stream = next((stream for stream in container.streams.video
                   if not stream.disposition & av.stream.Disposition.attached_pic), None)
    if not stream:
        raise ValueError('找不到可取樣的影片軌道。')
    return stream


def _sample_times(duration):
    if duration < 18:
        count = 5 if duration < 3 else 7
    elif duration < 80:
        count = max(8, math.ceil(duration / 5) + 1)
    else:
        count = min(120, max(16, math.ceil(duration / 12) + 1))
    padding = min(.18, duration * .04)
    return np.linspace(padding, duration - padding, count)


def _sample(path, duration, model, progress, accurate):
    samples, matrix = [], []
    previous_pixels = previous_embedding = None
    with av.open(str(path), options={'protocol_whitelist':'file,pipe,crypto,data'}) as container:
        stream = _video(container)
        origin = (stream.start_time or 0) * stream.time_base
        stream.codec_context.thread_count = 2 if accurate else 1
        if not accurate:
            stream.codec_context.skip_frame = 'NONKEY'
        points = _sample_times(duration)
        for index, seconds in enumerate(points):
            progress(index, len(points))
            container.seek(int((seconds + origin) / stream.time_base), stream=stream, backward=True)
            frame_at = None
            for attempt, frame in enumerate(container.decode(stream)):
                if frame.time is None:
                    continue
                at = max(0., float(frame.time - origin))
                if at > duration:
                    break
                frame_at = (round(at, 3), frame)
                if not accurate or at >= seconds - .02 or attempt >= 160:
                    break
            if not frame_at:
                continue
            at, frame = frame_at
            at = min(at, duration)
            if samples and at <= samples[-1][0] + .015:
                continue
            ratio = min(1, 250 / max(frame.width, frame.height))
            image = Image.fromarray(frame.to_ndarray(width=max(1, round(frame.width * ratio)),
                                                    height=max(1, round(frame.height * ratio)), format='rgb24'))
            if frame.rotation:
                image = image.rotate(frame.rotation, expand=True)
            pixels = np.asarray(image.resize((48, 32)).convert('L'), dtype=np.float32) / 255
            jump = float(np.mean(np.abs(pixels - previous_pixels))) if previous_pixels is not None else 0.
            detail = float(np.mean(np.abs(np.diff(pixels, axis=0))) + np.mean(np.abs(np.diff(pixels, axis=1))))
            samples.append([at, float(pixels.mean()), float(pixels.std()), jump, detail])
            embedding = model.embedding(image)
            change = float(1 - np.dot(previous_embedding, embedding)) if previous_embedding is not None else 0.
            matrix.append([change, *model.scores(embedding)])
            previous_pixels, previous_embedding = pixels, embedding
    return samples, matrix


def _motion_samples(path, center, duration):
    start, end = max(0., center - 3.1), min(duration, center + 1.5)
    values = []
    with av.open(str(path), options={'protocol_whitelist':'file,pipe,crypto,data'}) as container:
        stream = _video(container)
        stream.codec_context.thread_count = 2
        origin = (stream.start_time or 0) * stream.time_base
        container.seek(int((start + origin) / stream.time_base), stream=stream, backward=True)
        previous = None
        next_time = start
        for frame in container.decode(stream):
            if frame.time is None:
                continue
            at = float(frame.time - origin)
            if at > end:
                break
            if at < next_time - .035:
                continue
            next_time = at + .16
            pixels = frame.to_ndarray(width=96, height=54, format='gray')[9:45, 12:84].astype(np.float32) / 255
            if previous is not None:
                delta = pixels - previous
                values.append((at, float(np.mean(np.abs(delta - np.median(delta)))), abs(float(delta.mean()))))
            previous = pixels
    return values


def _locate_motion(values, center):
    choices = []
    for index in range(4, len(values) - 3):
        at, jump, exposure = values[index]
        before = median(x[1] for x in values[index - 4:index])
        window = values[index:index + 4]
        after = median(x[1] for x in window)
        if after < max(.038, before * 2.05) or after - before < .026 or exposure > .105:
            continue
        steady = sum(x[1] >= max(.027, before * 1.6) and x[2] <= .11 for x in window)
        if steady >= 3 and jump < .21 and abs(at - center) <= 2.7:
            choices.append((after - before - abs(at - center) * .006, at))
    return round(max(choices)[1], 3) if choices else None


def analyze(media, model, progress):
    original = _local_existing(media['path'])
    source = _preview_source(original, media)
    duration = media['duration']
    if duration < .05:
        raise ValueError('影片短於剪輯室可標記的 0.05 秒。')
    sample_progress = lambda done, total: progress(80 * done / total, 100)
    try:
        samples, matrix = _sample(source, duration, model, sample_progress, accurate=duration <= 9)
        if len(samples) < 3 and duration > 1.8:
            samples, matrix = _sample(source, duration, model, sample_progress, accurate=True)
    except av.FFmpegError:
        if source == original:
            raise
        source = original
        samples, matrix = _sample(source, duration, model, sample_progress, accurate=duration <= 9)
    if not samples:
        raise ValueError('無法取到可辨識的影片畫格。')
    material = {'duration': duration, 'samples': samples}
    choices = decide(material, matrix)
    onset_choices = sorted((choice for _, _, tags, choice in choices if ONSET in tags and choice['rank'] >= .267),
                           key=lambda choice: -choice['rank'])[:2]
    marks = []
    for index, choice in enumerate(onset_choices):
        progress(80 + index * 8, 100)
        try:
            at = _locate_motion(_motion_samples(source, choice['at'], duration), choice['at'])
            if at is not None:
                marks.append({'i': choice['i'], 'at': min(at, duration)})
        except av.FFmpegError:
            pass
    if marks:
        choices = decide(material, matrix, marks)
    tags = sorted({tag for _, _, theme, _ in choices for tag in theme})
    status = min((status for _, status, _, _ in choices), key=('優先保留','備選','待複看').index)
    times = [0., *(sample[0] for sample in samples), duration]
    info = dict(version=VERSION, status=status, tags=tags, samples=len(samples),
                max_gap=round(max(right - left for left, right in zip(times, times[1:])), 3))
    progress(100, 100)
    return [event for event, _, _, _ in choices], info
