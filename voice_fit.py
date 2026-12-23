"""Invoked only by the local voice studio. This process owns the GPU training job."""
from pathlib import Path
from contextlib import chdir
import json
import os
import runpy
import sys
import tempfile


def configuration(base, manifest, dest, steps):
    return dict(pretrained_path=base.as_posix(),train_manifest=manifest.as_posix(),
                val_manifest=None,sample_rate=44100,batch_size=1,grad_accum_steps=1,
                num_workers=0,num_iters=steps,log_interval=1 if steps==2 else 5,
                valid_interval=0,save_interval=min(steps,50),learning_rate=.0001,
                weight_decay=.01,warmup_steps=1 if steps==2 else 50,max_steps=steps,
                max_batch_tokens=8192,save_path=dest.as_posix(),tensorboard=(dest/'logs').as_posix(),
                lambdas={'loss/diff':1.0,'loss/stop':1.0},
                lora=dict(enable_lm=True,enable_dit=True,enable_proj=False,r=8,alpha=16,dropout=0.0))


def train(home, run, steps):
    if steps not in (2,200):
        raise ValueError('Invalid stage')
    scratch=Path(tempfile.gettempdir())/'ride-voice-fit'
    scratch.mkdir(exist_ok=True)
    # datasets uses its cache path twice in lock filenames. Use a relative
    # cache in a private temporary directory inside this worker process.
    os.environ.update(NUMBA_CACHE_DIR=str(scratch/'numba'),HF_DATASETS_CACHE='ds',
                      HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',
                      TOKENIZERS_PARALLELISM='false',WANDB_DISABLED='true')
    source=home/'work'/'VoxCPM'
    model=home/'work'/'models'/'VoxCPM1.5'
    manifest=run/'manifest.jsonl'
    trainer=source/'scripts'/'train_voxcpm_finetune.py'
    sys.path.insert(0,str(source/'src'))
    import torch
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA unavailable')
    from voxcpm.training.validate import validate_manifest
    result=validate_manifest(manifest_path=str(manifest),sample_rate=44100,max_samples=0,verbose=False)
    if not result.is_valid:
        raise RuntimeError('invalid voice manifest')
    dest=run/('smoke' if steps==2 else 'train')
    cfg=dest.with_suffix('.yaml')
    if dest.exists():
        raise RuntimeError('run already exists')
    cfg.write_text(json.dumps(configuration(model,manifest,dest,steps),ensure_ascii=False,indent=2),encoding='utf8')
    sys.argv=[str(trainer),'--config_path',str(cfg)]
    runpy.run_path(str(trainer),run_name='__main__')


if __name__=='__main__':
    home, run = (Path(arg).resolve() for arg in sys.argv[1:3])
    with tempfile.TemporaryDirectory(prefix='vf-', ignore_cleanup_errors=True) as workspace:
        with chdir(workspace):
            train(home, run, int(sys.argv[3]))
