"""Local synthetic fixtures for timeline and rendered pre-export checks."""
from __future__ import annotations
import tempfile
import time
import unittest
import wave
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import av
import numpy as np
from PIL import Image

import backend
from quality_check import scan_render, start_quality_check, quality_check_status, timeline_candidates


class QualityCheckTests(unittest.TestCase):
    def test_timeline_gaps_and_overlapping_text(self):
        p = {'fps': 10, 'duration': 4, 'media': [{'id': 'm', 'type': 'video'}],
             'clips': [{'id': 'c1', 'media_id': 'm', 'start': 0, 'in': 0, 'out': 1},
                       {'id': 'c2', 'media_id': 'm', 'start': 2, 'in': 0, 'out': 2}],
             'texts': [{'id': 't1', 'start': .5, 'duration': 1},
                       {'id': 't2', 'start': 1, 'duration': 1}]}
        events, truncated = timeline_candidates(p)
        self.assertFalse(truncated)
        self.assertEqual([(x['type'], x['start'], x['end']) for x in events],
                         [('video_gap', 1, 2), ('subtitle_overlap', 1, 1.5)])

    def test_black_and_brief_one_two_frame_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'synthetic.mp4'
            with av.open(str(path), 'w') as output:
                stream = output.add_stream('libx264', rate=10)
                stream.width = 96; stream.height = 64; stream.pix_fmt = 'yuv420p'
                for i in range(30):
                    val = 0 if i == 8 else (255 if i in (18, 19) else 120)
                    frame = av.VideoFrame.from_ndarray(np.full((64, 96, 3), val, np.uint8), format='rgb24')
                    for packet in stream.encode(frame): output.mux(packet)
                for packet in stream.encode(): output.mux(packet)
            events, metrics, truncated = scan_render(path, 3)
            self.assertFalse(truncated)
            self.assertEqual(metrics['decoded_frames'], 30)
            self.assertTrue(any(e['type'] == 'black_frame' and abs(e['start'] - .8) < .05 for e in events), events)
            self.assertTrue(any(e['type'] == 'brief_flash' and abs(e['start'] - .8) < .05 for e in events), events)
            self.assertTrue(any(e['type'] == 'brief_flash' and abs(e['start'] - 1.8) < .05 for e in events), events)

    def test_hidden_bound_caption_ignored_and_cross_shot_flagged(self):
        p = {'fps': 10, 'duration': 2, 'media': [{'id':'a','type':'video'}, {'id':'b','type':'video'}],
             'clips': [{'id':'c1','media_id':'a','track':0,'start':0,'in':0,'out':1},
                       {'id':'c2','media_id':'b','track':0,'start':1,'in':0,'out':1}],
             'texts': [{'id':'visible','start':.5,'duration':1},
                       {'id':'hidden','start':.8,'duration':5,'binding_hidden':True}]}
        events, truncated = timeline_candidates(p)
        self.assertFalse(truncated)
        self.assertEqual([e['type'] for e in events], ['subtitle_cross_shot'])
        self.assertEqual(events[0]['text_ids'], ['visible'])
        self.assertEqual(events[0]['time'], 1)

    def test_composite_preview_job_and_no_project_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'synthetic.png'
            Image.new('RGB', (128, 128), (150, 100, 30)).save(src)
            media = {'id': 'm', 'type': 'image', 'path': str(src), 'name': src.name,
                     'duration': 3600., 'width': 128, 'height': 128, 'has_audio': False}
            clip = {'id': 'c', 'media_id': 'm', 'in': 0, 'out': 1, 'start': 0, 'track': 0}
            backend.validate_clip(clip, media)
            p = {'name': 'synthetic', 'width': 128, 'height': 128, 'fps': 10,
                 'duration': 1, 'media': [media], 'clips': [clip], 'texts': []}
            old_status = backend.EXPORT.copy()
            job = start_quality_check(p, 'synthetic', 1)
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                state = quality_check_status(job['job_id'])
                if state['status'] != 'running': break
                time.sleep(.05)
            self.assertEqual(state['status'], 'completed', state)
            self.assertGreaterEqual(state['result']['metrics']['decoded_frames'], 9)
            self.assertFalse(state['result']['events'], state)
            self.assertEqual(backend.EXPORT, old_status)

    def test_frame_timestamp_gap_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'gap.mkv'
            with av.open(str(path), 'w') as output:
                stream = output.add_stream('libx264', rate=10)
                stream.width = 96; stream.height = 64; stream.pix_fmt = 'yuv420p'
                for pts in (0, 1, 2, 7, 8):
                    frame = av.VideoFrame.from_ndarray(np.full((64, 96, 3), 120, np.uint8), format='rgb24')
                    frame.pts = pts; frame.time_base = Fraction(1, 10)
                    for packet in stream.encode(frame): output.mux(packet)
                for packet in stream.encode(): output.mux(packet)
            events, _, _ = scan_render(path)
            self.assertTrue(any(e['type'] == 'video_interruption' for e in events), events)

    def test_compressed_export_limits_overlapping_audio_without_changing_pcm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'tone.wav'
            tone = (24000 * np.sin(2 * np.pi * 330 * np.arange(48000) / 48000)).astype('<i2')
            with wave.open(str(source), 'wb') as wav:
                wav.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
                wav.writeframes(tone.tobytes())
            media = backend.probe(str(source))
            clips = [{'id': str(i), 'media_id': media['id'], 'in': 0, 'out': 1,
                      'start': 0, 'track': i} for i in range(2)]
            p = {'width': 128, 'height': 96, 'fps': 10, 'media': [media], 'clips': clips, 'texts': []}
            peaks = []
            with patch.object(backend, 'DATA', root), patch.object(backend, 'EXPORT', {}):
                for name, request in (
                    ('protected.mp4', {}),
                    ('bypass.mp4', {'limit_audio_peak': False}),
                    ('float.mov', {'output_width': 128, 'output_height': 96}),
                ):
                    dest = root / name
                    opts = backend.resolve_export(str(dest), request, 1, backend.ffmpeg_path(), 128, 96)
                    backend.render(p, dest, opts)
                    self.assertEqual(backend.EXPORT.get('status'), 'completed', backend.EXPORT)
                    with av.open(str(dest)) as container:
                        peaks.append(max(float(np.abs(frame.to_ndarray()).max())
                                         for frame in container.decode(audio=0)))
            self.assertLess(peaks[0], .85, peaks)
            self.assertGreater(peaks[1], 1, peaks)
            self.assertGreater(peaks[2], 1, peaks)


if __name__ == '__main__': unittest.main()
