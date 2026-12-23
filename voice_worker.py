"""Offline VoxCPM narration. Input is text on stdin, never browser-supplied paths."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import wave
import voice_library as library

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
LABEL = '舊版音色'


def profile(ident=None):
    if ident is None:
        ident=library.selected()
    if not ident or ident=='legacy':
        raise RuntimeError('請先建立並套用自己的音色。')
    try:
        return library.weights(ident)
    except (ValueError,KeyError,OSError,TypeError) as e:
        raise RuntimeError('音色資料無法讀取，請檢查設定。') from e


MAX_SCRIPT = 3000
MAX_TAKE = 150


def split_script(source):
    """Preserve characters exactly; prefer sentence ends and balanced takes."""
    if not isinstance(source, str) or not 1 <= len(source.strip()) <= MAX_SCRIPT or not any(c.isalnum() for c in source):
        raise ValueError(f'請輸入 1 至 {MAX_SCRIPT} 字的旁白。')
    source = source.strip()
    if len(source) <= MAX_TAKE:
        return [source]
    # Score boundaries globally so the last take is not just a few characters.
    import math
    size = len(source)
    target = size / math.ceil(size / 112)
    cost = [float('inf')] * (size+1)
    previous = [-1] * (size+1)
    cost[0] = 0
    for end in range(1,size+1):
        before = source[end-1]
        after = source[end:end+1]
        if end==size:
            penalty = 0
        elif after and after in '」』”’）)]。，！？；、：!?.,;:':
            penalty = 18
        elif before in '。！？!?\n' or (before in '」』”’' and end>1 and source[end-2] in '。！？!?'):
            penalty = 0
        elif before in '.,，、；;：:' and not (end>1 and source[end-2].isdigit() and after.isdigit()):
            penalty = 1 if before in '.；;' else 2
        elif before.isspace():
            penalty = 3
        elif before.isascii() and after.isascii() and (before.isalnum() or before in '.-/'):
            penalty = 25
        else:
            penalty = 8
        for start in range(max(0,end-MAX_TAKE),end):
            length=end-start
            if length<24 and start and end<size:
                continue
            value=cost[start]+penalty+((length-target)/42)**2+max(0,40-length)*.35+.55
            if value < cost[end]:
                cost[end]=value
                previous[end]=start
    chunks=[]
    while size:
        start=previous[size]
        segment=source[start:size]
        if start<0 or not any(ch.isalnum() for ch in segment):
            raise ValueError('文稿含有過長的空白或標點，請先縮短。')
        chunks.append(segment)
        size=start
    return chunks[::-1]


def report(output,index,total,phase):
    # Progress contains no script or recording paths.
    tmp=output.with_suffix('.writing')
    tmp.write_text(json.dumps(dict(part=index,parts=total,phase=phase)),encoding='ascii')
    try:
        tmp.replace(output.with_suffix('.progress'))
    except PermissionError:
        pass  # Windows reader may briefly hold the progress file open.


def join_takes(files,parts,output,rate):
    import numpy as np
    import soundfile as sf
    frame=max(1,rate//100)
    intervals=[]
    for f in files:
        a,sr=sf.read(f,dtype='float32')
        if sr!=rate or a.ndim!=1 or len(a)<frame:
            raise ValueError('語音片段格式不一致')
        # Measure active speech in 10 ms windows. Never remove internal pauses.
        rms=np.sqrt(np.mean(np.pad(a,(0,(-len(a))%frame)).reshape(-1,frame)**2,axis=1))
        active=np.flatnonzero(rms>0.0025)
        if not len(active):
            raise ValueError('沒有可用的語音')
        first=max(0,(int(active[0])-10)*frame)
        last=min(len(a),(int(active[-1])+15)*frame)
        intervals.append((first,last,float(np.percentile(rms[active],70))))
    middle=float(np.median([x[2] for x in intervals]))
    with sf.SoundFile(str(output),'w',samplerate=rate,channels=1,subtype='PCM_16') as dest:
        for i,(f,(a,b,level)) in enumerate(zip(files,intervals)):
            audio,_=sf.read(f,dtype='float32',start=a if i else 0,stop=b if i+1<len(files) else None)
            gain=min(10**.125,max(10**(-.125),middle/level),
                     .995/max(.001,float(np.max(np.abs(audio)))))
            audio*=gain
            n=min(len(audio)//2,int(rate*.006))
            fade=np.linspace(0,1,n,dtype='float32')
            if i:
                audio[:n]*=fade
            if i+1<len(files):
                audio[-n:]*=fade[::-1]
            dest.write(audio)
            if i+1<len(files):
                tail=parts[i].rstrip(' \t」』”’）')
                gap=.125 if tail.endswith(('。','？','！','?','!','.', '\n')) else .035
                dest.write(np.zeros(int(rate*gap),dtype='float32'))
                print('Boundary',i+1,round(dest.tell()/rate,3),flush=True)



def render_take(model_path, ckpt, prompt, text, output, *, model_options=None, inference=None, model=None):
    import numpy as np
    import soundfile as sf
    from voxcpm import VoxCPM
    from voxcpm.model.voxcpm import LoRAConfig
    lora = json.loads((ckpt / 'lora_config.json').read_text(encoding='utf-8'))['lora_config']
    options = {'load_denoiser': False, 'optimize': False}
    options.update(model_options or {})
    settings = {'cfg_value': 2.0, 'inference_timesteps': 10, 'max_len': 520, 'denoise': False, 'seed': 878}
    settings.update(inference or {})
    if model is None:
        model = VoxCPM.from_pretrained(
            hf_model_id=str(model_path), lora_config=LoRAConfig(**lora),
            lora_weights_path=str(ckpt), **options,
        )
    audio = model.generate(
        text=text, prompt_wav_path=prompt['audio'], prompt_text=prompt['text'], **settings,
    )
    if not np.isfinite(audio).all() or np.max(np.abs(audio), initial=0) < 0.01:
        raise ValueError('Generated narration is empty or invalid')
    rate = model.tts_model.sample_rate
    sf.write(str(output), audio, rate, subtype='PCM_16')
    print(f'Rendered {len(audio) / rate:.2f}s at {rate}Hz', flush=True)



    return model


def metric(ffmpeg, audio):
    check = subprocess.run([str(ffmpeg), '-nostdin', '-hide_banner', '-nostats', '-i', str(audio),
                            '-af', 'loudnorm=I=-22:TP=-5:LRA=9:print_format=json', '-f', 'null', 'NUL'],
                           capture_output=True, text=True, check=True)
    return json.loads(re.search(r'\{\s*"input_i".*?\}', check.stderr, re.S).group())


def numeric_filter(name, options):
    return f'{name}=' + ':'.join(f'{key}={value}' for key, value in options.items())


def master(preset, source, output, temp, *, trim_end=None, ffmpeg):
    settings = preset['postprocessing']
    filters = []
    if trim_end is not None:
        fade = settings['tail_fade_seconds']
        with wave.open(str(source), 'rb') as audio:
            duration = audio.getnframes() / audio.getframerate()
        if not fade < trim_end <= duration:
            raise ValueError('The trim must fall within the raw audio duration')
        filters += [f'atrim=end={trim_end:.6f}', f'afade=t=out:st={trim_end-fade:.6f}:d={fade}']
    ramp = settings['level_ramp']
    filters += [
        f'apad=pad_dur={settings["tail_pad_seconds"]}',
        f'highpass=f={settings["highpass_hz"]}',
        numeric_filter('afftdn', settings['spectral_denoise']),
        numeric_filter('agate', settings['noise_gate']),
        f"volume='pow(10,({ramp['gain_db']}*clip((t-{ramp['start_seconds']})/{ramp['duration_seconds']},0,1))/20)':eval=frame",
        numeric_filter('acompressor', settings['compressor']),
        f'atempo={settings["speed"]}',
    ]
    base = [str(ffmpeg), '-nostdin', '-hide_banner', '-nostats', '-n', '-loglevel', 'error']
    mixed = temp / 'mixed.wav'
    subprocess.run(base+['-i', str(source), '-af', ','.join(filters), '-c:a', 'pcm_f32le', str(mixed)], check=True)
    stats = metric(ffmpeg, mixed)
    limits = settings['loudness']
    gain = min(limits['target_lufs']-float(stats['input_i']),
               limits['true_peak_ceiling_dbtp']-float(stats['input_tp']), limits['max_gain_db'])
    if not -100 < gain < 100:
        raise ValueError('Unable to set the loudness of this audio')
    subprocess.run(base+['-i', str(mixed), '-af', f'volume={gain:.3f}dB',
                         '-c:a', settings['wav']['codec'], str(output)], check=True)
    with wave.open(str(output), 'rb') as audio:
        if audio.getframerate() != settings['wav']['sample_rate_hz'] or audio.getnchannels() != settings['wav']['channels']:
            raise ValueError('WAV format does not match the saved preset')
    return metric(ffmpeg, output)




def run():
    output, ffmpeg = map(Path,sys.argv[1:])
    text = sys.stdin.buffer.read().decode('utf-8')
    _, base, checkpoint, prompt, preset = profile(os.environ.get("RIDE_TAKE_PROFILE"))
    if output.exists() or not text.strip() or len(text)>MAX_SCRIPT:
        raise ValueError('請確認旁白文字與輸出位置')
    cache = Path(tempfile.gettempdir()) / 'ride-voice-preview'
    cache.mkdir(exist_ok=True)
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',
                      NUMBA_CACHE_DIR=str(cache/'numba'),TOKENIZERS_PARALLELISM='false')
    with tempfile.TemporaryDirectory(dir=cache) as directory:
        temp = Path(directory)
        raw = temp / 'raw.wav'
        parts=split_script(text)
        model=None
        samples=[]
        for i,part in enumerate(parts,1):
            report(output,i,len(parts),'synthesis')
            fn=raw if len(parts)==1 else temp/f'clip-{i}.wav'
            model=render_take(base,checkpoint,prompt,' '.join(part.strip().splitlines()),fn,
                        model_options={k:preset['model'][k] for k in ('load_denoiser','optimize')},
                        inference=preset['inference'],model=model)
            samples.append(fn)
        if len(parts)>1:
            report(output,len(parts),len(parts),'joining')
            join_takes(samples,parts,raw,model.tts_model.sample_rate)
        report(output,len(parts),len(parts),'mastering')

        stats = master(preset,raw,output,temp,ffmpeg=ffmpeg)
        print('Finished', stats['input_i'],stats['input_tp'],flush=True)


if __name__ == '__main__':
    run()
