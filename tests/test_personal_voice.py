"""Offline checks. No voice weights or project are needed."""
import io
import struct
import unittest
import wave
from types import SimpleNamespace
from unittest.mock import patch
import threading
import personal_voice as voice


class NarrationTests(unittest.TestCase):
    def test_keep_active_and_short_tail(self):
        for pause,expected in ((0,1),(.25,1.25),(1,1.35)):
            stream=io.BytesIO()
            with wave.open(stream,'wb') as f:
                f.setparams((1,2,44100,0,'NONE',''))
                f.writeframes(struct.pack('<h',1000)*44100+b'\0\0'*int(44100*pause))
            stream.seek(0)
            with wave.open(stream,'rb') as f:
                self.assertAlmostEqual(voice.suggested_end(f,1+pause),expected,places=2)

    def test_own_track_and_reuse(self):
        p={'media':[dict(id='n',voice_preset=voice.voice_worker.LABEL),dict(id='m')],
           'clips':[dict(media_id='n',start=0,track=3),dict(media_id='m',start=0,track=2)]}
        self.assertEqual(voice.choose_track(p,1,2,lambda c:1),3)
        self.assertEqual(voice.choose_track(p,.5,1.5,lambda c:1),4)

    def test_status_private_and_scoped(self):
        with patch.dict(voice._JOBS,{'id':dict(status='ready',project_id='one',path='local',text='private')},clear=True):
            self.assertRaises(ValueError,voice.status,'id','two')
            self.assertEqual(voice.status('id','one'),dict(status='ready',project_id='one',part=1,parts=1))

    def test_bad_requests_stop_before_generation(self):
        for text in (None,'','!','字'*3001):
            self.assertRaises(ValueError,voice.start,None,{'text':text})
        b=SimpleNamespace(LOCK=threading.RLock(),MANAGER=SimpleNamespace(check=lambda d:None))
        self.assertRaises(ValueError,voice.start,b,{'text':'測試'})
        with patch.dict(voice._JOBS,{'one':{'status':'running'}},clear=True):
            self.assertRaises(ValueError,voice.start,b,dict(text='測試',project_id='a',revision=3))

    def test_mismatched_or_missing_profile_is_unavailable(self):
        with patch.object(voice.library, "selected", return_value=""):
            self.assertFalse(voice.availability()['available'])
        with patch.object(voice.library, "selected", return_value="a"*32), patch.object(
                voice.library, "weights", side_effect=ValueError("mismatched weights")):
            self.assertFalse(voice.availability()['available'])

    def test_split_limits_and_boundaries(self):
        split=voice.voice_worker.split_script
        self.assertEqual(split('字'*150),['字'*150])
        for n in [151,250,301,3000]:
            text='錄'*n
            parts=split(text)
            self.assertEqual(''.join(parts),text)
            self.assertTrue(all(0<len(t)<=150 for t in parts))
        self.assertRaises(ValueError,split,'字'*3001)
        a='測試第一段語音，'*10+'結束。'
        b='第二段有 3.14 個項目。'*6
        self.assertEqual(split(a+b),[a,b])
        self.assertEqual(split(a+'\n'+b),[a+'\n',b])

    def test_progress_only_exposes_counts(self):
        import tempfile
        import json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as name:
            path=Path(name)/'one.wav'
            voice.voice_worker.report(path,2,3,'synthesis')
            job=dict(path=path,parts=3,status='running',project_id='one')
            state=voice._public(job)
            self.assertEqual((state['part'],state['parts']),(2,3))
            self.assertNotIn('path',state)


if __name__=='__main__':
    unittest.main()
