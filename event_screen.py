"""Scan all requested videos, sequentially so other editor operations stay responsive."""
import time


def screen_project(call, ids, mode):
    project = call('project', {})
    owner = project['_project_id']
    videos = {m['id']: m for m in project['media'] if m['type'] == 'video'}
    unknown = set(ids) - set(videos)
    if unknown:
        raise ValueError('找不到影片素材：' + ', '.join(sorted(unknown)))
    summary = []
    for ident in dict.fromkeys(ids or videos):
        current = call('project', {}) if summary else project
        if current['_project_id'] != owner:
            raise ValueError('專案已切換，已停止篩選')
        job = call('events', {'action':'scan', 'media_id':ident, 'project_id':owner,
                              'revision':current['_revision']})
        while job.get('status') in ('queued','running'):
            job_id = job['job_id']
            time.sleep(1 if mode == 'cli' else 5)
            try:
                job = call('event-status', {'job_id':job_id})
            except Exception as exc:
                raise ValueError(f'事件工作 {job_id} 查詢失敗，可用 event-status 接續：{exc}') from exc
        if job.get('status') != 'completed':
            raise ValueError(f"{videos[ident]['name']}：{job.get('error','事件掃描未完成')}")
        events = call('events', {'action':'list','media_id':ident,'project_id':owner})['events']
        summary.append({'id':ident,'name':videos[ident]['name'],'events':events})
    return {'project_id':owner,'videos':summary}
