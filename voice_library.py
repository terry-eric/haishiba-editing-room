"""Per-install voice library. Paths and subprocess commands are never taken from the browser."""
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'
STORE=DATA/'voice-studio'
LEGACY=DATA/'voice-profile.json'


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):
            h.update(chunk)
    return h.hexdigest()


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def save(path,data):
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp=path.with_name(uuid.uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    os.replace(tmp,path)


def valid(value):
    if not isinstance(value,str) or not re.fullmatch('[a-f0-9]{32}',value):
        raise ValueError('無效的音色識別碼。')
    return value


def folder(ident):
    path=STORE/'profiles'/valid(ident)
    if not (path/'profile.json').is_file():
        raise ValueError('找不到這個音色。')
    return path


def get(ident):
    return read(folder(ident)/'profile.json')


def selected():
    f=STORE/'current.json'
    return read(f)['id'] if f.is_file() else ''


def runtime():
    homes=[STORE/'runtime',ROOT]
    for home in homes:
        work=home/'work'
        python=work/'voxcpm-env'/'Scripts'/'python.exe'
        base=work/'models'/'VoxCPM1.5'
        if python.is_file() and (work/'VoxCPM/scripts/train_voxcpm_finetune.py').is_file() and all(
                (base/f).is_file() for f in ('model.safetensors','audiovae.pth','config.json','tokenizer.json')):
            return home,python,base
    raise RuntimeError('請先安裝本機語音環境。')


def weights(ident):
    p=get(ident)
    if not p.get('model'):
        raise RuntimeError('這個音色尚未完成訓練。')
    model=p['model']
    root=folder(ident)/'runs'/valid(model['run'])
    checkpoint=root/'train'/'step_0000200'
    for f in ('lora_config.json','lora_weights.safetensors'):
        if digest(checkpoint/f)!=model[f]:
            raise RuntimeError('音色檔案已變更，已停止使用。')
    source=root/'reference.wav'
    if digest(source)!=model['reference']:
        raise RuntimeError('參考錄音已變更，請重新檢查。')
    _,python,base=runtime()
    prompt=dict(audio=str(source),text=model['text'])
    settings=dict(name=p['name'],model=dict(load_denoiser=False,optimize=False,adapter_step=200),
                  inference=dict(cfg_value=2.0,inference_timesteps=10,max_len=520,denoise=False,seed=878),
                  postprocessing=dict(speed=1.0,highpass_hz=65,spectral_denoise=dict(nr=12,nf=-60,gs=6),
                    noise_gate=dict(threshold=.005,ratio=2.5,range=.22,attack=7,release=100),
                    level_ramp=dict(start_seconds=12,duration_seconds=30,gain_db=0),
                    compressor=dict(threshold=.15,ratio=2,attack=12,release=125,knee=2.4,makeup=1),
                    loudness=dict(target_lufs=-21.9,true_peak_ceiling_dbtp=-5.25,max_gain_db=1.8),
                    tail_fade_seconds=.18,tail_pad_seconds=.2,
                    wav=dict(sample_rate_hz=44100,channels=1,codec='pcm_s16le')))
    return python,base,checkpoint,prompt,settings
