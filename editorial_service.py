"""Project-owned editorial scans. A completed batch is saved with one undo entry."""

from copy import deepcopy
import math
import re

EDITORIAL_ID = re.compile(r'ed-[0-9a-f]{24}')
STATUSES = ('優先保留', '備選', '待複看')


def is_editorial(ident):
    return bool(EDITORIAL_ID.fullmatch(ident))


def validate_metadata(media):
    value = media.get('editorial')
    if value is None:
        return
    if (not isinstance(value, dict) or type(value.get('version')) is not int or media['type'] != 'video'
            or value.get('status') not in STATUSES or type(value.get('samples')) is not int
            or not 1 <= value['samples'] <= 120 or type(value.get('max_gap')) not in (int, float)
            or not math.isfinite(value['max_gap']) or not 0 <= value['max_gap'] <= media['duration'] + .001):
        raise ValueError('毛片篩選資料無效。')
    for key in ('source', 'profile'):
        if not isinstance(value.get(key), str) or not re.fullmatch('[0-9a-f]{64}', value[key]):
            raise ValueError('毛片篩選來源識別無效。')
    tags = value.get('tags')
    if (not isinstance(tags, list) or len(tags) > 40 or any(not isinstance(tag, str) or not tag.strip()
            or len(tag) > 40 or any(ord(c) < 32 or ord(c) == 127 for c in tag) for tag in tags)):
        raise ValueError('毛片分類標籤無效。')
    removed = value.get('removed', [])
    if (not isinstance(removed, list) or len(removed) > 512
            or any(not isinstance(ident, str) or not is_editorial(ident) for ident in removed)):
        raise ValueError('略過的毛片標記無效。')


class ScanCancelled(Exception):
    pass


class EditorialScans:
    def __init__(self, events):
        self.events = events
        self.editor = events.editor
        self.active = {}

    def start(self, request):
        from editorial_model import fingerprint

        editor = self.editor
        owner = editor.MANAGER.current_id
        media_id, force = request.get('media_id'), request.get('force', False)
        if (media_id is not None and not isinstance(media_id, str)) or type(force) is not bool:
            raise ValueError('毛片掃描選項無效。')
        if owner in self.active:
            return self.active[owner].copy()
        if any(project_id == owner for project_id, _ in self.events.active):
            raise ValueError('此專案有事件分析正在執行。')
        media = [m for m in editor.PROJECT['media'] if m['type'] == 'video' and (media_id is None or m['id'] == media_id)]
        if not media:
            raise ValueError('此範圍沒有影片素材。')
        profile = fingerprint(editor.DATA)
        job = self.events._remember(owner, media_id, 'running')
        job.update(kind='editorial', total=len(media), finished=0, saved=0, skipped=0, failed=0, errors=[])
        self.active[owner] = job
        try:
            self.events.workers.submit(self._run, job, deepcopy(media), profile, force)
        except Exception:
            self.active.pop(owner, None)
            self.events.jobs.pop(job['job_id'], None)
            raise
        return job.copy()

    def cancel(self, request):
        job = self.active.get(self.editor.MANAGER.current_id)
        if not job or request.get('job_id') != job['job_id']:
            raise ValueError('找不到執行中的毛片篩選工作。')
        job['cancel_requested'] = True
        return job.copy()

    def _check(self, job):
        if job.get('cancel_requested') or self.editor.MANAGER.current_id != job['project_id']:
            raise ScanCancelled

    @staticmethod
    def _fail(job, media, exc):
        job['failed'] += 1
        if len(job['errors']) < 25:
            job['errors'] = [*job['errors'], {'name': media['name'], 'error': str(exc)[:240]}]

    def _run(self, job, snapshots, profile, force):
        from editorial_model import open_model
        from editorial_screen import VERSION, analyze
        from event_service import _change, source_key

        editor = self.editor
        planned = []
        model = None
        try:
            with editor.LOCK:
                self._check(job)
            for index, media in enumerate(snapshots):
                with editor.LOCK:
                    self._check(job)
                    job.update(current_name=media['name'], finished=index)

                def progress(done, total):
                    with editor.LOCK:
                        self._check(job)
                        value = 100 * (index + done / total) / len(snapshots)
                        job['progress'] = max(job['progress'], min(99, int(value)))

                try:
                    source = source_key(media)
                    old = media.get('editorial') or {}
                    if not force and all(old.get(k) == v for k, v in {'source': source, 'version': VERSION, 'profile': profile}.items()):
                        with editor.LOCK:
                            job['skipped'] += 1
                        continue
                except (OSError, ValueError) as exc:
                    with editor.LOCK:
                        self._fail(job, media, exc)
                    continue
                progress(0, 100)

                if model is None:
                    model = open_model(editor.DATA, profile)
                try:
                    marks, info = analyze(media, model, progress)
                    planned.append((media['id'], source, marks, {**info, 'source': source, 'profile': profile}))
                except ScanCancelled:
                    raise
                except Exception as exc:
                    with editor.LOCK:
                        self._fail(job, media, exc)
                finally:
                    with editor.LOCK:
                        job['finished'] = index + 1

            with editor.LOCK:
                self._check(job)
                by_id = {m['id']: m for m in editor.PROJECT['media']}
                changes = []
                for ident, source, marks, info in planned:
                    media = by_id.get(ident)
                    try:
                        if not media or source_key(media) != source:
                            raise ValueError('來源素材已變更，請重新篩選。')
                        changes.append((media, self._merge(media, marks, info)))
                    except (OSError, ValueError) as exc:
                        self._fail(job, media or {'name': ident}, exc)

                def commit():
                    for media, changes_for_media in changes:
                        media.update(changes_for_media)

                _change(editor, commit)
                job.update(status='completed' if changes or job['skipped'] else 'failed', progress=100,
                           finished=len(snapshots), saved=len(changes), current_name='')
                if job['status'] == 'failed':
                    job['error'] = job['errors'][0]['error'] if job['errors'] else '毛片篩選未完成。'
        except ScanCancelled:
            with editor.LOCK:
                job.update(status='cancelled', current_name='')
        except Exception as exc:
            with editor.LOCK:
                job.update(status='failed', error=str(exc)[:500], current_name='')
        finally:
            with editor.LOCK:
                self.active.pop(job['project_id'], None)

    @staticmethod
    def _merge(media, marks, info):
        from event_service import MAX_MARKERS, _event, sync_scan_count

        old = media.get('editorial') or {}
        same_source = old.get('source') == info['source']
        removed = set(old.get('removed', ())) if same_source else set()
        fresh = {row['id']: _event(row, media['duration']) for row in marks if row['id'] not in removed}
        for row in media.get('events', ()):
            if not is_editorial(row['id']) or (same_source and row.get('edited')):
                fresh[row['id']] = row
        if len(fresh) > MAX_MARKERS:
            raise ValueError('此素材的事件標記已達上限。')
        events = sorted(fresh.values(), key=lambda row: (row['time'], row['id']))
        result = {'editorial': {**info, 'removed': sorted(removed)}, 'events': events}
        if media.get('event_scan'):
            result['event_scan'] = sync_scan_count(media['event_scan'], events)
        return result
