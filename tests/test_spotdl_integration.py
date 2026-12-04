"""Keep LRC timing and atomic project imports covered without downloading media."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import backend
import spotify_assets
from project_manager import ProjectConflict, ProjectManager


class SpotdlIntegrationTests(unittest.TestCase):
    def test_download_publishes_from_staging_and_reuses_the_pair(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            track_id = '0123456789ABCDEFGHIJKL'
            url = f'https://open.spotify.com/track/{track_id}'

            def fake_spotdl(command, *, cwd, **kwargs):
                template = Path(command[command.index('--output') + 1])
                self.assertFalse(template.is_absolute())
                self.assertNotEqual(cwd, folder)
                staged = cwd / f'Test artist - Test track [{track_id}].mp3'
                staged.write_bytes(b'audio fixture')
                staged.with_suffix('.lrc').write_text('[00:01.00]測試歌詞', encoding='utf-8')

            with patch.dict(os.environ, {'RIDE_SPOTDL_LIBRARY': str(folder)}), \
                    patch.object(spotify_assets, 'spotdl_executable', return_value=folder / 'spotdl.exe'), \
                    patch.object(spotify_assets.subprocess, 'run', side_effect=fake_spotdl) as process:
                first = spotify_assets.download_track(url)
                second = spotify_assets.download_track(url)
                self.assertFalse(first['reused'])
                self.assertTrue(second['reused'])
                self.assertTrue(first['track']['has_lyrics'])
                self.assertEqual(first['track'], second['track'])
                self.assertEqual(len(list(folder.iterdir())), 2)
                process.assert_called_once()

    def test_local_pair_import_binds_cues_and_undoes_as_a_group(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            library = folder / 'music'
            library.mkdir()
            audio = library / '測試歌曲.mp3'
            audio.write_bytes(b'audio fixture')
            audio.with_suffix('.lrc').write_text(
                '[offset:+100]\n[00:01.10][00:05.10]測試甲\n'
                '[00:03.10]\n[00:06.10]<00:06.10>測試乙\n',
                encoding='utf-8-sig',
            )
            no_lyrics = library / '純音樂.mp3'
            no_lyrics.write_bytes(b'audio fixture')
            no_lyrics.with_suffix('.lrc').write_text('沒有時間戳', encoding='utf-8')
            manager = ProjectManager(folder / 'project')
            media = {'id': 'synthetic-music', 'path': str(audio), 'name': audio.name,
                     'type': 'audio', 'duration': 8, 'has_audio': True}
            with patch.dict(os.environ, {'RIDE_SPOTDL_LIBRARY': str(library)}), \
                    patch.object(backend, 'MANAGER', manager), \
                    patch.object(backend, 'PROJECT', backend.fresh()), \
                    patch.object(backend, 'probe', return_value=media) as probe:
                listing = {item['filename']: item['has_lyrics'] for item in spotify_assets.list_tracks()['tracks']}
                self.assertEqual(listing, {audio.name: True, no_lyrics.name: False})
                with self.assertRaises(ValueError):
                    spotify_assets.track_path('../outside.mp3')
                owner = {'project_id': manager.current_id, 'revision': manager.revision}
                request = {**owner, 'filename': audio.name, 'start': 2}
                with self.assertRaises(ProjectConflict):
                    backend.import_spotdl_track({**request, 'revision': -1})
                probe.assert_not_called()

                imported = backend.import_spotdl_track(request)
                self.assertEqual(imported['lyrics_count'], 3)
                project = imported['project']
                self.assertEqual(len(project['media']), 1)
                self.assertEqual([(cue['start'], cue['duration']) for cue in project['texts']],
                                 [(3, 2), (7, 1), (8, 2)])
                self.assertTrue(all(cue['binding']['clip_id'] == imported['clip_id'] for cue in project['texts']))
                self.assertEqual(len(manager.undo_stack), 1)
                with self.assertRaises(ProjectConflict):
                    backend.import_spotdl_track(request)
                undone = backend.action({'action': 'undo', 'project_id': manager.current_id,
                                         'revision': manager.revision})['project']
                self.assertEqual(undone['media'], [])
                self.assertEqual(undone['clips'], [])
                self.assertEqual(undone['texts'], [])


if __name__ == '__main__':
    unittest.main()
