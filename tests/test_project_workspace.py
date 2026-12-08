import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import project_workspace as workspace
from project_files import read_document


class ProjectWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.desktop = self.root/'Desktop'
        self.desktop.mkdir()
        self.app_folder = self.desktop/'灰柴剪輯室'
        self.data = self.root/'editor'
        self.data.mkdir()
        self.identity = 'a'*32
        self.used = self.root/'used.mp4'
        self.unused = self.root/'unused.mp4'
        self.cube = self.root/'grade.cube'
        for path in (self.used,self.unused,self.cube):
            path.write_bytes(path.name.encode())
        self.project = dict(name='山路', width=640,height=360,fps=30,texts=[],
                            clips=[{'media_id':'used','lut_path':str(self.cube)}],
                            global_grade={'lut_path':str(self.cube)},
                            media=[{'id':'used','path':str(self.used)},{'id':'unused','path':str(self.unused)}])
        desktop = patch.object(workspace,'default_project_directory',return_value=str(self.app_folder))
        desktop.start()
        self.addCleanup(desktop.stop)

    def test_desktop_bundle_contains_only_used_sources_and_moves_cleanly(self):
        self.assertFalse(self.app_folder.exists())
        pending = workspace.location(self.data,self.identity,self.project['name'])
        self.assertEqual(Path(pending['folder']),self.app_folder/'山路')
        self.assertFalse(self.app_folder.exists())
        result = workspace.save_bundle(self.data,self.identity,self.project)
        folder = Path(result['folder'])
        self.assertEqual(folder,self.app_folder/'山路')
        doc = json.loads(Path(result['document']).read_text(encoding='utf-8'))
        self.assertEqual(doc['version'],2)
        self.assertEqual([asset['id'] for asset in doc['project']['media']],['used'])
        self.assertTrue(doc['project']['media'][0]['path'].startswith('素材/'))
        self.assertEqual(result['copied_count'],2)
        self.assertEqual(workspace.save_bundle(self.data,self.identity,self.project)['copied_count'],0)
        destination = self.root/'Moved'
        shutil.move(str(folder),str(destination))
        imported = read_document(str(destination/workspace.DOCUMENT))
        self.assertEqual(Path(imported['media'][0]['path']).read_bytes(),self.used.read_bytes())
        self.assertEqual(Path(imported['global_grade']['lut_path']).read_bytes(),self.cube.read_bytes())
        self.assertEqual(self.project['media'][0]['path'],str(self.used))

    def test_distinct_projects_share_the_default_app_folder(self):
        workspace.configure(self.data,self.identity,self.project['name'],None)
        self.assertFalse(self.app_folder.exists())
        first = workspace.save_bundle(self.data,self.identity,self.project)
        second = workspace.save_bundle(self.data,'b'*32,dict(self.project,name='市區'))
        self.assertEqual({Path(first['folder']),Path(second['folder'])},
                         {self.app_folder/'山路',self.app_folder/'市區'})

    def test_custom_location_avoids_an_existing_same_name_directory(self):
        selected = self.root/'chosen'
        selected.mkdir()
        existing = selected/'山路'
        existing.mkdir()
        other = existing/workspace.DOCUMENT
        other.write_text('keep',encoding='utf-8')
        configured = workspace.configure(self.data,self.identity,self.project['name'],str(selected))
        self.assertEqual(configured['base'],str(selected))
        result = workspace.save_bundle(self.data,self.identity,self.project)
        self.assertEqual(Path(result['folder']),selected/'山路 (2)')
        self.assertEqual(other.read_text(encoding='utf-8'),'keep')

    def test_missing_asset_does_not_create_a_partial_project(self):
        self.used.unlink()
        with self.assertRaisesRegex(ValueError,'找不到時間軸用到的素材'):
            workspace.save_bundle(self.data,self.identity,self.project)
        self.assertEqual(list(self.desktop.iterdir()),[])

    def test_bundle_import_rejects_outside_references(self):
        path = self.desktop/workspace.DOCUMENT
        self.project['media'][0]['path'] = '素材/../../outside.mp4'
        path.write_text(json.dumps({'format':workspace.FORMAT,'version':2,'project':self.project}),
                        encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'路徑不合法'):
            read_document(str(path))
