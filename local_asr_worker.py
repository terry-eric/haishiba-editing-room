"""Private worker for local Chinese speech recognition; never downloads a model."""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path


def _number(value, default=None):
    try:
        value = float(value)
        return value if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


def collect_segments(segments, converter, offset=0):
    """Normalize source-relative timestamps and expose heuristic uncertainty.

    Probabilities are model scores, not guarantees. Unknown scores are marked
    for human review; segmentation and conversion can change word boundaries.
    """
    result = []
    for segment in segments:
        text = converter.convert(str(getattr(segment, 'text', '')).strip()).strip()
        start, end = _number(getattr(segment, 'start', None)), _number(getattr(segment, 'end', None))
        if not text or start is None or end is None or end <= start:
            continue
        avg = _number(getattr(segment, 'avg_logprob', None))
        no_speech = _number(getattr(segment, 'no_speech_prob', None))
        words = []
        for word in (getattr(segment, 'words', None) or []):
            probability = _number(getattr(word, 'probability', None))
            if probability is None or probability < .65:
                a = _number(getattr(word, 'start', None))
                b = _number(getattr(word, 'end', None))
                content = converter.convert(str(getattr(word, 'word', '')).strip()).strip()
                if content:
                    words.append({'text': content, 'start': round(offset + a, 3) if a is not None else None,
                                  'end': round(offset + b, 3) if b is not None else None,
                                  'probability': round(probability, 4) if probability is not None else None})
        reasons = []
        if avg is None or avg < -1.0: reasons.append('整句辨識信心較低')
        if no_speech is not None and no_speech > .6: reasons.append('可能混入非語音')
        if words: reasons.append('部分字詞信心較低')
        result.append({'start': round(offset + start, 3), 'end': round(offset + end, 3),
                       'text': text, 'needs_review': bool(reasons), 'review_reasons': reasons,
                       'uncertain_words': words,
                       'avg_logprob': round(avg, 4) if avg is not None else None,
                       'no_speech_prob': round(no_speech, 4) if no_speech is not None else None})
    return result


def main():
    if len(sys.argv) != 7:
        raise ValueError('語音辨識參數無效')
    wav, result_file, model, whisper_vendor, opencc_vendor, device = sys.argv[1:]
    # Each is a local absolute path validated by the parent; never use a model ID.
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    os.environ['DO_NOT_TRACK'] = '1'
    sys.path.insert(0, str(Path(whisper_vendor)))
    sys.path.insert(0, str(Path(opencc_vendor)))
    # Existing local CUDA runtime paths are optional; retaining handles keeps
    # Windows DLL search directories alive for the duration of inference.
    dll_handles = []
    if device == 'cuda' and hasattr(os, 'add_dll_directory'):
        cuda_dirs = [Path(whisper_vendor) / 'torch' / 'lib',
                     Path(whisper_vendor) / 'nvidia' / 'cublas' / 'bin',
                     Path(whisper_vendor) / 'nvidia' / 'cudnn' / 'bin']
        if runtime := os.environ.get('RIDE_LOCAL_ASR_CUDA_DLL_DIR'):
            cuda_dirs.insert(0, Path(runtime).expanduser())
        for folder in cuda_dirs:
            if folder.is_dir():
                dll_handles.append(os.add_dll_directory(str(folder)))
                os.environ['PATH'] = str(folder) + os.pathsep + os.environ.get('PATH', '')
    from faster_whisper import WhisperModel
    from opencc import OpenCC

    if device not in ('cpu', 'cuda'):
        raise ValueError('語音辨識裝置必須為 cpu 或 cuda')
    model = WhisperModel(model, device=device, compute_type='int8' if device == 'cpu' else 'float16',
                         local_files_only=True)
    segments, info = model.transcribe(wav, language='zh', beam_size=5, vad_filter=True,
                                      condition_on_previous_text=False, word_timestamps=True)
    payload = {'segments': collect_segments(segments, OpenCC('s2twp')),
               'language': str(getattr(info, 'language', 'zh')),
               'device': device,
               'notice': '辨識文字及低信心字詞僅供校對，沒有被標記也可能有錯。'}
    Path(result_file).write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # Keep source paths and recognized content out of subprocess logs.
        print(f'本機語音辨識失敗：{type(exc).__name__}', file=sys.stderr)
        raise SystemExit(1)
