import base64
from pathlib import Path
import json
import struct
import tempfile
import unittest
from unittest.mock import patch
import voice_studio as studio
import voice_library as lib
import voice_fit
import personal_voice as voice


class StudioTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base=Path(d.name)
        for p in [patch.object(lib,'STORE',self.base),patch.object(lib,'LEGACY',self.base/'none.json'),
                  patch.dict(studio.JOBS,{},clear=True),patch.dict(voice._JOBS,{},clear=True)]:
            p.start()
            self.addCleanup(p.stop)
        self.ident=studio.act(dict(op='new',name='測試聲音'))['id']
        self.pcm=base64.b64encode(struct.pack('<hh',-300,300)*44100).decode()

    def op(self,op,**kwargs):
        return studio.act(dict(op=op,id=self.ident,revision=lib.get(self.ident)['revision'],**kwargs))

    def record(self,**kwargs):
        return self.op('record',text='這是測試',pcm=self.pcm,reviewed=True,**kwargs)['profiles'][0]

    def test_review_retake_edit_and_delete(self):
        self.assertRaises(ValueError,self.op,'record',text='拒絕',pcm=self.pcm)
        self.assertRaises(ValueError,self.op,'record',text='靜音',pcm=base64.b64encode(bytes(88200)).decode(),reviewed=True)
        first=self.record()
        old=first['reference']
        second=self.record(replace=old)
        self.assertEqual(len(second['clips']),1)
        self.assertFalse(studio.clip_path(first,old).exists())
        self.assertNotEqual(second['reference'],old)
        clip=second['reference']
        self.op('edit',clip=clip,text='校對後文字')
        self.assertEqual(lib.get(self.ident)['clips'][0]['text'],'校對後文字')
        self.op('remove',clip=clip)
        self.assertFalse(lib.get(self.ident)['clips'])

    def test_profiles_are_separate_and_stale_requests_fail(self):
        p=self.record()
        other=studio.act(dict(op='new',name='另一個聲音'))['id']
        self.assertEqual(lib.get(other)['clips'],[])
        self.assertRaises(ValueError,studio.act,dict(op='remove',id=self.ident,revision=1,clip=p['reference']))
        self.assertRaises(ValueError,lib.folder,'../../outside')
        self.assertRaises(ValueError,self.op,'activate',previous='')
        self.assertEqual(lib.selected(),'')
        self.assertRaises(ValueError,self.op,'train',confirm=False)
        self.assertEqual(lib.get(self.ident)['clips'],p['clips'])

    def test_gpu_exclusion(self):
        self.record()
        voice._JOBS['busy']={'status':'running'}
        self.assertRaises(ValueError,self.op,'train',confirm=True)
        self.assertEqual(len(studio.JOBS),0)

    def test_validation_and_training_do_not_share_checkpoints(self):
        a,b=[voice_fit.configuration(self.base,self.base/'m.jsonl',self.base/name,n) for name,n in [('smoke',2),('train',200)]]
        self.assertNotEqual(a['save_path'],b['save_path'])
        self.assertEqual((a['num_iters'],b['num_iters']),(2,200))
        self.assertEqual(b['sample_rate'],44100)

    def test_wrong_model_cannot_be_activated(self):
        p=self.record()
        p['model']={'run':'4'*32,'lora_weights.safetensors':'fail','lora_config.json':'fail'}
        root=lib.folder(self.ident)/'runs'/p['model']['run']/'train'/'step_0000200'
        root.mkdir(parents=True)
        (root/'lora_config.json').write_text('{}')
        studio.modify(p)
        self.assertRaises(RuntimeError,self.op,'activate',previous='')
        self.assertEqual(lib.selected(),'')


if __name__=='__main__':
    unittest.main()
