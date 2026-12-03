"""Local speed-ramp math and FFmpeg expressions.

Key points use source-relative seconds, with linear speed between points.
"""
from __future__ import annotations
import math
import subprocess
import wave
import numpy as np

def validate_curve(points, source_length):
    if not isinstance(points,list) or not 2<=len(points)<=16: raise ValueError('速度曲線需要 2–16 個控制點')
    if not 0 < source_length <= 30: raise ValueError('速度曲線每段來源最多 30 秒')
    result=[]
    for point in points:
        if not isinstance(point,dict):raise ValueError('速度曲線格式無效')
        try:t=float(point['time']);v=float(point['speed'])
        except (KeyError,TypeError,ValueError):raise ValueError('速度曲線時間或速度無效')
        if not 0<=t<=source_length or not .5<=v<=2:raise ValueError('曲線時間超出片段，或速度不在 0.5–2 倍')
        result.append({'time':t,'speed':v})
    if abs(result[0]['time'])>1e-6 or abs(result[-1]['time']-source_length)>1e-6:raise ValueError('速度曲線首尾點必須位於來源 0 秒與片段結束')
    if any(a['time']>=b['time'] for a,b in zip(result,result[1:])):raise ValueError('速度曲線時間必須遞增')
    return result

def integrated(a,b,span):
    k=(b-a)/span
    return span/a if abs(k)<1e-10 else math.log(b/a)/k

def duration(points):
    return sum(integrated(a['speed'],b['speed'],b['time']-a['time']) for a,b in zip(points,points[1:]))

def at_source(points,t):
    for a,b in zip(points,points[1:]):
        if t<=b['time']:
            f=(t-a['time'])/(b['time']-a['time']);return a['speed']+(b['speed']-a['speed'])*f
    return points[-1]['speed']

def pts_expr(points):
    """Map source PTS seconds to output PTS seconds via exact speed integral."""
    seg=[];elapsed=0
    for a,b in zip(points,points[1:]):
        length=b['time']-a['time'];k=(b['speed']-a['speed'])/length
        local=f'(T-{a["time"]:.10g})'
        v=f'({local}/{a["speed"]:.10g})' if abs(k)<1e-10 else f'(log(({a["speed"]:.10g}+({k:.10g})*{local})/{a["speed"]:.10g})/({k:.10g}))'
        seg.append((b['time'],f'({elapsed:.10g}+{v})'));elapsed+=integrated(a['speed'],b['speed'],length)
    expr=f'{elapsed:.10g}'
    for end,piece in reversed(seg):expr=f'if(lte(T,{end:.10g}),{piece},{expr})'
    return expr

def source_positions(points, timeline_times):
    """Invert the integral exactly for an array of timeline seconds."""
    result=np.empty_like(timeline_times,dtype=np.float64);elapsed=0.0
    for n,(a,b) in enumerate(zip(points,points[1:])):
        span=b['time']-a['time'];piece=integrated(a['speed'],b['speed'],span)
        mask=(timeline_times>=elapsed)&((timeline_times<elapsed+piece) if n<len(points)-2 else (timeline_times<=elapsed+piece))
        dt=timeline_times[mask]-elapsed;k=(b['speed']-a['speed'])/span
        local=dt*a['speed'] if abs(k)<1e-10 else a['speed']*np.expm1(k*dt)/k
        result[mask]=a['time']+np.clip(local,0,span);elapsed+=piece
    return result

def render_curve_audio(ffmpeg, source, start, source_length, points, output):
    """Render synchronised, pitch-changing audio at 48 kHz; all files stay local.

    Direct sample interpolation avoids the timing drift observed with dynamic
    atempo on silence. A 30 s input limit bounds process memory.
    """
    validated=validate_curve(points,source_length)
    args=[str(ffmpeg),'-hide_banner','-loglevel','error','-nostdin','-ss',str(start),'-t',str(source_length),'-i',str(source),'-vn','-ac','2','-ar','48000','-f','f32le','pipe:1']
    result=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise RuntimeError('速度曲線音訊解碼失敗：'+result.stderr.decode('utf8','replace')[-500:])
    samples=np.frombuffer(result.stdout,dtype='<f4')
    if samples.size%2:raise ValueError('速度曲線音訊資料無效')
    samples=samples.reshape(-1,2)
    count=round(duration(validated)*48000)
    times=np.arange(count,dtype=np.float64)/48000
    positions=source_positions(validated,times)*48000
    if len(samples)==0:
        data=np.zeros((count,2),dtype=np.float32)
    else:
        indexes=np.arange(len(samples),dtype=np.float64)
        data=np.column_stack([np.interp(positions,indexes,samples[:,ch],left=0,right=0) for ch in range(2)])
    pcm=np.round(np.clip(data,-1,1)*32767).astype('<i2')
    with wave.open(str(output),'wb') as w:
        w.setnchannels(2);w.setsampwidth(2);w.setframerate(48000);w.writeframes(pcm.tobytes())
    return output
