"""Regression coverage for project-scoped LUT provenance and legacy projects."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import backend
from lut_support import write_cube
from project_manager import ProjectConflict, ProjectManager


class LutSourceTests(unittest.TestCase):
    def test_sources_survive_save_and_import_and_follow_project_history(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            media_path = root / 'shot.mp4'
            media_path.touch()
            lut_path = root / 'look.cube'
            write_cube({'size': 2, 'data': [0] * 24}, lut_path)
            manager = ProjectManager(root / 'state')
            project = backend.fresh()
            project['media'] = [{'id': 'shot', 'name': 'Shot', 'path': str(media_path),
                                 'duration': 2, 'type': 'video', 'has_audio': False}]
            project['clips'] = [{'id': 'take', 'media_id': 'shot', 'lut_path': str(lut_path)}]
            project, _ = backend.validate_imported_project(project, rename_import=False)
            self.assertNotIn('lut_sources', project)

            with patch.object(backend, 'MANAGER', manager), patch.object(backend, 'PROJECT', project):
                def save(source, *, remove=False, revision=None):
                    return backend.action({'action': 'lut_source', 'source': source, 'remove': remove,
                                           'project_id': manager.current_id,
                                           'revision': manager.revision if revision is None else revision})['project']

                custom = {'kind': 'timeline', 'path': str(lut_path), 'name': 'Custom look', 'source': 'Original'}
                saved = save(custom)
                stale = saved['_revision']
                baked = {'kind': 'baked', 'media_ids': ['shot', 'shot'], 'name': 'Camera look',
                         'source_url': 'https://example.com/look', 'license': 'CC0'}
                saved = save(baked)
                self.assertEqual(saved['lut_sources'][1]['media_ids'], ['shot'])
                self.assertEqual(manager.load(manager.current_id)['lut_sources'], saved['lut_sources'])
                self.assertEqual(backend.validate_imported_project(saved)[0]['lut_sources'], saved['lut_sources'])
                with self.assertRaises(ProjectConflict):
                    save(custom, remove=True, revision=stale)
                with self.assertRaises(ValueError):
                    save({**custom, 'source_url': 'javascript:alert(1)'})
                self.assertEqual(backend.view()['lut_sources'], saved['lut_sources'])
                removed = save(custom, remove=True)
                self.assertEqual(len(removed['lut_sources']), 1)
                restored = backend.action({'action': 'undo'})['project']
                self.assertEqual(restored['lut_sources'], saved['lut_sources'])
