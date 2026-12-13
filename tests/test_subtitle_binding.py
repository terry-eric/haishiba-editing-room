import copy
import unittest

from subtitle_binding import (bind_text, clip_duration, remove_clip_bindings,
                              split_clip_bindings, subtitle_boundary_warnings,
                              sync_clip_bindings, unbind_text, validate_binding)


def clip(**changes):
    return {'id': 'a', 'media_id': 'm1', 'start': 10.0, 'in': 0.0, 'out': 10.0,
            'track': 0, 'speed': 1.0, 'playback_mode': 'normal', 'speed_curve': [], **changes}


def cue(**changes):
    return {'id': 't1', 'text': '字幕', 'start': 12.0, 'duration': 4.0, **changes}


class SubtitleBindingTests(unittest.TestCase):
    def test_moves_and_trim_preserve_original_source_and_restore(self):
        original = clip()
        text = bind_text(cue(), original)
        moved = clip(start=20, **{'in': 4, 'out': 8})
        changed = sync_clip_bindings([text], original, moved)[0]
        self.assertAlmostEqual(changed['start'], 20)
        self.assertAlmostEqual(changed['duration'], 2)
        self.assertEqual(changed['binding']['source_start'], 2)
        hidden = sync_clip_bindings([changed], moved, clip(start=20, **{'in': 7, 'out': 9}))[0]
        self.assertTrue(hidden['binding_hidden'])
        recovered = sync_clip_bindings([hidden], moved, clip(start=30))[0]
        self.assertFalse(recovered['binding_hidden'])
        self.assertAlmostEqual(recovered['start'], 32)
        self.assertAlmostEqual(recovered['duration'], 4)
        self.assertEqual(text['start'], 12)  # no input mutation

    def test_speed_and_reverse_remap_same_source(self):
        original = clip()
        text = bind_text(cue(), original)
        fast = clip(start=5, speed=2)
        changed = sync_clip_bindings([text], original, fast)[0]
        self.assertAlmostEqual(changed['start'], 6)
        self.assertAlmostEqual(changed['duration'], 2)
        reverse = clip(start=5, playback_mode='reverse')
        changed = sync_clip_bindings([text], original, reverse)[0]
        self.assertAlmostEqual(changed['start'], 9)
        self.assertAlmostEqual(changed['duration'], 4)

    def test_speed_curve_round_trip_and_retime(self):
        points = [{'time': 0, 'speed': .5}, {'time': 10, 'speed': 2}]
        ramp = clip(speed_curve=points)
        text = bind_text(cue(start=11, duration=2), ramp)
        same = sync_clip_bindings([text], ramp, ramp)[0]
        self.assertAlmostEqual(same['start'], 11, places=7)
        self.assertAlmostEqual(same['duration'], 2, places=7)
        linear = clip(start=3)
        out = sync_clip_bindings([text], ramp, linear)[0]
        self.assertAlmostEqual(out['start'], 3 + text['binding']['source_start'])
        self.assertAlmostEqual(out['duration'], text['binding']['source_end'] - text['binding']['source_start'])

    def test_split_crossing_caption_creates_two_bound_cues(self):
        old = clip()
        text = bind_text(cue(), old)
        left = clip(out=4)
        right = clip(id='b', start=14, **{'in': 4})
        result = split_clip_bindings([text], old, left, right, lambda: 't2')
        self.assertEqual([t['id'] for t in result], ['t1', 't2'])
        self.assertEqual([t['binding']['clip_id'] for t in result], ['a', 'b'])
        self.assertEqual([(t['start'], t['duration']) for t in result], [(12, 2), (14, 2)])
        shifted = sync_clip_bindings(result, right, {**right, 'start': 25})
        self.assertEqual((shifted[0]['start'], shifted[1]['start']), (12, 25))

    def test_reverse_split_rebinds_by_source(self):
        old = clip(playback_mode='reverse')
        text = bind_text(cue(), old)
        left = clip(playback_mode='reverse', **{'in': 6})
        right = clip(id='b', start=14, playback_mode='reverse', out=6)
        result = split_clip_bindings([text], old, left, right, lambda: 't2')
        self.assertEqual([(t['start'], t['duration']) for t in result], [(12, 2), (14, 2)])
        self.assertEqual([t['binding']['clip_id'] for t in result], ['a', 'b'])

    def test_split_preserves_a_previously_trimmed_cue_on_nearest_side(self):
        original = clip(out=10)
        text = bind_text(cue(start=17, duration=2), original)
        trimmed = clip(out=6)
        hidden = sync_clip_bindings([text], original, trimmed)[0]
        self.assertTrue(hidden['binding_hidden'])
        left = clip(out=3)
        right = clip(id='b', start=13, **{'in': 3, 'out': 6})
        split = split_clip_bindings([hidden], trimmed, left, right, lambda: 't2')
        self.assertEqual(split[0]['binding']['clip_id'], 'b')
        self.assertTrue(split[0]['binding_hidden'])
        restored = sync_clip_bindings(split, right, {**right, 'out': 10})[0]
        self.assertFalse(restored['binding_hidden'])
        self.assertEqual((restored['start'], restored['duration']), (17, 2))

    def test_freeze_tracks_relative_duration_and_mode_switch_is_guarded(self):
        old = clip(playback_mode='freeze', freeze_duration=6)
        text = bind_text(cue(start=11, duration=3), old)
        small = clip(start=20, playback_mode='freeze', freeze_duration=2)
        new = sync_clip_bindings([text], old, small)[0]
        self.assertEqual((new['start'], new['duration']), (21, 1))
        with self.assertRaisesRegex(ValueError, '解除綁定'):
            sync_clip_bindings([text], old, clip())

    def test_reject_crossing_binding_and_detach_hidden(self):
        with self.assertRaisesRegex(ValueError, '完整位於'):
            bind_text(cue(start=19, duration=3), clip())
        with self.assertRaisesRegex(ValueError, '已被裁出'):
            unbind_text({'binding_hidden': True})
        with self.assertRaises(ValueError):
            validate_binding({'clip_id': 'a', 'kind': 'source', 'source_start': 2, 'source_end': float('nan')})

    def test_delete_clip_removes_only_its_bound_captions(self):
        texts = [bind_text(cue(), clip()), cue(id='unbound')]
        self.assertEqual([t['id'] for t in remove_clip_bindings(texts, 'a')], ['unbound'])

    def test_cross_shot_warning_and_same_source_split(self):
        first = clip(start=0, out=5)
        second = clip(id='b', media_id='m2', start=5, out=5)
        p = {'clips': [first, second], 'media': [{'id': 'm1', 'type': 'video'}, {'id': 'm2', 'type': 'image'}],
             'texts': [cue(start=4, duration=2)]}
        warnings = subtitle_boundary_warnings(p)['warnings']
        self.assertEqual(len(warnings), 1)
        self.assertEqual((warnings[0]['text_id'], warnings[0]['next_clip_id'], warnings[0]['time']), ('t1', 'b', 5))
        p['clips'][1]['media_id'] = 'm1'
        self.assertEqual(subtitle_boundary_warnings(p)['warnings'], [])
        p['texts'][0]['binding_hidden'] = True
        p['clips'][1]['media_id'] = 'm2'
        self.assertEqual(subtitle_boundary_warnings(p)['warnings'], [])

    def test_cross_shot_warning_ignores_audio(self):
        p = {'clips': [clip(start=0, out=5), clip(id='b', media_id='voice', start=5, out=5)],
             'media': [{'id': 'm1', 'type': 'video'}, {'id': 'voice', 'type': 'audio'}],
             'texts': [cue(start=4, duration=2)]}
        self.assertEqual(subtitle_boundary_warnings(p)['warnings'], [])


if __name__ == '__main__':
    unittest.main()
