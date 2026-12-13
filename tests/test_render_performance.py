"""Small motion export parity and scheduler checks."""
import os
import shutil
import subprocess
import unittest

import backend as b


class MotionRenderTest(unittest.TestCase):
    def test_static_and_changing_opacity(self):
        self.assertEqual(b.keyframe_alpha_filter([]), '')
        for keys in [[dict(time=0, opacity=.5)],
                     [dict(time=0, opacity=1), dict(time=1, opacity=0)]]:
            expression = b.keyframe_expr(keys, 'opacity', 'T')
            self.assertEqual(b.keyframe_alpha_filter(keys),
                f"format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='255*({expression})',")

    def test_opaque_frames_match_legacy_pixels(self):
        ffmpeg = os.environ.get('FFMPEG_PATH') or shutil.which('ffmpeg')
        if not ffmpeg:
            self.skipTest("FFmpeg unavailable")
        old = "format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='255*(1)'"
        new = b.keyframe_alpha_filter([dict(time=0, opacity=1), dict(time=1, opacity=1)]).rstrip(',')
        self.assertNotIn('geq', new)
        for source in ['testsrc=size=406x222', 'testsrc2=size=406x222',
                       'color=blue@0.3:size=406x222,format=rgba']:
            def pixels(effect):
                return subprocess.check_output([ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', source,
                    '-vf', effect, '-pix_fmt', 'rgba', '-frames:v', '2', '-f', 'rawvideo', '-'],timeout=15)
            with self.subTest(source=source):
                self.assertTrue(pixels(old) == pixels(new))

    def test_threads_only_for_small_multi_zoom_exports(self):
        animated = dict(keyframes=[dict(zoom=1), dict(zoom=1.3)])
        p = dict(width=720, height=1280, clips=[animated, animated])
        opts = dict(codec='h264_nvenc')
        self.assertEqual(b.motion_filter_args(p,opts,20), ['-filter_complex_threads','4'])
        for params, options, cores in [
                ({},{},8), ({},{},None), ({},dict(codec='h264'),20),
                ({},dict(gpu_processing=True),20), ({},dict(output_height=1920),20),
                (dict(width=1080,height=1920),{},20), (dict(clips=[animated,{}]),{},20)]:
            self.assertEqual(b.motion_filter_args({**p,**params},{**opts,**options},cores), [])
