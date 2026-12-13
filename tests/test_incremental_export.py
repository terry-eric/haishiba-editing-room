"""Regression checks. No hardware or private fixtures required."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import Mock

from incremental_export import changed, idr, remember, attempt, snapshot


class RangeTests(unittest.TestCase):
    def setUp(self):
        self.a = dict(base='fixed', fps=24, frames=960,
                      blocks={'t1':[3,4,'a'], 't2':[14,15,'b']})

    def test_add_drop_move_and_restyle(self):
        def span(blocks):
            return changed(self.a,dict(self.a,blocks=blocks))
        a,b = self.a['blocks'].values()
        self.assertEqual(span({'t2':b}), (72,97))
        self.assertEqual(span({'t1':a,'t2':b,'t3':[38,40,'c']}),(912,960))
        self.assertEqual(span({'t1':a,'t2':[34,36,'b']}),(336,865))
        self.assertEqual(span({'t1':[3,4,'new'],'t2':b}),(72,97))
        self.assertIsNone(span({'t2':b,'t1':a}))
        self.assertIsNone(changed(self.a,self.a))
        self.assertIsNone(changed(self.a,dict(self.a,base='different')))

    def test_reject_open_or_malformed_gop(self):
        self.assertTrue(idr(bytes([0,0,0,2,0x65,1])))
        self.assertFalse(idr(bytes([0,0,0,2,0x41,1])))
        with self.assertRaises(ValueError):
            idr(bytes([0,0,0,42,0x65,1]))

    def test_bad_output_is_not_reused(self):
        with TemporaryDirectory() as td:
            src=Path(td)/'old.mp4'
            src.write_bytes(b'first')
            index=Path(td)/'index.json'
            remember((index,self.a),src)
            src.write_bytes(b'other')
            old=json.loads(index.read_text())
            from export_video_reuse import stamp
            old['stamp']=stamp(src)  # Force the checksum check too.
            index.write_text(json.dumps(old))
            state={}
            new=dict(self.a,blocks={'t2':[14,15,'b']})
            self.assertFalse(attempt((index,new),None,None,None,None,None,None,None,None,state))
            self.assertEqual(state['partial_fallback'],'source_changed')

    def test_global_invalidation(self):
        with TemporaryDirectory() as td:
            f=Path(td)/'fixture'
            f.write_bytes(b'v')
            opts=dict(codec='h264_nvenc',container='mp4',duration=40,range_start=0)
            p=dict(name='p',fps=24,width=720,height=1280,texts=[])
            c=dict(id='a',media_id=1,start=0)
            media={1:dict(path=str(f),has_audio=True)}
            def get():
                return snapshot(td,p,opts,f,40,[c],media,{},[],td,Mock())
            before=get()[1]['base']
            c['volume']=.5
            self.assertNotEqual(get()[1]['base'],before)
            del c['volume']
            opts['bitrate_kbps']=3000
            self.assertNotEqual(get()[1]['base'],before)
            opts['range_start']=1
            self.assertIsNone(get())
            opts.update(range_start=0,codec='vp9')
            self.assertIsNone(get())


if __name__ == '__main__':
    unittest.main()
