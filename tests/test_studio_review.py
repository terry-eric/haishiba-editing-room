"""Focused review regression tests. No writes to the user's active project."""
import copy
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from PIL import Image
import backend as b
import studio_tools as st
from project_manager import ProjectManager

class StudioReview(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        src=self.root/'f.png'
        Image.new('RGB',(128,72),'green').save(src)
        p=b.fresh()
        p.update(width=128,height=72,name='test')
        p['media'].append(b.probe(str(src)))
        ctx=patch.multiple(b,DATA=self.root,MANAGER=ProjectManager(self.root),PROJECT=p)
        ctx.start()
        self.addCleanup(ctx.stop)
        b.apply_edit({'action':'add_clip','media_id':p['media'][0]['id'],'out':2})
        self.id=p['clips'][0]['id']

    def guard(self):
        return dict(project_id=b.MANAGER.current_id,revision=b.MANAGER.revision)

    def test_tail_foley(self):
        p=copy.deepcopy(b.PROJECT)
        for key,n in [('music',.63),('wind',2)]:
            p['media'].append(dict(id=key,type='audio',path=__file__,name=key))
            p['clips'].append(dict(id=key,media_id=key,start=0,track=1,out=n,**{'in':0}))
        p['studio']={'music':'music'}
        self.assertTrue(any('1.37' in w for w in st.check(b,p)['warnings']))
        p['clips'][1]['out']=2
        self.assertFalse(any('提早' in w for w in st.check(b,p)['warnings']))

    def test_lock_atomic(self):
        b.action(dict(action='studio',op='shots',id=self.id,value={'status':'鎖定'},**self.guard()))
        before=copy.deepcopy(b.PROJECT)
        with self.assertRaisesRegex(ValueError,'鎖定'):
            b.action(dict(action='delete_clip',clip_id=self.id,**self.guard()))
        with self.assertRaisesRegex(ValueError,'鎖定'):
            b.batch_actions(dict(operations=[dict(action='settings',fps=15),dict(action='split',clip_id=self.id,at=1)],**self.guard()))
        self.assertEqual(before,b.PROJECT)
        b.action(dict(action='studio',op='shots',id=self.id,value={'status':'草稿'},**self.guard()))
        b.action(dict(action='delete_clip',clip_id=self.id,**self.guard()))
        self.assertFalse(b.PROJECT['clips'])

    def test_final_and_restore(self):
        b.action(dict(action='studio',op='final',**self.guard()))
        cp=b.checkpoint_action(dict(action='create',label='start',**self.guard()))['checkpoint']
        b.action(dict(action='update_clip',clip_id=self.id,changes={'start':2},**self.guard()))
        self.assertTrue(any('定稿' in w for w in st.check(b,b.PROJECT)['warnings']))
        b.action(dict(action='studio',op='restore',checkpoint=cp['id'],id=self.id,**self.guard()))
        self.assertEqual(b.PROJECT['clips'][0]['start'],0)
        self.assertFalse(any('定稿' in w for w in st.check(b,b.PROJECT)['warnings']))

    def test_bad_layers_rollback(self):
        before=copy.deepcopy(b.PROJECT)
        with self.assertRaises(ValueError):
            b.action(dict(action='studio',op='layers',items=[dict(action='add_text',text='a'),dict(action='update_clip',clip_id=self.id,changes={'keyframes':[{'time':0,'zoom':3}]})],**self.guard()))
        self.assertEqual(before,b.PROJECT)

    def test_quality_rotation_is_detached(self):
        with patch.object(b.new_features,'start_quality_check') as run:
            b.new_features.begin_quality_check(b,dict(delivery_rotation=90,**self.guard()))
            self.assertEqual(run.call_args[0][0]['output_rotation'],90)
        self.assertNotIn('output_rotation',b.PROJECT)

    def test_text_overlap(self):
        for i in range(2): b.apply_edit(dict(action='add_text',text='test',duration=1,size=14))
        self.assertTrue(any('重疊' in w for w in st.check(b,b.PROJECT)['warnings']))

    def test_guide_links(self):
        skill=b.ROOT/'skills/ride-editor'
        with ZipFile(b.ROOT/'frontend/ride-editor-skill.zip') as z:
            entry=(skill/'SKILL.md').read_text(encoding='utf8')
            self.assertEqual(z.read('ride-editor/SKILL.md').decode().splitlines(),entry.splitlines())
            refs=re.findall(r'\]\((references/[^)]+)\)',entry)
            self.assertEqual(len(refs),7)
            for name in refs:
                self.assertEqual(z.read('ride-editor/'+name).decode().splitlines(),(skill/name).read_text(encoding='utf8').splitlines())
