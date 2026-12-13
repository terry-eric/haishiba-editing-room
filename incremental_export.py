"""Optional closed-GOP replacement for a previous local H.264 MP4.

A manifest contains hashes and time ranges, never a second copy of the movie.
Treat every cache failure as a miss. Only the caller publishes the staged file.
"""
import json
import math
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

import av

from export_video_reuse import digest, stamp


def key(obj):
    return sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode()).hexdigest()


def with_short_gops(args, fps, total):
    """Give short reels internal splice points instead of one 250-frame GOP."""
    if total*fps < 500:
        i = args.index('-c:a')
        return [*args[:i], '-g',str(int(fps)*2),*args[i:]]
    return args


def snapshot(data, p, options, ffmpeg, total, clips, media, shots, audio, folder, font_path):
    """Separate global dependencies from time-local drawtext and cut dependencies."""
    fps = int(p['fps'])
    if (options['codec'] != 'h264_nvenc' or options['container'] != 'mp4'
            or options.get('gpu_processing') or options['range_start'] != 0
            or abs(options['duration']-total) > 1e-6 or not 1 <= fps <= 120
            or fps != p['fps'] or abs(total*fps-round(total*fps)) > 1e-6
            or total < 1 or not clips or any(c.get('speed_curve') for c in clips)):
        return None
    settings = [options.get(k) for k in ('codec','bitrate_kbps','output_width',
                'output_height','output_fit','limit_audio_peak','photo_story')]
    # Same lane for a saved draft and the editor view of that draft.
    lane = key([p['name'], [c['id'] for c in clips]])
    index = Path(data)/'export-ranges'/(lane+'.json')
    constants = [5, stamp(ffmpeg), av.__version__, settings, fps, total, audio,
                 p['width'], p['height'], p.get('output_rotation',0), p.get('global_grade'),
                 bool(shots), p.get('quick_style')]
    # Bump the cache automatically across renderer or filter updates.
    constants.append([stamp(f) for f in sorted(Path(__file__).parent.glob('*.py')) if f.name in
                     ('backend.py','fast_cuts.py','incremental_export.py','master_grade.py',
                      'export_options.py','text_shadow.py','tone_curves.py')])
    constants += [sorted((f.name,digest(f)) for f in Path(folder).glob('*.cube'))]
    blocks = {}
    for i,c in enumerate(clips):
        m = media[c['media_id']]
        source = [m, stamp(m['path']), c]
        if i in shots and not m['has_audio']:
            # Only a silent, independent quick cut may be swapped in place.
            end = c['start'] + (c['out']-c['in'])
            constants.append([i,c['start'],end])
            blocks['v'+str(i)] = [c['start'],end,key([source,shots[i]])]
        else:
            constants.append([i,source])
    for t in p['texts']:
        if t.get('binding_hidden'):
            continue
        if t.get('animation') or t.get('opacity',1) != 1:
            return None
        ident = 't'+t['id']
        if ident in blocks:
            return None
        blocks[ident] = [t['start'],t['start']+t['duration'],
                         key([t,stamp(font_path(t['font_id']))])]
    return index, dict(base=key(constants), blocks=blocks, fps=fps, frames=round(total*fps))


def remember(snapshot, output):
    if not snapshot:
        return
    index, record = snapshot
    temp = None
    try:
        index.parent.mkdir(exist_ok=True)
        out = Path(output).resolve()
        item = dict(record, path=str(out), stamp=stamp(out), checksum=digest(out))
        with NamedTemporaryFile(mode='w', dir=index.parent, encoding='utf8', delete=False) as fp:
            temp = Path(fp.name)
            json.dump(item, fp)
        os.replace(temp, index)
    except (OSError, ValueError):
        pass
    finally:
        if temp:
            try: temp.unlink(missing_ok=True)
            except OSError: pass


def changed(old, new):
    if old['base'] != new['base']:
        return None
    a,b = old['blocks'],new['blocks']
    # JSON preserves order. A reordering of surviving overlays can change stacking.
    if [k for k in a if k in b] != [k for k in b if k in a]:
        return None
    ranges = [d[k] for k in a.keys()|b.keys() if a.get(k) != b.get(k)
              for d in (a,b) if k in d]
    if not ranges:
        return None
    # Include both old and new positions and the inclusive last drawtext frame.
    fps = new['fps']
    return (max(0,math.floor(min(t[0] for t in ranges)*fps)),
            min(new['frames'],math.floor(max(t[1] for t in ranges)*fps)+1))


def require(value):
    if not value:
        raise ValueError('incompatible segment')


def idr(packet):
    # H.264 in MP4 with four-byte AVCC lengths. Never splice at an open GOP.
    data = bytes(packet)
    pos = 0
    while pos+4 < len(data):
        n = int.from_bytes(data[pos:pos+4],'big')
        require(n and pos+4+n <= len(data))
        if data[pos+4] & 31 == 5:
            return True
        pos += 4+n
    return False


def inspect_video(stream, frames, fps):
    v = stream.streams.video[0]
    extra = v.codec_context.extradata
    require(v.codec_context.name == 'h264' and v.frames == frames and v.start_time == 0
            and v.average_rate == fps and abs(v.duration*v.time_base*fps-frames) <= fps/1000
            and extra[0] == 1 and extra[4]&3 == 3)
    return v


def bounds(path, info, span):
    n,fps = info['frames'],info['fps']
    with av.open(str(path)) as src:
        video = inspect_video(src,n,fps)
        require(len(src.streams.video)==1 and len(src.streams.audio)==1)
        start,end = 0,n
        for packet in src.demux(video):
            if packet.is_keyframe and packet.pts is not None and idr(packet):
                pos = packet.pts*video.time_base*fps
                require(pos.denominator == 1)
                if pos <= span[0]:
                    start = int(pos)
                if pos >= span[1]:
                    end = int(pos)
                    break
        colors = (video.colorspace, video.color_range, video.color_primaries, video.color_trc)
    require(0 <= start <= span[0] < span[1] <= end <= n)
    return start,end,colors


def splice(path, patch, target, info, start, end):
    """Replace complete decode-order groups and carry through original AAC and PTS."""
    n,fps = info['frames'],info['fps']
    with av.open(str(path)) as src, av.open(str(patch)) as chunk, \
            av.open(str(target),'w',options={'movflags':'+faststart'}) as dst:
        v = inspect_video(src,n,fps)
        pv = inspect_video(chunk,end-start,fps)
        require(v.time_base == pv.time_base and v.codec_context.extradata == pv.codec_context.extradata)
        a = src.streams.audio[0]
        vo = dst.add_stream_from_template(v)
        vo.time_base = v.time_base
        ao = dst.add_stream_from_template(a)
        ao.time_base = a.time_base
        replacement = (p for p in chunk.demux(pv) if p.dts is not None)
        tick = 1/(fps*v.time_base)
        require(tick.denominator == 1)
        tick = int(tick)
        seen = bytearray(n)
        count = 0
        for packet in src.demux(v,a):
            if packet.dts is None:
                continue
            if packet.stream.type == 'audio':
                packet.stream = ao
            else:
                if count in (0,start,end):
                    require(packet.pts == count*tick and packet.is_keyframe and idr(packet))
                if start <= count < end:
                    require(start*tick <= packet.pts < end*tick)
                    p = next(replacement)
                    if count == start:
                        require(p.is_keyframe and idr(p) and p.pts == 0)
                    p.pts += start*tick
                    p.dts += start*tick
                    require(p.dts == packet.dts and start*tick <= p.pts < end*tick)
                    packet = p
                require(packet.pts % tick == 0 and 0 <= packet.pts < n*tick
                        and not seen[packet.pts//tick] and packet.duration == tick)
                seen[packet.pts//tick] = 1
                packet.stream = vo
                count += 1
            dst.mux(packet)
        require(count == n and next(replacement,None) is None)
    with av.open(str(target)) as check:
        video = inspect_video(check,n,fps)
        require(len(check.streams.audio)==1)
        for cut in (start,end):
            if cut < n:
                check.seek(int(cut/(fps*video.time_base)),stream=video)
                frame = next(check.decode(video))
                require(frame.pts*frame.time_base*fps == cut and not frame.is_corrupt)


def attempt(snapshot, inputs, graph, shots, clips, current, folder, args, staged, state):
    index, info = snapshot
    if not index.is_file():
        return False
    previous = json.loads(index.read_text(encoding='utf8'))
    span = changed(previous,info)
    if not span:
        return False
    src = Path(previous['path'])
    if not src.is_file() or list(stamp(src)) != previous['stamp'] or digest(src) != previous['checksum']:
        state['partial_fallback'] = 'source_changed'
        return False
    start,end,colors = bounds(src,info,span)
    n,fps = info['frames'],info['fps']
    if end-start >= n:
        return False
    patch = staged.with_name('segment.mp4')
    # Quick cuts are independent. Start at a shot boundary to preserve easing,
    # restore absolute PTS for captions and only encode the requested frames.
    cmd = inputs.copy()
    origin = 0
    if shots:
        from fast_cuts import join_graph
        selected = {i:s for i,s in shots.items() if round(clips[i]['start']*fps)<end
                    and round((clips[i]['start']+(clips[i]['out']-clips[i]['in']))*fps)>start}
        origin = round(clips[next(iter(selected))]['start']*fps)
        nodes = join_graph(selected,fps)
        nodes[-1] = nodes[-1].replace('[cutfilm]', f',setpts=PTS+{origin}[cutfilm]')
        (folder/'subshots.txt').write_text(';'.join(nodes),encoding='utf8')
        cmd += ['-filter_complex_script','subshots.txt']
    # Preserve the old VUI. A leading still may have no matrix metadata.
    matrix,rng,primaries,trc = colors
    tags = []
    for field,value,unknown in [('colorspace',matrix,2),('range',rng,0),
                                ('color_primaries',primaries,2),('color_trc',trc,2)]:
        if value != unknown:
            tags.append(f'{field}={value}')
    meta = ',setparams='+':'.join(tags) if tags else ''
    trim = (f'[{current}]trim=start_frame={start-origin}:end_frame={end-origin},'
            f'setpts=PTS-STARTPTS{meta}[limited]')
    (folder/'subvideo.txt').write_text(';'.join([*graph,trim]),encoding='utf8')
    cmd += ['-filter_complex_script','subvideo.txt','-map','[limited]','-an',
            '-frames:v',str(end-start),*args[args.index('-c:v'):args.index('-c:a')],'-movie_timescale',str(fps*1000),str(patch)]
    subprocess.run(cmd,cwd=folder,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                   stderr=subprocess.PIPE,check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    splice(src,patch,staged,info,start,end)
    require(list(stamp(src)) == previous['stamp'])
    state.update(partial_export=True, reused_frames=n-end+start, rendered_frames=end-start,
                 render_range=[start/fps,end/fps], reused_audio=True)
    return True
