"""Optional, user-initiated Windows setup. No recordings, project files or paths are sent."""
import os
import shutil
import time
import zipfile
import urllib.request
from http.client import HTTPException
import voice_library as lib

COMMIT='616d3d3e630a9c96c2853250eef91b0f39dcd5fa'


PYTHON_URL = "https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg"
PYTHON_SHA256 = "0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8"
TORCH_FILE = 'torch-2.8.0+cu128-cp312-cp312-win_amd64.whl'
TORCH_URL = 'https://download-r2.pytorch.org/whl/cu128/' + TORCH_FILE.replace('+', '%2B')
TORCH_BYTES = 3461384651
TORCH_SHA256 = '0ad925202387f4e7314302a1b4f8860fa824357f9b1466d7992bf276370ebcff'


def pip_executable(path):
    """Let pip unpack long torch headers without changing Windows policy."""
    absolute = os.path.abspath(path)
    if os.name != 'nt' or absolute.startswith('\\\\?\\'):
        return absolute
    if absolute.startswith('\\\\'):
        return '\\\\?\\UNC\\' + absolute[2:]
    return '\\\\?\\' + absolute


def torch_wheel(target, job):
    """Keep interrupted downloads local and never install an unchecked wheel."""
    dest = target / TORCH_FILE
    part = dest.with_suffix('.part')
    for attempt in range(4):
        for file in (dest, part):
            if not file.is_file():
                continue
            size = file.stat().st_size
            if size == TORCH_BYTES:
                job['phase'] = '驗證 GPU 套件'
                if lib.digest(file) == TORCH_SHA256:
                    if file == part:
                        part.replace(dest)
                    return dest
                file.unlink()
                raise RuntimeError('GPU 套件校驗失敗，已移除損壞的檔案。請重新安裝語音環境。')
            if size > TORCH_BYTES or file == dest:
                file.unlink()
        if attempt == 3:
            break
        offset = part.stat().st_size if part.is_file() else 0
        headers = {'Range': f'bytes={offset}-'} if offset else {}
        job['phase'] = '連線至 PyTorch' if not offset else '繼續下載 GPU 套件'
        try:
            with urllib.request.urlopen(urllib.request.Request(TORCH_URL, headers=headers), timeout=120) as r:
                if r.status == 200:
                    offset = 0
                elif r.status != 206 or not r.headers.get('Content-Range','').startswith(f'bytes {offset}-'):
                    raise OSError('Unexpected download range')
                with part.open('ab' if offset else 'wb') as out:
                    while offset < TORCH_BYTES:
                        block = r.read(min(1024 * 1024, TORCH_BYTES - offset))
                        if not block:
                            break
                        out.write(block)
                        offset += len(block)
                        job['phase'] = f'下載 GPU 套件 {offset * 100 // TORCH_BYTES}%（{offset / 1e9:.2f} / {TORCH_BYTES / 1e9:.2f} GB）'
        except (OSError, HTTPException) as exc:
            if getattr(exc,'errno',None) == 28:
                raise RuntimeError('磁碟空間不足，請清出空間後重試。') from exc
            time.sleep(2 ** attempt)
    raise RuntimeError('GPU 套件下載中斷。請確認 PyTorch 連線，再按安裝繼續下載。')


def interpreter(target, run):
    """Keep a full CPython next to the venv. The editor's embedded runtime lacks venv."""
    local = target / "python312"
    exe = local / "python.exe"
    if not exe.is_file():
        archive = run / "python.nupkg"
        try:
            with urllib.request.urlopen(PYTHON_URL, timeout=120) as response, archive.open("wb") as out:
                shutil.copyfileobj(response, out)
            if lib.digest(archive) != PYTHON_SHA256:
                raise RuntimeError("Python 下載檔驗證失敗，請重新安裝語音環境。")
            with zipfile.ZipFile(archive) as package:
                package.extractall(run, [f for f in package.namelist() if f.startswith("tools/")])
            (run / "tools").rename(local)
        except (OSError, zipfile.BadZipFile) as exc:
            raise RuntimeError("無法準備語音用 Python，請確認 NuGet 連線和磁碟空間後重試。") from exc
        finally:
            archive.unlink(missing_ok=True)
    return [str(exe)]


def install(job,run,worker):
    target=lib.STORE/'runtime'/'work'
    if shutil.disk_usage(run).free<20*1024**3:
        raise RuntimeError('請先預留 20 GB 磁碟空間。')
    if os.name!='nt' or not shutil.which('nvidia-smi'):
        raise RuntimeError('自動安裝適用於 Windows，請先安裝 NVIDIA 顯示卡驅動。')
    target.mkdir(parents=True,exist_ok=True)
    venv=target/'voxcpm-env'
    python=str(venv/'Scripts/python.exe')
    def step(args,filename,phase,timeout=5400):
        worker(job,args,run/(filename+'.log'),timeout,phase=phase)
    job['phase']='準備語音用 Python 3.12'
    step(interpreter(target,run)+['-I','-m','venv',str(venv)],'venv','建立獨立 Python 環境',300)
    pip=[pip_executable(python),'-I','-m','pip','--isolated','--disable-pip-version-check','install','--no-input','--no-cache-dir','--timeout','90']
    wheel = torch_wheel(target, job)
    step(pip+['--index-url','https://download.pytorch.org/whl/cu128',str(wheel),'torchaudio==2.8.0'],
         'cuda','安裝 GPU 執行套件')
    step([python,'-I','-c',"import torch; assert torch.cuda.is_available(),'CUDA unavailable'"],'device','檢查 GPU',120)
    # dill and numba ship scripts with relative RECORD entries. Extended paths
    # do not resolve their ../../Scripts components. Use normal paths here.
    step([python, *pip[1:], '--index-url','https://pypi.org/simple','--no-deps','--force-reinstall',
          'dill==0.3.8','numba==0.68.1'], 'scripts','安裝資料集及運算工具')
    step(pip+['--index-url','https://pypi.org/simple','transformers==4.57.6','datasets==3.6.0',
              'huggingface-hub==0.36.2','tensorboardX','soundfile','imageio-ffmpeg','pyyaml','librosa>=0.10.2','argbind',
              'scipy','safetensors','pydantic>=2','einops','tqdm','inflect','addict','simplejson','sortedcontainers',
              'numpy<2.3','matplotlib','numba','setuptools<81'],
         'packages','安裝語音及訓練套件')
    source=target/'VoxCPM'
    if not source.exists():
        job['phase']='下載 VoxCPM 程式'
        file=run/'voxcpm.zip'
        url='https://codeload.github.com/OpenBMB/VoxCPM/zip/'+COMMIT
        try:
            with urllib.request.urlopen(url,timeout=120) as response, file.open('wb') as out:
                shutil.copyfileobj(response,out)
            with zipfile.ZipFile(file) as archive:
                for entry in archive.infolist():
                    if not (run/entry.filename).resolve().is_relative_to(run.resolve()):
                        raise ValueError('Invalid archive')
                archive.extractall(run)
            (run/('VoxCPM-'+COMMIT)).rename(source)
        except (OSError,ValueError,zipfile.BadZipFile) as exc:
            raise RuntimeError('無法下載 VoxCPM，請確認 GitHub 連線再試。') from exc
    pkg=venv/'Lib/site-packages/ride-voice.pth'
    pkg.write_text('import sys; sys.path.insert(0, ascii_path)\n'.replace('ascii_path',ascii(str(source/'src'))),encoding='ascii')
    step([python,'-I','-c','import torch,torchaudio,voxcpm,argbind,tensorboardX,librosa,soundfile; from voxcpm.training.validate import validate_manifest; from voxcpm.training.data import load_audio_text_datasets'],
         'test','驗證語音套件',300)
    step([python,'-I','-c',"import sys,shutil,imageio_ffmpeg; shutil.copyfile(imageio_ffmpeg.get_ffmpeg_exe(),sys.argv[1])",str(target/'voice-ffmpeg.exe')],
         'ffmpeg','準備音訊工具',120)
    base=target/'models/VoxCPM1.5'
    step([python,'-I','-c',"import sys; from huggingface_hub import snapshot_download; snapshot_download(repo_id='openbmb/VoxCPM1.5',revision='21c5944939d8750786d45603a313ba4e382313a8',local_dir=sys.argv[1],allow_patterns=['*.json','*.safetensors','audiovae.pth','*.txt','LICENSE*'],max_workers=2)",str(base)],
         'model','下載 VoxCPM 1.5 基礎模型')
    lib.runtime()
    wheel.unlink(missing_ok=True)
