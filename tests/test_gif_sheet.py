import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import backend
import gif_frames
from project_manager import ProjectManager


class SheetGif(unittest.TestCase):
    def test_nine_cells_are_one_asset_and_replacement_preserves_timing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            atlas, replacement = root / '九格.png', root / '新姿勢.png'
            colors = ['red', 'green', 'green', 'blue', 'yellow', 'white', 'purple', 'orange', 'black']
            sheet = Image.new('RGB', (114, 114))
            for index, color in enumerate(colors):
                x, y = index % 3 * 38, index // 3 * 38
                sheet.paste(color, (x, y, x + 38, y + 38))
            sheet.save(atlas)
            Image.new('RGB', (30, 30), 'cyan').save(replacement)
            digest = hashlib.sha256(atlas.read_bytes()).digest()
            manager = ProjectManager(root / 'data')
            with patch.multiple(backend, PROJECT=backend.fresh(), DATA=manager.data, MANAGER=manager):
                source = backend.import_media(str(atlas))['media']
                other = backend.import_media(str(replacement))['media']
                delays = [100, 140, 120, 300, 150, 80, 100, 130, 200]
                request = {'action': 'create_gif_from_sheet', 'media_id': source['id'],
                           'columns': 3, 'rows': 3, 'durations_ms': delays, 'add_to_timeline': True}
                with self.assertRaises(backend.ProjectConflict):
                    backend.action({**request, 'revision': manager.revision - 1})
                result = backend.action(request)
                self.assertEqual(len(result['project']['media']), 3)
                self.assertEqual(len(result['project']['clips']), 1)
                path = Path(result['media']['path'])
                self.assertEqual(gif_frames.read_animation(path), (30, 30, delays))
                with Image.open(path) as image:
                    self.assertEqual(image.n_frames, 9)
                    for index, color in enumerate(colors):
                        image.seek(index)
                        self.assertEqual(image.convert('RGB').getpixel((15, 15)), Image.new('RGB', (1, 1), color).getpixel((0, 0)))
                self.assertEqual(hashlib.sha256(atlas.read_bytes()).digest(), digest)
                clip = result['project']['clips'][0]
                details = backend.gif_clip_details(clip['id'])
                frames = [{'index': index, 'duration_ms': delay} for index, delay in enumerate(delays)]
                frames[2]['image_id'] = other['id']
                edited = backend.action({'action': 'edit_gif', 'clip_id': clip['id'],
                                         'media_id': result['media']['id'], 'stamp': details['stamp'], 'frames': frames})
                self.assertEqual(backend.gif_clip_details(clip['id'])['delays'], delays)
                modified = backend.find(edited['project']['media'], edited['project']['clips'][0]['media_id'])
                with Image.open(modified['path']) as image:
                    image.seek(2)
                    self.assertEqual(image.convert('RGB').getpixel((15, 15)), (0, 255, 255))
                self.assertEqual(backend.action({'action': 'undo'})['project']['clips'][0], clip)

    def test_transparent_cells_keep_separate_exposures(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'transparent.gif'
            frames = [Image.new('RGBA', (12, 8)) for _ in range(2)]
            frames[0].paste('red', (2, 2, 4, 4))
            frames[1].paste('blue', (5, 4, 7, 6))
            gif_frames.write_gif(frames, [80, 100], path)
            with Image.open(path) as image:
                self.assertEqual(image.convert('RGBA').getpixel((2, 2)), (255, 0, 0, 255))
                image.seek(1)
                self.assertEqual(image.convert('RGBA').getpixel((2, 2))[3], 0)
                self.assertEqual(image.convert('RGBA').getpixel((5, 4)), (0, 0, 255, 255))
