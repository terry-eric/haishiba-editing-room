"""Load the local CLIP ONNX models. This module has no download or network path."""

from functools import lru_cache
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageOps

from editorial_concepts import CONCEPTS

MODEL_FILES = ('visual/model.onnx', 'textual/model.onnx', 'textual/tokenizer.json')
MEAN = np.array([.48145466, .4578275, .40821073], dtype=np.float32)
STDDEV = np.array([.26862954, .26130258, .27577711], dtype=np.float32)


def fingerprint(data_dir):
    root = Path(data_dir) / 'models' / 'editorial-clip'
    try:
        stats = [(path.stat().st_size, path.stat().st_mtime_ns) for path in (root / f for f in MODEL_FILES)]
    except OSError as exc:
        raise ValueError('缺少毛片篩選模型。請依 README 安裝本機 CLIP 模型。') from exc
    if any(size <= 0 for size, _ in stats):
        raise ValueError('毛片篩選模型檔案為空。')
    return sha256(repr(stats).encode('ascii')).hexdigest()


def _normalize(array):
    return array / np.maximum(1e-8, np.linalg.norm(array, axis=-1, keepdims=True))


def _tensor(image):
    fitted = ImageOps.contain(image.convert('RGB'), (224, 224), Image.Resampling.BICUBIC)
    width, height = 224 - fitted.width, 224 - fitted.height
    pixels = np.pad(np.asarray(fitted), ((height // 2, (height + 1) // 2),
                                          (width // 2, (width + 1) // 2), (0, 0)), mode='edge')
    return np.ascontiguousarray(((pixels.astype(np.float32) / 255 - MEAN) / STDDEV).transpose(2, 0, 1)[None])


class ClipModel:
    def __init__(self, vision, references):
        self.vision = vision
        self.references = references

    def embedding(self, image):
        return _normalize(self.vision.run(None, {'image': _tensor(image)})[0])[0]

    def scores(self, embedding):
        return (self.references @ embedding).tolist()


@lru_cache(maxsize=1)
def open_model(data_dir, profile):
    if fingerprint(data_dir) != profile:
        raise ValueError('毛片篩選模型已變更，請重試。')
    data = Path(data_dir)
    runtime = str(data / 'editorial-runtime')
    if Path(runtime).is_dir() and runtime not in sys.path:
        sys.path.append(runtime)
    try:
        import onnxruntime as ort
        from tokenizers import Tokenizer
    except ImportError as exc:
        raise ValueError('缺少毛片篩選的 Python 套件，請安裝 requirements-editorial.txt。') from exc
    try:
        gpu = 'CUDAExecutionProvider' in ort.get_available_providers()
        if gpu and find_spec('torch') is not None:
            try:
                import torch  # Load optional CUDA/cuDNN libraries before opening the ONNX session.
            except (ImportError, OSError):
                pass
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 4
        opts.inter_op_num_threads = 1
        root = data / 'models' / 'editorial-clip'
        providers = ['CUDAExecutionProvider', 'CPUExecutionProvider'] if gpu else ['CPUExecutionProvider']
        vision = ort.InferenceSession(str(root / MODEL_FILES[0]), sess_options=opts, providers=providers)
        textual = ort.InferenceSession(str(root / MODEL_FILES[1]), sess_options=opts, providers=['CPUExecutionProvider'])
        tok = Tokenizer.from_file(str(root / MODEL_FILES[2]))
        tok.enable_truncation(max_length=77)
        tok.enable_padding(length=77, pad_id=49407, pad_token='<|endoftext|>')
        references = []
        for prompts in CONCEPTS.values():
            embeddings = [textual.run(None, {'text': np.asarray(row.ids, dtype=np.int32)[None]})[0]
                          for row in tok.encode_batch(prompts)]
            references.append(_normalize(_normalize(np.vstack(embeddings)).mean(axis=0)))
        return ClipModel(vision, np.vstack(references))
    except Exception as exc:
        raise ValueError(f'本機 CLIP 模型無法載入：{exc}') from exc
