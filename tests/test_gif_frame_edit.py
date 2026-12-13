import hashlib
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import av
from PIL import Image

import backend
from project_manager import ProjectManager


class GifFrameEditing(unittest.TestCase):
    def test_import_preview_insert_hold_reopen_export_and_undo(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            size = (96, 64)
            source, still = root / 'rider.gif', root / 'pose.png'
            pictures = [Image.new('RGB', size, color) for color in ('red', 'lime', 'blue')]
            pictures[0].save(source, save_all=True, append_images=pictures[1:],
                             duration=[200, 220, 180], loop=0)
            Image.new('RGB', size, 'magenta').save(still)
            digest = hashlib.sha256(source.read_bytes()).digest()
            manager = ProjectManager(root / 'data')
            project = {**backend.fresh(), 'width': size[0], 'height': size[1], 'fps': 24}
            with patch.multiple(backend, DATA=manager.data, MANAGER=manager,
                                PROJECT=project, EXPORT={'status': 'idle', 'progress': 0}):
                result = backend.import_media_folder({'path': str(root)})
                self.assertEqual(result['imported'], 2)
                image, gif = sorted(result['project']['media'], key=lambda media: media['name'])
                self.assertEqual((gif['codec'], gif['duration']), ('gif', .6))
                first = backend.action({'action': 'add_clip', 'media_id': gif['id'], 'in': .1, 'out': .6})
                clip = first['project']['clips'][0]
                details = backend.gif_clip_details(clip['id'])
                self.assertEqual(details['delays'], [200, 220, 180])

                plan = [{'index': 0, 'duration_ms': 200}, {'index': 1, 'duration_ms': 262},
                        {'image_id': image['id'], 'duration_ms': 125}, {'index': 2, 'duration_ms': 180}]
                request = {'action': 'edit_gif', 'clip_id': clip['id'], 'media_id': gif['id'],
                           'stamp': details['stamp'], 'frames': plan}
                stale = {**request, 'revision': manager.revision - 1}
                with self.assertRaises(backend.ProjectConflict):
                    backend.action(stale)
                self.assertEqual(backend.view()['_revision'], first['project']['_revision'])
                updated = backend.action(request)['project']
                updated_clip = updated['clips'][0]
                self.assertEqual((updated_clip['id'], updated_clip['in'], updated_clip['out']), (clip['id'], .1, .767))
                self.assertEqual(backend.gif_clip_details(clip['id'])['delays'], [200, 262, 125, 180])
                media = backend.find(updated['media'], updated_clip['media_id'])
                with Image.open(media['path']) as edited:
                    edited.seek(2)
                    self.assertEqual(edited.convert('RGB').getpixel((48, 32)), (255, 0, 255))
                self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), digest)
                self.assertEqual(manager.load(manager.current_id)['clips'][0], updated_clip)

                output = root / 'gif-edit-export.mp4'
                backend.start_export(str(output), {})
                deadline = time.monotonic() + 20
                while backend.EXPORT['status'] == 'running' and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertEqual(backend.EXPORT['status'], 'completed', backend.EXPORT)
                with av.open(str(output)) as video:
                    pixels = [frame.to_image().getpixel((48, 32)) for frame in video.decode(video=0)]
                colors = [''.join(str(int(channel > 180)) for channel in pixel) for pixel in pixels]
                self.assertEqual(list(dict.fromkeys(colors)), ['100', '010', '101', '001'])

                restored = backend.action({'action': 'undo'})['project']
                self.assertEqual(restored['clips'][0], clip)
                reapplied = backend.action({'action': 'redo'})['project']
                self.assertEqual(reapplied['clips'][0], updated_clip)
