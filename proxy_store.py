"""Share preview encodes across projects by source version and output recipe."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import threading
from uuid import uuid4

import av


def identity(path):
    file = Path(path).resolve(strict=True)
    stat = file.stat()
    return os.path.normcase(str(file)), stat.st_ino, stat.st_size, stat.st_mtime_ns


def source_version(media):
    source = Path(media['path'])
    original = identity(source)
    for ext in ('.LRF', '.lrf'):
        sidecar = source.with_suffix(ext)
        if sidecar != source and sidecar.is_file():
            candidate = identity(sidecar)
            if candidate[3] >= original[3]:
                return original, candidate, media['duration']
    return original, None, media['duration']


def compatible_sidecar(path, duration):
    try:
        with av.open(path) as container:
            video = next((s for s in container.streams.video
                          if not s.disposition & av.stream.Disposition.attached_pic), None)
            return (video is not None and video.codec_context.name == 'h264' and
                    0 < max(video.codec_context.width, video.codec_context.height) <= 1280 and
                    container.duration is not None and abs(container.duration / av.time_base - duration) < 2)
    except (OSError, ValueError):
        return False


class Store:
    def __init__(self, folder, render):
        self.folder = Path(folder)
        self.render = render
        self.lock = threading.Lock()
        self.jobs = {}
        self.workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix='preview')

    def destination(self, version):
        digest = hashlib.sha256(json.dumps([1,version]).encode()).hexdigest()
        return self.folder / (digest + '.mp4')

    def _state(self, version):
        job = self.jobs.get(version)
        if job and (job['status'] != 'ready' or Path(job['path']).is_file()):
            return job.copy()
        dest = self.destination(version)
        if dest.is_file() and dest.stat().st_size:
            return {'status':'ready','path':str(dest)}
        return {'status':'idle'}

    def status(self, media):
        if media['type'] != 'video':
            return {'status':'ready','path':media['path']}
        try:
            version = source_version(media)
            with self.lock:
                return self._state(version)
        except OSError as exc:
            return {'status':'failed','error':str(exc)}

    def proxy(self, media, gpu_processing=False):
        if type(gpu_processing) is not bool:
            raise ValueError('GPU 預覽選項必須是 true 或 false')
        if media['type'] != 'video':
            return {'status':'ready'}
        version = source_version(media)
        with self.lock:
            state = self._state(version)
            if state['status'] in ('ready','running'):
                return {k:v for k,v in state.items() if k != 'path'}
            self.jobs[version] = {'status':'running'}
            try:
                self.workers.submit(self._prepare, dict(media), version, gpu_processing)
            except RuntimeError:
                self.jobs.pop(version, None)
                raise
        return {'status':'running'}

    def _prepare(self, media, version, gpu):
        temporary = None
        try:
            original, sidecar, duration = version
            if sidecar and compatible_sidecar(sidecar[0], duration):
                state = {'status':'ready','path':sidecar[0]}
            else:
                self.folder.mkdir(parents=True,exist_ok=True)
                dest = self.destination(version)
                temporary = self.folder / (uuid4().hex + '.tmp.mp4')
                engine = self.render(original[0], temporary, gpu)
                state = {'status':'ready','path':str(dest),'acceleration':engine}
            if source_version(media) != version:
                raise ValueError('素材已變更，請重新準備預覽')
            if temporary:
                os.replace(temporary,dest)
        except Exception as exc:
            state = {'status':'failed','error':str(exc)}
        finally:
            if temporary:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        with self.lock:
            self.jobs[version] = state
