import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import av
import numpy as np

from font_styles import available_fonts, font_path
from text_animation import STATIC, append_animation, validate_animation


ROOT = Path(__file__).resolve().parents[1]
FPS = 20
FRAMES = 30


class TextEffectTests(unittest.TestCase):
    def test_legacy_parameters_keep_their_original_values(self):
        previous = dict(STATIC, from_scale=.5, to_scale=2.5, fade_start=.6)
        previous.pop('fade_in')
        previous.pop('motion_end')
        self.assertEqual(validate_animation(previous),
                         dict(previous, fade_in=0, motion_end=1))

    def test_rejects_unsorted_frames_invalid_reveal_and_nonfinite_values(self):
        cases = (
            dict(STATIC, keyframes=[{'at':0}, {'at':.5}, {'at':.5}, {'at':1}]),
            dict(STATIC, keyframes=[{'at':0}, {'at':1}], reveal='invalid'),
            dict(STATIC, keyframes=[{'at':0}, {'at':1, 'angle':float('nan')}]),
        )
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_animation(value)

    def test_every_catalog_effect_has_a_distinct_preview_and_export(self):
        node = shutil.which('node')
        ffmpeg = os.environ.get('FFMPEG_PATH') or shutil.which('ffmpeg')
        fonts = available_fonts()
        if not node or not ffmpeg or not fonts:
            self.skipTest('Requires Node.js, FFmpeg and a registered local font')
        script = """
            global.window = {};
            require('./frontend/text-effect-presets.js');
            require('./frontend/text-track.js');
            const effects = window.rideTextPresets.groups.flatMap(group => group.effects);
            const trajectory = animation => {
              const text = {x:.5,y:.5,start:0,duration:10,animation};
              return [0,1.3,2.4,3.2,4.3,5.2,6,7.2,8.4,9.6]
                .map(time => window.rideTextTrack.pose(text,time));
            };
            process.stdout.write(JSON.stringify(effects.map(effect => ({
              ...effect, trajectory:trajectory(effect.animation),
            }))));
        """
        effects = json.loads(subprocess.check_output([node, '-e', script], cwd=ROOT))
        self.assertGreaterEqual(len(effects), 30)
        self.assertEqual(len({effect['id'] for effect in effects}), len(effects))
        self.assertEqual(len({json.dumps(effect['trajectory']) for effect in effects}), len(effects))

        duration = FRAMES / FPS
        font = font_path(fonts[0]['id'])
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            graph = [f'color=c=black:s=320x180:r={FPS}:d={len(effects)*duration}[base]']
            label = 'base'
            for index, entry in enumerate(effects):
                anim = validate_animation(entry['animation'])
                text = {
                    'text':'TEXT', 'x':.46, 'y':.44, 'size':47, 'start':index*duration,
                    'duration':duration, 'color':'#ffffff', 'outline_width':0,
                    'outline_color':'#000000', 'box_color':'#000000', 'box_opacity':0,
                    'shadow_enabled':False, 'shadow_opacity':.6, 'shadow_blur':2,
                    'shadow_offset_x':2, 'shadow_offset_y':2, 'animation':anim,
                }
                label = append_animation(graph, label, text, index, folder, font, FPS, '', 6)
            script_path = folder/'filters.txt'
            script_path.write_text(';'.join(graph), encoding='utf-8')
            output = folder/'catalog.mp4'
            subprocess.run([
                ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-filter_complex_threads', '1',
                '-filter_complex_script', script_path.name, '-map', f'[{label}]', '-c:v', 'libx264',
                '-threads', '2', '-pix_fmt', 'yuv420p', output.name,
            ], cwd=folder, check=True, capture_output=True, timeout=90)
            samples = [[] for _ in effects]
            total = 0
            with av.open(str(output)) as container:
                for frame in container.decode(video=0):
                    total += 1
                    number = round(frame.time * FPS)
                    if number % FRAMES not in (3, 7, 12, 15, 19, 24, 27):
                        continue
                    gray = frame.to_ndarray(format='gray')
                    y, x = np.where(gray >= 28)
                    samples[number//FRAMES].append((
                        len(x), round(float(x.mean()), 2) if len(x) else 0,
                        round(float(y.mean()), 2) if len(y) else 0, int(gray.max())))
        self.assertEqual(total, FRAMES*len(effects))
        for effect, signature in zip(effects, samples):
            with self.subTest(effect=effect['id']):
                self.assertTrue(any(frame[0] > 40 for frame in signature))
                self.assertGreater(len(set(signature)), 1)
        self.assertEqual(len({tuple(signature) for signature in samples}), len(effects))


if __name__ == '__main__':
    unittest.main()
