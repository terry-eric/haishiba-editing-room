"""Opt-in full-frame, uninterrupted edit. Keep stacked/effect shots on the usual path."""
from functools import lru_cache
from pathlib import Path
from motion_tools import keyframe_expr
import gif_frames


def signature(path):
    st = Path(path).stat()
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


@lru_cache(maxsize=24)
def gif_info(path, stamp):
    if path.suffix.lower()=='.gif':
        # Read packet durations without compositing every GIF frame twice.
        import av
        try:
            with av.open(str(path)) as source:
                stream=source.streams.video[0]
                delays=[]
                for packet in source.demux(stream):
                    if not packet.size:
                        continue
                    if not packet.duration or len(delays)>=gif_frames.MAX_FRAMES:
                        break
                    delays.append(round(packet.duration*packet.time_base*1000))
                else:
                    if delays and min(delays)>=20 and stream.frames==len(delays):
                        return stream.width,stream.height,delays
        except (OSError,ValueError,IndexError):
            pass
    return gif_frames.read_animation(path)


def animation(path):
    path = gif_frames.local_file(path)
    w, h, delays = gif_info(path, signature(path))
    return w, h, list(delays)


def eligible(clips, media, fps, total, width, height, options):
    if (not options.get('quick_cuts') or options.get('gpu_processing')
            or (options['codec'] != 'h264_nvenc' and not options.get('photo_story'))
            or max(width,height)>1280
            or not float(fps).is_integer() or int(fps) < 1):
        return False
    cursor = 0
    count = 0
    for c in clips:
        m = media[c['media_id']]
        if m['type'] == 'audio':
            continue
        frames = (c['out']-c['in'])*fps
        if (abs(c['start']*fps-cursor)>1e-6 or abs(frames-round(frames))>1e-6 or frames<1
                or c['speed']!=1 or c.get('speed_curve') or c['playback_mode']!='normal'
                or c.get('lut_path') or c.get('transition_in') or c.get('local_color')
                or c.get('reframe_x') or c.get('reframe_y') or c.get('rotation')
                or (c['brightness'],c['contrast'],c['saturation'])!=(0,1,1)):
            return False
        keys=c.get('keyframes',[])
        if c.get('photo_card') and (keys or not options.get('photo_story')):
            return False
        for k in keys:
            z=k.get('zoom',1)
            if (k.get('opacity',1)!=1 or z>10 or z<1+2*max(abs(k['x']),abs(k['y']))
                    or k['x']!=keys[0]['x'] or k['y']!=keys[0]['y']):
                return False
        count+=1
        cursor+=round(frames)
    return count>=2 and abs(cursor-total*fps)<1e-6


def anchored_zoom(keys, fps, cubic=False):
    # Move all four corners together around a fixed centre. Fractional coordinates
    # survive interpolation instead of snapping the crop origin to even pixels.
    z=keyframe_expr(keys,'zoom',f'(on/{fps})')
    x,y=keys[0]['x'],keys[0]['y']
    corners=[]
    for i in range(4):
        corners.append(f"x{i}='W*({.5+x:.12g}+({(i%2)-.5})*({z}))'")
        corners.append(f"y{i}='H*({.5+y:.12g}+({(i//2)-.5})*({z}))'")
    interp='cubic' if cubic else 'linear'
    return f'perspective=sense=destination:eval=frame:interpolation={interp}:'+':'.join(corners)+','


def card(index,w,h):
    # Keep the entire landscape shot visible and reserve space for the caption.
    def even(x):return 2*round(x/2)
    fw=even(w*.90); fh=even(fw*9/16); edge=even(w*.017)
    bw=even(w/8); bh=even(h/8)
    y=even(h*.426-(fh+edge*5)/2)
    shift=even(h*.058)
    return (f'split=2[back{index}][print{index}];'
            f'[back{index}]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},'
            f'gblur=sigma=9,eq=brightness=-0.14:saturation=0.82,scale={w}:{h}:flags=bilinear,setsar=1[soft{index}];'
            f'[print{index}]scale={fw}:{fh}:force_original_aspect_ratio=decrease:force_divisible_by=2,'
            f'pad={fw+edge*2}:{fh+edge*5}:(ow-iw)/2:{edge}+({fh}-ih)/2:0xFFFAEF,setsar=1,'
            f'format=yuva420p,fade=t=in:st=0:d=0.16:alpha=1[paper{index}];'
            f"[soft{index}][paper{index}]overlay=x=(W-w)/2:y='{y}+{shift}*pow(max(0,1-t/0.38),3)':shortest=1,")


def shot(index,c,m,timing,scaler,rate,fades,w,h,fps,story=False):
    frames=round((c['out']-c['in'])*fps)
    freeze=''
    if m['type']=='image':
        freeze=f'trim=end_frame=1,loop=loop={frames+1}:size=1:start=0,setpts=N/({fps}*TB),'
    if (story and m['type']=='image' and not c.get('photo_card')
            and c.get('keyframes') and all(k['x']==0 and k['y']==0 for k in c['keyframes'])):
        # Work on a bounded source image, then resize once for delivery.
        cap=(f'scale={w*2}:{h*2}:force_original_aspect_ratio=decrease:force_divisible_by=2,'
             if m['width']>2*w or m['height']>2*h else '')
        chain=(f'[{index}:v]{timing}trim=end_frame=1,{cap}format=yuv420p,'
               f"crop=w='2*round(min(iw,ih*{w}/{h})/2)':h='2*round(min(ih,iw*{h}/{w})/2)',"
               f'setsar=1,{freeze}setpts=PTS-STARTPTS,{rate},'
               +anchored_zoom(c['keyframes'],fps,cubic=True)
               +f'scale={w}:{h},{fades}')
    elif story and c.get('photo_card'):
        chain=(f'[{index}:v]{timing}setsar=1,{freeze}setpts=PTS-STARTPTS,{rate},'
               f'format=yuv420p,'+card(index,w,h)+fades)
    else:
        chain=(f'[{index}:v]{timing}{scaler},setsar=1,{freeze}setpts=PTS-STARTPTS,{rate},'
               f'format=yuv420p,{fades}pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,')
        keys=c.get('keyframes',[])
        if any(k.get('zoom',1)!=1 for k in keys):
            chain+=anchored_zoom(keys,fps)
    return (chain+f'setsar=1,format=yuv420p,tpad=stop_mode=clone:stop_duration={c["out"]-c["in"]:.10g},'
            f'trim=end_frame={frames},setpts=N/({fps}*TB)[cut{index}]')


def caption(graph,current,t,i,font,filename,scale):
    start=t['start']; end=start+t['duration']
    opacity=f'max(0,min(1,min((t-{start})/0.13,({end}-t)/0.09)))'
    rise=f'{round(12*scale)}*pow(max(0,1-(t-{start})/0.21),3)'
    box=f"box=1:boxcolor=0x{t['box_color'][1:]}@{t['box_opacity']}:boxborderw={round(7*scale)}"
    outline=f"borderw={t['outline_width']}:bordercolor=0x{t['outline_color'][1:]}@0.65"
    shadow=(f":shadowcolor=0x{t['shadow_color'][1:]}@{t['shadow_opacity']}"
            f":shadowx={round(t['shadow_offset_x'])}:shadowy={round(t['shadow_offset_y'])}" if t['shadow_enabled'] else '')
    graph.append(f"[{current}]drawtext=fontfile={font}:textfile={filename}:expansion=none:fontcolor=0x{t['color'][1:]}:"
                 f"fontsize={t['size']}:x=(w-text_w)*{t['x']}:y='(h-text_h)*{t['y']}+{rise}':"
                 f"{outline}:{box}{shadow}:alpha='{opacity}':enable='between(t,{start},{end})'[text{i}]")
    return f'text{i}'



def join_graph(shots, fps):
    labels=''.join(f'[cut{i}]' for i in shots)
    return list(shots.values())+[f'{labels}concat=n={len(shots)}:v=1:a=0,fps={fps},format=yuv420p[cutfilm]']
