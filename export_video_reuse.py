"""Reuse the encoded picture of the last verified, full-length local MP4 export."""
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def stamp(path):
    path = Path(path).resolve(strict=True)
    st = path.stat()
    return (str(path), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def digest(path):
    with Path(path).open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


def picture_key(options, total, ffmpeg, clips, media, video_graph, folder, output_args):
    if (options.get('codec') != 'h264_nvenc' or options.get('container') != 'mp4'
            or options.get('gpu_processing') or options['range_start'] != 0
            or abs(options['duration'] - total) > 1e-6):
        return None
    try:
        inputs = [(i, m['type'], stamp(m['path']), c['in'], c['out'], c['playback_mode'])
                  for i, c in enumerate(clips)
                  for m in [media[c['media_id']]] if m['type'] != 'audio']
        if not inputs:
            return None
        # These are precisely the generated files referenced by the picture filters.
        # Curve-audio WAVs and filtergraph scripts do not affect picture identity.
        assets = sorted((p.name, digest(p)) for p in Path(folder).iterdir()
                        if p.suffix.lower() in ('.cube','.png','.otf','.ttf','.ttc')
                        or p.name.startswith('caption') and p.suffix == '.txt')
        settings = [options.get(k) for k in ('container','codec','bitrate_kbps','duration',
                                              'output_width','output_height','output_fit')]
        record = [1, stamp(ffmpeg), inputs, video_graph, assets, settings, output_args]
        return sha256(json.dumps(record, ensure_ascii=True).encode()).hexdigest()
    except (OSError, ValueError):
        return None


def previous_picture(index, key):
    if key is None:
        return None
    try:
        entry = json.loads(index.read_text(encoding='utf8'))
        source = Path(entry['path'])
        if entry['key'] == key and list(stamp(source)) == entry['stamp'] and digest(source) == entry['hash']:
            return source
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def remember_picture(index, key, output):
    if key is None:
        return
    tmp = None
    try:
        entry = dict(key=key, path=str(Path(output).resolve()), stamp=stamp(output), hash=digest(output))
        with NamedTemporaryFile(mode='w', dir=index.parent, encoding='utf8', delete=False) as f:
            tmp = Path(f.name)
            json.dump(entry, f)
        os.replace(tmp, index)
    except (OSError, ValueError):
        pass  # A failed optional index write must not invalidate a completed export.
    finally:
        if tmp is not None:
            try: tmp.unlink(missing_ok=True)
            except OSError: pass


def stream_copy_command(inputs, source, audio_graph, folder, audio_args, staging):
    old_video = inputs.count('-i')
    (Path(folder) / 'mix.txt').write_text(';'.join(audio_graph), encoding='utf8')
    return inputs + ['-i', str(source), '-filter_complex_script', 'mix.txt',
        '-map', f'{old_video}:v:0', '-map', '[audio]', '-c:v', 'copy',
        *audio_args, '-progress', 'pipe:1', '-nostats', str(staging)]
