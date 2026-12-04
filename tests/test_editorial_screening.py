import unittest

from editorial_rank import decide
from editorial_service import EditorialScans, validate_metadata
from event_service import validate_media


class EditorialScreeningTests(unittest.TestCase):
    def test_static_scenery_produces_a_bounded_marker(self):
        samples = [[.2, .58, .21, 0., .13], [5., .58, .21, 0., .13]]
        score = [0.] + [.18] * 20
        score[1] = .301
        score[8] = .284
        rows = decide({'samples': samples, 'duration': 5.1}, [score, score])
        event, priority, tags, _ = rows[0]
        self.assertEqual(priority, '優先保留')
        self.assertIn('風景', tags)
        self.assertIn('開闊感', tags)
        self.assertNotIn('動作起勢候選', tags)
        self.assertLessEqual(0, event['start'])
        self.assertLessEqual(event['start'], event['time'])
        self.assertLessEqual(event['time'], event['end'])
        self.assertLessEqual(event['end'], 5.1)

    def test_refresh_preserves_manual_and_skipped_events(self):
        def event(ident, label, edited=False):
            return dict(id=ident, start=1., time=2., end=3., label=label, reason='', edited=edited)

        locked = 'ed-' + '1' * 24
        removed = 'ed-' + '2' * 24
        fresh = 'ed-' + '3' * 24
        info = dict(version=1, source='a'*64, profile='b'*64, status='備選', tags=['風景'], samples=5, max_gap=1.)
        media = dict(type='video', duration=4., events=[event('e2000','手動',True), event(locked,'已改',True)],
                     editorial={**info,'removed':[removed]}, screening={'tags':['原標籤'],'rating':5},
                     event_scan=dict(version=1, source='a'*64, semantic=True, count=2))
        marks = [event(locked,'新標籤'), event(removed,'曾略過'), event(fresh,'新事件')]
        result = {**media, **EditorialScans._merge(media, marks, info)}
        validate_media(result)
        self.assertEqual({row['label'] for row in result['events']}, {'手動','已改','新事件'})
        self.assertEqual(result['event_scan']['count'],3)
        self.assertEqual(result['screening'], {'tags':['原標籤'],'rating':5})

    def test_invalid_metadata_is_rejected_on_import(self):
        with self.assertRaises(ValueError):
            validate_metadata({'type':'video','duration':5,'editorial':{'version':1,'samples':999}})


if __name__ == '__main__':
    unittest.main()
