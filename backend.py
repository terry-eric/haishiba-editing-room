"""Local-only video editor API. Source media never leaves the computer."""
from __future__ import annotations
import copy
import json
import mimetypes
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote, parse_qs, urlencode

import av
import incremental_export
from export_video_reuse import picture_key, previous_picture, remember_picture, stream_copy_command
from PIL import Image
import gif_frames
import studio_tools as studio
import personal_voice
import voice_studio
import master_grade
from lut_support import load_cube, preset_list, stage_export_lut
from font_styles import available_fonts, default_font, font_path, used_font_ids
from text_shadow import SHADOW_FIELDS, create_shadow
from text_animation import append_animation, validate_animation
from bundled_catalog import catalog, sound_path
import ride_templates
import ride_connection
import transition_assets
from motion_tools import dissolve_links, validated_keyframes, keyframe_expr
from speed_curve import validate_curve, duration as curve_duration, pts_expr as curve_pts_expr, render_curve_audio
from project_manager import ProjectManager, ProjectConflict
from project_files import read_document, write_document, pick_document
import project_workspace
from media_library import collect_folder, set_screening, screening, media_details, extract_frame, thumbnail_status
from subtitles import read_srt, write_srt
import editor_new_features as new_features
import public_assets as public_library
import spotify_assets
from subtitle_binding import (bind_text, unbind_text, validate_binding, rebase_clip_bindings,
                              sync_clip_bindings, split_clip_bindings,
                              remove_clip_bindings, subtitle_boundary_warnings)
from audio_features import validate_audio_options, processing_filters, waveform_status, start_separation, separation_status
from gpu_acceleration import cuda_available
from preview_acceleration import render_proxy
from event_service import Events, validate_media as validate_event_media
from analysis_jobs import start_analysis, start_continuous_analysis, analysis_status, source_fingerprint, validate_saved_analysis
from quality_check import quality_preview_path, scan_export_audio
from review_checkpoints import create_checkpoint, list_checkpoints, read_checkpoint, compare_checkpoint, delete_checkpoint
from lut_sources import update_lut_source, validate_lut_sources
from export_options import (capabilities as export_capabilities, resolve_export,
                            output_args as export_output_args, default_export_directory,
                            default_export_filename, pick_export_directory, assert_local_path,
                            project_output_size, render_canvas_size, rotated_frame_size, validate_output_rotation)

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
DATA.mkdir(exist_ok=True)
PROJECT_FILE = DATA / 'project.json'
LOCK = threading.RLock()
EDITOR_INSTANCE = uuid.uuid4().hex
EXPORT = {'status': 'idle', 'progress': 0}
TEXT_STYLE_FIELDS = (
    'font_id', 'size', 'color', 'opacity', 'x', 'y',
    'outline_width', 'outline_color', 'box_color', 'box_opacity', *SHADOW_FIELDS,
)

def fresh():
    return {'name': '我的影片', 'width': 720, 'height': 1280, 'fps': 30,
            'media': [], 'clips': [], 'texts': [], 'beat_markers': []}

MANAGER = ProjectManager(DATA)
if MANAGER.path_for(MANAGER.current_id).exists():
    PROJECT = MANAGER.load(MANAGER.current_id)
else:
    PROJECT = fresh()

def uid(): return uuid.uuid4().hex[:12]
def num(value, low, high, label):
    try: x = float(value)
    except (ValueError, TypeError): raise ValueError(f'{label} 必須是數字')
    if not low <= x <= high: raise ValueError(f'{label} 超出範圍')
    return x

def validate_beat_markers(raw):
    if not isinstance(raw, list) or len(raw) > 2000:
        raise ValueError('拍點須為最多 2000 個時間的清單')
    times = []
    for item in raw:
        if type(item) not in (int, float):
            raise ValueError('拍點必須是秒數')
        times.append(round(num(item, 0, 86400, '拍點時間'), 3))
    return sorted(set(times))

def save():
    MANAGER.save(PROJECT)

def clip_duration(c):
    if c.get('playback_mode')=='freeze': return c.get('freeze_duration',2)
    if c.get('speed_curve'): return curve_duration(c['speed_curve'])
    return (c['out'] - c['in']) / c.get('speed', 1)

def duration(p):
    return max([0.0] + [c['start'] + clip_duration(c) for c in p['clips']] +
               [t['start'] + t['duration'] for t in p['texts'] if not t.get('binding_hidden')])

def view():
    p = copy.deepcopy(PROJECT)
    p['duration'] = round(duration(p), 3)
    p['_subtitle_warnings'] = subtitle_boundary_warnings(p)
    p['_editor_instance'] = EDITOR_INSTANCE
    p.update(MANAGER.view_meta())
    return p

def project_sync_view(params):
    # Called under LOCK. A browser that already has this exact version does
    # not need another deep copy, subtitle scan, or full JSON response.
    meta = dict(MANAGER.view_meta(), _editor_instance=EDITOR_INSTANCE)
    if all(params.get(query) == [str(meta[field])] for query, field in (
            ('if_project', '_project_id'), ('if_revision', '_revision'),
            ('if_instance', '_editor_instance'))):
        return dict(meta, _unchanged=True)
    return view()


def probe(path):
    path = Path(path).expanduser()
    if path.suffix.lower() in gif_frames.SUFFIXES:
        path = gif_frames.local_file(path)
        width, height, delays = gif_frames.read_animation(path)
        return {'id': uid(), 'path': str(path), 'name': path.name, 'type': 'video',
                'codec': 'gif' if path.suffix.lower() == '.gif' else 'apng', 'duration': sum(delays) / 1000,
                'width': width, 'height': height, 'has_audio': False}
    path = path.resolve(strict=True)
    if not path.is_file(): raise ValueError('請選擇本機檔案')
    extension = path.suffix.lower()
    if extension in {'.png', '.jpg', '.jpeg', '.webp'}:
        with Image.open(path) as im: width, height = im.size
        return {'id':uid(),'path':str(path),'name':path.name,'type':'image', 'duration':3600.0,'width':width,'height':height,'has_audio':False}
    with av.open(str(path)) as container:
        video = next((s for s in container.streams if s.type == 'video' and not (s.disposition & av.stream.Disposition.attached_pic)), None)
        audio = next((s for s in container.streams if s.type == 'audio'), None)
        if not video and not audio: raise ValueError('不支援此媒體檔案')
        secs = float(container.duration / av.time_base) if container.duration else 0
        if secs <= 0:
            stream = video or audio
            secs = float(stream.duration * stream.time_base) if stream.duration else 0
        if secs <= 0: raise ValueError('無法辨識媒體時長')
        return {'id':uid(), 'path':str(path), 'name':path.name, 'type':'video' if video else 'audio', 'codec':video.codec_context.name if video else audio.codec_context.name,
                'duration':round(secs, 3), 'width':video.codec_context.width if video else 0,
                'height':video.codec_context.height if video else 0, 'has_audio':bool(audio)}

def find(items, item_id):
    for item in items:
        if item['id'] == item_id: return item
    raise ValueError('找不到指定項目')

def import_media(path, request=None, *, display_name=None):
    global PROJECT
    if not isinstance(path, str) or not path.strip(): raise ValueError('請提供媒體路徑')
    media = probe(path)
    # Collect the same optional date metadata as folder imports. Keep a valid
    # single-file import usable even when that optional information is unavailable.
    try: media.update(media_details(media))
    except (OSError, ValueError, OverflowError): pass
    if display_name:
        media['name'] = display_name
    with LOCK:
        MANAGER.check(request or {})
        prior = next((m for m in PROJECT['media'] if os.path.normcase(m['path']) == os.path.normcase(media['path'])), None)
        if prior: return {'project':view(),'media':copy.deepcopy(prior)}
        backup = copy.deepcopy(PROJECT)
        try:
            PROJECT['media'].append(media); save(); MANAGER.record(backup, PROJECT)
        except Exception:
            PROJECT = backup
            raise
        return {'project':view(), 'media':copy.deepcopy(media)}


def import_transition_layer(file, name, request):
    global PROJECT
    media = probe(str(file))
    with LOCK:
        MANAGER.check(request)
        start = float(request['place_at'])
        if not math.isfinite(start) or start < 0:
            raise ValueError('播放頭位置無效')
        end = start + media['duration']
        visual_ids = {m['id'] for m in PROJECT['media'] if m['type'] != 'audio'}
        tracks = [c['track'] for c in PROJECT['clips'] if c['media_id'] in visual_ids
                  and c['start'] < end and c['start'] + clip_duration(c) > start]
        track = max(tracks, default=-1) + 1
        if track > 9:
            raise ValueError('此處沒有可用的上層影像軌')
        media['name'] = name
        clip = dict(id=uid(), media_id=media['id'], start=start, track=track, volume=0)
        clip.update({'in':0, 'out':media['duration']})
        validate_clip(clip, media)
        backup = copy.deepcopy(PROJECT)
        history = MANAGER.capture()
        try:
            PROJECT['media'].append(media)
            PROJECT['clips'].append(clip)
            studio.protect(backup,PROJECT)
            MANAGER.record(backup, PROJECT)
            save()
            studio.record(sys.modules[__name__],backup,'轉場','API')
        except Exception:
            PROJECT = backup
            MANAGER.restore(history)
            raise
        return {'project':view(), 'media':copy.deepcopy(media), 'clip':copy.deepcopy(clip)}


def create_transition_asset(request):
    with LOCK:
        if not isinstance(request.get('project_id'), str) or type(request.get('revision')) is not int:
            raise ValueError('請先讀取目前的專案版本')
        MANAGER.check(request)
        project = view()
    preset = transition_assets.BY_KEY.get(request.get('key'))
    if preset is None:
        raise ValueError('找不到轉場')
    if request.get('component') is True:
        file, name = transition_assets.component(preset)
        return import_media(str(file), request, display_name=name)
    file, name = transition_assets.create(ffmpeg_path(), project, request, DATA/'transition-assets')
    try:
        if request.get('place_at') is not None:
            return import_transition_layer(file, '轉場 · ' + name, request)
        return import_media(str(file), request, display_name='轉場 · ' + name)
    except BaseException:
        file.unlink(missing_ok=True)
        raise


def import_public_asset(request):
    """Download one selected public asset locally and attach its attribution metadata."""
    global PROJECT
    with LOCK:
        if not isinstance(request.get('project_id'),str) or type(request.get('revision')) is not int:
            raise ValueError('請提供目前專案與版本')
        MANAGER.check(request)
        owner={'project_id':MANAGER.current_id,'revision':MANAGER.revision}
    result=public_library.download(request.get('page_id'),DATA/'public-assets')
    asset=result['asset']
    media=probe(asset['path'])
    try: media.update(media_details(media))
    except (OSError,ValueError,OverflowError): pass
    fields=('title','creator','source_page','license','license_url','credit','attribution_required','license_review_required','notice')
    media['public_source']={'provider':'Wikimedia Commons',**{k:asset.get(k) for k in fields}}
    with LOCK:
        try: MANAGER.check(owner)
        except ProjectConflict as exc:
            raise ProjectConflict('專案已變更；公開素材已下載至本機，但未加入專案。請重新選擇。') from exc
        backup=copy.deepcopy(PROJECT); history=MANAGER.capture()
        try:
            PROJECT['media'].append(media); save(); MANAGER.record(backup,PROJECT)
        except Exception:
            PROJECT=backup; MANAGER.restore(history); raise
        return {'project':view(),'asset':copy.deepcopy(media)}


def import_spotdl_track(request):
    """Add a local music file and optional bound lyrics as one project edit."""
    global PROJECT
    on_timeline = request.get('add_to_timeline', True)
    if type(on_timeline) is not bool:
        raise ValueError('匯入方式無效')
    with LOCK:
        if not isinstance(request.get('project_id'), str) or type(request.get('revision')) is not int:
            raise ValueError('請提供目前專案與版本')
        MANAGER.check(request)

    path = spotify_assets.track_path(request.get('filename'))
    media = probe(str(path))
    if media['type'] != 'audio':
        raise ValueError('選取的檔案不是音樂')
    lines = spotify_assets.read_lrc(path.with_suffix('.lrc')) if on_timeline else []

    with LOCK:
        MANAGER.check(request)
        previous = next((item for item in PROJECT['media']
                         if os.path.normcase(item['path']) == os.path.normcase(media['path'])), None)
        media = previous or media
        clip = None
        lyrics = []
        if on_timeline:
            clip = {'id': uid(), 'media_id': media['id'], 'start': request.get('start', 0),
                    'in': 0, 'out': media['duration'], 'track': 1, 'volume': 1}
            validate_clip(clip, media)
            for i, (start, text) in enumerate(lines):
                end = lines[i + 1][0] if i + 1 < len(lines) else start + 4
                end = min(end, clip['out'])
                if not text or end - start < .05 - 1e-9:
                    continue
                cue = {'id': uid(), 'text': text, 'start': clip['start'] + start,
                       'duration': max(.05, end - start), 'y': .85, 'text_role': 'caption'}
                validate_text(cue)
                lyrics.append(bind_text(cue, clip))
        if not previous or clip:
            backup, history = copy.deepcopy(PROJECT), MANAGER.capture()
            try:
                if not previous:
                    PROJECT['media'].append(media)
                if clip:
                    PROJECT['clips'].append(clip)
                    PROJECT['texts'].extend(lyrics)
                save()
                MANAGER.record(backup, PROJECT)
            except Exception:
                PROJECT = backup
                MANAGER.restore(history)
                raise
        return {'project': view(), 'media_id': media['id'],
                'clip_id': clip['id'] if clip else None, 'lyrics_count': len(lyrics)}


def import_media_folder(request):
    """Read a folder outside the lock, then import its media as one undoable edit."""
    global PROJECT
    with LOCK:
        MANAGER.check(request)
        current = {'project_id': MANAGER.current_id, 'revision': MANAGER.revision}
        known = [m['path'] for m in PROJECT['media']]
    batch = collect_folder(request.get('path'), probe, known)
    with LOCK:
        MANAGER.check(current)
        backup = copy.deepcopy(PROJECT)
        try:
            PROJECT['media'].extend(batch['media'])
            if batch['media']:
                save()
                MANAGER.record(backup, PROJECT)
        except Exception:
            PROJECT = backup
            raise
        return {'project': view(), 'imported': len(batch['media']),
                'examined': batch['examined'], 'skipped': batch['skipped'],
                'errors': batch['errors']}


def screen_media(request):
    """Store the user's or agent's screening annotations as an undoable edit."""
    global PROJECT
    with LOCK:
        MANAGER.check(request)
        item = find(PROJECT['media'], request.get('media_id'))
        backup = copy.deepcopy(PROJECT)
        try:
            set_screening(item, request.get('changes'))
            save()
            MANAGER.record(backup, PROJECT)
        except Exception:
            PROJECT = backup
            raise
        return {'project': view(), 'media': copy.deepcopy(item)}

def begin_media_analysis(request):
    with LOCK:
        MANAGER.check(request)
        item = copy.deepcopy(find(PROJECT['media'], request.get('media_id')))
        project_id = MANAGER.current_id
    return start_analysis(item, project_id, ffmpeg_path(), DATA,
                          include_descriptions=request.get('include_descriptions', False))

def begin_continuous_analysis(request):
    with LOCK:
        MANAGER.check(request)
        item = copy.deepcopy(find(PROJECT['media'], request.get('media_id')))
        project_id = MANAGER.current_id
    return start_continuous_analysis(item, project_id, ffmpeg_path(),
                                     request.get('start'), request.get('end'),
                                     request.get('sample_fps', 8), request.get('spatial_scope', 'full'))

def save_media_analysis(request):
    global PROJECT
    with LOCK:
        MANAGER.check(request)
        job = analysis_status(request.get('job_id'))
        if job.get('status') != 'completed': raise ValueError('分析尚未完成')
        if job.get('project_id') != MANAGER.current_id or job.get('media_id') != request.get('media_id'):
            raise ProjectConflict('分析工作屬於不同專案或素材')
        item = find(PROJECT['media'], request.get('media_id'))
        result = validate_saved_analysis(job['result'], item)
        if source_fingerprint(item) != result.get('source_fingerprint'):
            raise ProjectConflict('素材已變更，請重新分析')
        backup = copy.deepcopy(PROJECT)
        try:
            item['analysis'] = result
            save()
            MANAGER.record(backup, PROJECT)
        except Exception:
            PROJECT = backup
            raise
        return {'project': view(), 'media': copy.deepcopy(item)}

def manage_projects(request):
    global PROJECT
    with LOCK:
        MANAGER.check(request)
        # Ensure even a previously empty legacy project is retained on a switch.
        save()
        PROJECT = MANAGER.switch(request, PROJECT, fresh)
        return {'project':view()}

def checkpoint_action(request):
    """Create, compare or restore a same-project checkpoint with strict revision guards."""
    global PROJECT
    if not isinstance(request.get('project_id'), str) or type(request.get('revision')) is not int:
        raise ValueError('檢查點操作需要目前專案識別碼與版本')
    with LOCK:
        MANAGER.check(request)
        project_id = MANAGER.current_id
        action_name = request.get('action')
        if action_name == 'create':
            checkpoint = create_checkpoint(DATA, project_id, PROJECT, request.get('label', '檢查點'))
            return {'checkpoint': checkpoint}
        if action_name == 'compare':
            changes = compare_checkpoint(DATA, project_id, request.get('checkpoint_id'), PROJECT)
            return {'checkpoint': changes['checkpoint'], 'changes': changes}
        if action_name == 'delete':
            return {'checkpoint': delete_checkpoint(DATA, project_id, request.get('checkpoint_id'))}
        if action_name == 'restore':
            snapshot = read_checkpoint(DATA, project_id, request.get('checkpoint_id'))
            restored, missing = validate_imported_project(snapshot['project'], rename_import=False)
            backup, history = copy.deepcopy(PROJECT), MANAGER.capture()
            try:
                studio.protect(backup,restored)
                PROJECT = restored
                save()
                MANAGER.record(backup, PROJECT)
                studio.record(sys.modules[__name__],backup,'還原檢查點','版本')
            except Exception:
                PROJECT = backup
                MANAGER.restore(history)
                raise
            return {'project': view(), 'missing_media': missing}
        raise ValueError('不支援的檢查點操作')

def subtitles(request):
    """Import all SRT cues as one undoable operation, or export a snapshot."""
    global PROJECT
    kind = request.get('action')
    if kind == 'export':
        with LOCK:
            MANAGER.check(request)
            texts = copy.deepcopy([t for t in PROJECT['texts'] if not t.get('binding_hidden')])
        return write_srt(request.get('path'), texts)
    if kind != 'import':
        raise ValueError('不支援的字幕操作')
    with LOCK:
        MANAGER.check(request)
        current = {'project_id':MANAGER.current_id, 'revision':MANAGER.revision}
    # Reading a potentially large file must not hold the project lock; recheck
    # the version afterwards so a project switch cannot misdirect an import.
    parsed = read_srt(request.get('path'))
    with LOCK:
        MANAGER.check(current)
        additions = []
        for cue in parsed['cues']:
            item = dict(cue, id=uid(), text_role='caption')
            validate_text(item)
            additions.append(item)
        # Report newly introduced cross-overlaps without counting pre-existing
        # overlaps or changing any cue. Limit the output for large timelines.
        import heapq
        events = [(t['start'], t['start'] + t['duration'], 0, i, t['id'])
                  for i, t in enumerate(PROJECT['texts']) if not t.get('binding_hidden')]
        events += [(t['start'], t['start'] + t['duration'], 1, i, t['id'])
                   for i, t in enumerate(additions)]
        events.sort(key=lambda e: (e[0], e[2], e[3]))
        active = ({}, {})
        ends = []
        cross_overlaps = []
        cross_truncated = False
        for start, end, kind, index, ident in events:
            while ends and ends[0][0] <= start + 1e-9:
                _, old_kind, old_index = heapq.heappop(ends)
                active[old_kind].pop(old_index, None)
            for other_index, other_id in active[1-kind].items():
                if len(cross_overlaps) == 10000:
                    cross_truncated = True
                    break
                if kind == 1:
                    cross_overlaps.append({'imported_index': index + 1, 'existing_id': other_id})
                else:
                    cross_overlaps.append({'imported_index': other_index + 1, 'existing_id': ident})
            if cross_truncated:
                break
            active[kind][index] = ident
            heapq.heappush(ends, (end, kind, index))
        cross_overlaps.sort(key=lambda pair: (pair['imported_index'], pair['existing_id']))
        backup = copy.deepcopy(PROJECT)
        try:
            PROJECT['texts'].extend(additions)
            save()
            MANAGER.record(backup, PROJECT)
        except Exception:
            PROJECT = backup
            raise
        return {'project':view(), 'count':len(additions),
                'overlaps':parsed['overlaps'], 'overlap_scope':'imported_cues',
                'existing_overlaps':cross_overlaps, 'existing_overlaps_truncated':cross_truncated}

def validate_clip(c, m):
    c['start'] = num(c.get('start', 0), 0, 86400, '開始時間')
    c['in'] = num(c.get('in', 0), 0, m['duration'], '入點')
    c['out'] = num(c.get('out', m['duration']), 0, m['duration'], '出點')
    if c['out'] - c['in'] < .05: raise ValueError('片段長度需至少 0.05 秒')
    c['track'] = int(num(c.get('track', 0), 0, 9, '軌道'))
    c['rotation'] = int(num(c.get('rotation', 0), 0, 270, '旋轉'))
    if c['rotation'] not in (0,90,180,270): raise ValueError('旋轉角度需為 0、90、180 或 270')
    c['reframe_x'] = num(c.get('reframe_x', 0), -.5, .5, '畫面水平位移')
    c['reframe_y'] = num(c.get('reframe_y', 0), -.5, .5, '畫面垂直位移')
    if m['type'] == 'audio' and (c['reframe_x'] or c['reframe_y']): raise ValueError('音訊片段不能調整畫面位置')
    c['volume'] = num(c.get('volume', 1), 0, 2, '音量')
    c['speed'] = num(c.get('speed', 1), .25, 4, '播放速度')
    c['playback_mode']=c.get('playback_mode','normal')
    if c['playback_mode'] not in ('normal','reverse','freeze'): raise ValueError('播放模式無效')
    if c['playback_mode']=='freeze' and m['type']!='video': raise ValueError('定格只支援影片片段')
    if c['playback_mode']=='reverse' and m['type']=='image': raise ValueError('圖片不能倒放')
    if c['playback_mode']=='reverse' and c['out']-c['in']>30: raise ValueError('倒放片段來源長度上限 30 秒，請先分割')
    c['freeze_duration']=num(c.get('freeze_duration',2),.1,60,'定格長度')
    curve=c.get('speed_curve',[])
    if not isinstance(curve,list):raise ValueError('速度曲線格式無效')
    if curve:
        if m['type']=='image' or c['playback_mode']!='normal':raise ValueError('速度曲線只支援正常播放的影片或音訊')
        c['speed_curve']=validate_curve(curve,c['out']-c['in'])
    else:c['speed_curve']=[]
    if clip_duration(c) < .05: raise ValueError('調整後片段長度需至少 0.05 秒')
    c['brightness'] = num(c.get('brightness', 0), -1, 1, '亮度')
    c['contrast'] = num(c.get('contrast', 1), 0, 3, '對比')
    c['saturation'] = num(c.get('saturation', 1), 0, 3, '飽和度')
    for prefix in ('audio', 'video'):
        for direction in ('in', 'out'):
            key = f'{prefix}_fade_{direction}'
            c[key] = num(c.get(key, 0), 0, clip_duration(c), '淡入淡出時間')
        if c[f'{prefix}_fade_in'] + c[f'{prefix}_fade_out'] > clip_duration(c) + 1e-9:
            raise ValueError('淡入與淡出時間總和不可超過片段長度')
    if m['type'] == 'audio' and (c['video_fade_in'] or c['video_fade_out']):
        raise ValueError('音訊片段不能使用畫面淡入淡出')
    c['transition_in'] = num(c.get('transition_in',0),0,clip_duration(c),'交叉溶接時間')
    if m['type']=='audio' and c['transition_in']:
        raise ValueError('交叉溶接只能套用於畫面片段')
    c['keyframes']=validated_keyframes(c.get('keyframes',[]),clip_duration(c))
    if c['keyframes'] and m['type']=='audio': raise ValueError('畫面關鍵影格不能套用於音訊')
    lut_path = c.get('lut_path', '')
    if not isinstance(lut_path, str): raise ValueError('LUT 路徑無效')
    if lut_path:
        if m['type'] == 'audio': raise ValueError('音訊片段不能使用 LUT')
        load_cube(lut_path)
        lut_path = str(Path(lut_path).expanduser().resolve())
    c['lut_path'] = lut_path
    c['lut_intensity'] = num(c.get('lut_intensity', 1), 0, 1, 'LUT 強度')
    validate_audio_options(c, m)

def validate_text(t):
    if 'animation' in t:
        animation = validate_animation(t['animation'])
        if animation is None:
            del t['animation']
        else:
            t['animation'] = animation
    if 'text_role' in t and t['text_role'] not in ('caption', 'overlay'):
        raise ValueError('文字類型須為字幕或畫面文字')
    if not isinstance(t.get('text'), str) or not t['text'].strip() or len(t['text']) > 500: raise ValueError('文字需介於 1 到 500 字')
    t['start'] = num(t.get('start',0),0,86400,'開始時間')
    t['duration'] = num(t.get('duration',3),.05,3600,'文字長度')
    t['x'] = num(t.get('x',.5),0,1,'水平位置')
    t['y'] = num(t.get('y',.1),0,1,'垂直位置')
    t['size'] = int(num(t.get('size',48),8,300,'文字大小'))
    if 'opacity' in t:
        t['opacity'] = num(t['opacity'], 0, 1, '文字圖層不透明度')
    if not re.fullmatch(r'#[0-9a-fA-F]{6}',t.get('color','#ffffff')): raise ValueError('顏色需為 #RRGGBB')
    t.setdefault('color','#ffffff')
    t.setdefault('font_id',default_font())
    font_path(t['font_id'])
    t['outline_width'] = int(num(t.get('outline_width',2),0,20,'描邊寬度'))
    t['box_opacity'] = num(t.get('box_opacity',0),0,1,'背景不透明度')
    for key in ('outline_color','box_color'):
        t.setdefault(key,'#000000')
        if not isinstance(t[key],str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',t[key]):
            raise ValueError('顏色需為 #RRGGBB')
    t.setdefault('shadow_enabled', False)
    if type(t['shadow_enabled']) is not bool: raise ValueError('陰影開關必須為 true 或 false')
    t.setdefault('shadow_color', '#000000')
    if not isinstance(t['shadow_color'], str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', t['shadow_color']):
        raise ValueError('陰影顏色需為 #RRGGBB')
    t['shadow_opacity'] = num(t.get('shadow_opacity', .6), 0, 1, '陰影不透明度')
    t['shadow_blur'] = num(t.get('shadow_blur', 2), 0, 20, '陰影柔化')
    t['shadow_offset_x'] = num(t.get('shadow_offset_x', 2), -30, 30, '陰影水平位移')
    t['shadow_offset_y'] = num(t.get('shadow_offset_y', 2), -30, 30, '陰影垂直位移')
    layers=t.get('shadow_layers',1)
    if type(layers) is not int or layers not in (1,2):
        raise ValueError('陰影層數必須為 1 或 2')
    t['shadow_layers']=layers
    if 'needs_review' in t and type(t['needs_review']) is not bool: raise ValueError('校對狀態必須為 true 或 false')
    if 'binding' in t:
        t['binding'] = validate_binding(t['binding'])
        if type(t.get('binding_hidden', False)) is not bool:
            raise ValueError('字幕裁切狀態必須為 true 或 false')
        t.setdefault('binding_hidden', False)
    elif t.get('binding_hidden', False):
        raise ValueError('未綁定字幕不可標為已裁出')
    else:
        t.pop('binding_hidden', None)


def validate_imported_project(project, *, rename_import=True):
    """Validate a detached copy before it can become the active project."""
    p = copy.deepcopy(project)
    studio.validate(p)
    if 'global_grade' in p:
        p['global_grade'] = master_grade.validate(p['global_grade'])
    if 'output_rotation' in p:
        p['output_rotation'] = validate_output_rotation(p['output_rotation'])
    p['beat_markers'] = validate_beat_markers(p.get('beat_markers', []))
    name = p.get('name')
    if not isinstance(name,str) or not name.strip() or len(name)>100:
        raise ValueError('專案名稱無效')
    p['name'] = name.strip()[:95] + '（匯入）' if rename_import else name
    for key in ('width','height'):
        value = p.get(key)
        if isinstance(value,bool) or not isinstance(value,int) or value<64 or value>3840 or value%2:
            raise ValueError('專案解析度無效')
    fps=p.get('fps')
    if isinstance(fps,bool) or not isinstance(fps,int) or not 1<=fps<=60:
        raise ValueError('專案影格率無效')
    for key in ('media','clips','texts'):
        if not isinstance(p.get(key),list) or len(p[key])>10000:
            raise ValueError('專案素材或時間軸格式無效')
    known, missing = {}, []
    for m in p['media']:
        if not isinstance(m,dict) or not isinstance(m.get('id'),str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',m['id']) or m['id'] in known:
            raise ValueError('素材識別碼無效或重複')
        path=m.get('path')
        if not isinstance(path,str) or not Path(path).is_absolute() or (os.name=='nt' and path.startswith(('\\\\','//'))):
            raise ValueError('素材路徑須為本機完整路徑')
        assert_local_path(path)
        resolved_path = Path(path).resolve()
        assert_local_path(resolved_path)
        if m.get('type') not in ('video','audio','image') or not isinstance(m.get('has_audio'),bool):
            raise ValueError('素材類型無效')
        m['duration']=num(m.get('duration'),.05,86400,'素材長度')
        if not isinstance(m.get('name'),str) or len(m['name'])>255:
            raise ValueError('素材名稱無效')
        if 'screening' in m:
            value=m['screening']
            if not isinstance(value,dict) or set(value)-{'verdict','rating','source_in','source_out','note','tags'}:
                raise ValueError('素材篩選資料無效')
            m['screening']=screening(m)
        validate_event_media(m)
        if 'analysis' in m:
            m['analysis']=validate_saved_analysis(m['analysis'],m)
        if not resolved_path.is_file(): missing.append(path)
        known[m['id']]=m
    if 'lut_sources' in p:
        p['lut_sources'] = validate_lut_sources(p['lut_sources'], p['media'])
    ids=set()
    for clip in p['clips']:
        if not isinstance(clip,dict) or not isinstance(clip.get('id'),str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',clip['id']) or clip['id'] in ids:
            raise ValueError('片段識別碼無效或重複')
        if clip.get('media_id') not in known: raise ValueError('片段參照的素材不存在')
        lut_path=clip.get('lut_path','')
        if not isinstance(lut_path,str) or (os.name=='nt' and lut_path.startswith(('\\\\','//'))):
            raise ValueError('LUT 路徑須位於本機')
        if lut_path:
            if not Path(lut_path).is_absolute(): raise ValueError('LUT 路徑須為本機完整路徑')
            assert_local_path(lut_path)
            assert_local_path(Path(lut_path).resolve())
        ids.add(clip['id']);validate_clip(clip,known[clip['media_id']])
    for t in p['texts']:
        if not isinstance(t,dict) or not isinstance(t.get('id'),str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',t['id']) or t['id'] in ids:
            raise ValueError('文字識別碼無效或重複')
        ids.add(t['id']);validate_text(t)
    # A bound cue may have been trimmed entirely out, so its saved source
    # interval may extend beyond the clip, but it must still reference a real
    # clip and not exceed that clip's media duration.
    clips_by_id = {c['id']: c for c in p['clips']}
    synced = []
    for t in p['texts']:
        if 'binding' not in t:
            synced.append(t)
            continue
        binding = t['binding']
        c = clips_by_id.get(binding['clip_id'])
        if c is None:
            raise ValueError('字幕綁定的片段不存在')
        if binding['kind'] == 'source' and binding['source_end'] > known[c['media_id']]['duration'] + 1e-6:
            raise ValueError('字幕綁定時間超出來源素材')
        synced.extend(sync_clip_bindings([t], c, c))
    p['texts'] = synced
    dissolve_links(p)
    # Derived UI/session properties must never be imported as project state.
    for key in ('duration','_project_id','_revision','_can_undo','_can_redo','_subtitle_warnings'): p.pop(key,None)
    return p, missing


def project_folder(request):
    action_name = request.get('action')
    if action_name not in ('configure','save'):
        raise ValueError('不支援的專案儲存位置操作')
    if not isinstance(request.get('project_id'),str) or type(request.get('revision')) is not int:
        raise ValueError('需要目前的專案和版本')
    with LOCK:
        MANAGER.check(request)
        ident, name = MANAGER.current_id, PROJECT['name']
        if action_name == 'save':
            snapshot = copy.deepcopy(PROJECT)
            save()
    if action_name == 'configure':
        return project_workspace.configure(DATA,ident,name,request.get('base'))
    return project_workspace.save_bundle(DATA,ident,snapshot)


def project_file(request):
    """Export a snapshot or import a validated, separate local project copy."""
    global PROJECT
    action_name=request.get('action')
    if action_name == 'export':
        with LOCK:
            MANAGER.check(request)
            snapshot=copy.deepcopy(PROJECT)
        return write_document(request.get('path'),snapshot)
    if action_name != 'import': raise ValueError('不支援的專案檔操作')
    with LOCK:
        MANAGER.check(request)
        current={'project_id':MANAGER.current_id,'revision':MANAGER.revision}
    candidate,missing=validate_imported_project(read_document(request.get('path')))
    with LOCK:
        MANAGER.check(current)
        save()
        PROJECT=MANAGER.import_copy(current,candidate)
        return {'project':view(),'missing_media':missing}

def batch_actions(data):
    global PROJECT
    import time
    started = time.perf_counter()
    ops = data.get('operations')
    if not isinstance(ops, list) or not 1 <= len(ops) <= 500:
        raise ValueError('每批請提供 1 至 500 個時間軸操作')
    if not isinstance(data.get('project_id'), str) or type(data.get('revision')) is not int:
        raise ValueError('批次剪輯需要 project_id 和 revision')
    allowed = {'add_clip', 'update_clip', 'replace_clip_media', 'split', 'delete_clip', 'add_text', 'update_text',
               'delete_text', 'update_texts_shadow', 'update_text_animation', 'update_text_styles',
               'settings', 'beat_markers', 'global_grade'}
    with LOCK:
        MANAGER.check(data)
        previous = PROJECT
        history = (list(MANAGER.undo_stack), list(MANAGER.redo_stack), MANAGER.revision)
        PROJECT = copy.deepcopy(previous)
        created = []
        try:
            for index, op in enumerate(ops):
                try:
                    if not isinstance(op, dict) or op.get('action') not in allowed:
                        raise ValueError('不支援的批次操作')
                    if 'project_id' in op or 'revision' in op:
                        raise ValueError('專案與版本請填在計畫最外層')
                    apply_edit(op)
                    if op['action'] in ('add_clip', 'split', 'add_text'):
                        items = PROJECT['texts'] if op['action'] == 'add_text' else PROJECT['clips']
                        created.append({'index': index, 'id': items[-1]['id']})
                except (ValueError, TypeError, KeyError) as exc:
                    raise ValueError(f'第 {index + 1} 項：{exc}') from exc
            dissolve_links(PROJECT)
            studio.protect(previous,PROJECT)
            MANAGER.record(previous, PROJECT)
            save()
            studio.record(sys.modules[__name__],previous,f'批次 {len(ops)} 項','批次 API')
        except Exception:
            PROJECT = previous
            MANAGER.restore(history)
            raise
        return {**MANAGER.view_meta(), 'applied': len(ops), 'created': created,
                'elapsed_ms': round((time.perf_counter() - started) * 1000, 2)}


def swap_clip_media(clip, alternate, source_start):
    original = find(PROJECT['media'], clip['media_id'])
    if original['type'] not in ('video', 'image') or original['type'] != alternate['type']:
        raise ValueError('請選擇同類型的影片或圖片')
    source_start = num(source_start, 0, alternate['duration'], '新素材起點')
    source_end = source_start + (clip['out'] - clip['in'])
    if source_end > alternate['duration'] + 1e-7:
        raise ValueError('新素材在指定入點後不夠長，請提早入點或更換素材')
    path = Path(alternate['path'])
    assert_local_path(path)
    if not path.is_file():
        raise ValueError('找不到新素材檔')
    old_clip = dict(clip)
    clip.update(media_id=alternate['id'], **{'in':source_start, 'out':min(source_end, alternate['duration'])})
    validate_clip(clip, alternate)
    PROJECT['texts'] = rebase_clip_bindings(PROJECT['texts'], old_clip, clip, alternate['duration'])


def selected_texts(ids):
    if not isinstance(ids, list) or not ids or any(not isinstance(value, str) for value in ids):
        raise ValueError('請先勾選要變更的文字')
    requested = set(ids)
    texts = [text for text in PROJECT['texts'] if text['id'] in requested]
    if len(texts) != len(requested):
        raise ValueError('部分文字已不存在，請重新選取')
    return texts


def apply_edit(data):
    global PROJECT
    a = data.get('action')
    if a == 'undo': PROJECT = MANAGER.undo(PROJECT)
    elif a == 'redo': PROJECT = MANAGER.redo(PROJECT)
    elif a == 'add_clip':
        m = find(PROJECT['media'],data.get('media_id'))
        last = max([0.0] + [c['start']+clip_duration(c) for c in PROJECT['clips'] if find(PROJECT['media'],c['media_id'])['type'] != 'audio'])
        c = {'id':uid(), 'media_id':m['id'], 'start':data.get('start', 0 if m['type']=='audio' else last),
             'in':data.get('in',0), 'out':data.get('out',min(m['duration'],5) if m['type']=='image' else m['duration']),
             'track':data.get('track',1 if m['type']=='audio' else 0), 'rotation':data.get('rotation',0), 'volume':data.get('volume',1)}
        if 'keyframes' in data: c['keyframes']=data['keyframes']
        validate_clip(c,m); PROJECT['clips'].append(c)
    elif a == 'update_clip':
        c=find(PROJECT['clips'],data.get('clip_id')); changes=data.get('changes',{})
        old_clip=copy.deepcopy(c)
        for key in ('start','in','out','track','rotation','volume','lut_path','lut_intensity','speed','brightness','contrast','saturation','audio_fade_in','audio_fade_out','video_fade_in','video_fade_out','transition_in','playback_mode','freeze_duration','keyframes','denoise','normalize','speed_curve','reframe_x','reframe_y'):
            if key in changes: c[key]=changes[key]
        validate_clip(c,find(PROJECT['media'],c['media_id']))
        PROJECT['texts']=sync_clip_bindings(PROJECT['texts'],old_clip,c)
    elif a == 'split':
        c=find(PROJECT['clips'],data.get('clip_id')); at=num(data.get('at'),0,86400,'分割時間')
        old_clip=copy.deepcopy(c)
        offset=at-c['start']; total=clip_duration(c)
        if offset < .05 or total-offset < .05: raise ValueError('分割點必須位於片段內部')
        if c.get('speed_curve'): raise ValueError('請先移除速度曲線，再分割此片段')
        if offset < c.get('transition_in',0): raise ValueError('分割點不可位於交叉溶接區間')
        if c.get('keyframes'): raise ValueError('請先移除關鍵影格，再分割此片段')
        for prefix in ('audio','video'):
            if offset < c.get(f'{prefix}_fade_in',0) or total-offset < c.get(f'{prefix}_fade_out',0):
                raise ValueError('分割點不可位於淡入淡出區間，請先調整淡化時間')
        new=copy.deepcopy(c); new['id']=uid(); new['start']=at;new['transition_in']=0
        if c.get('playback_mode')=='freeze':
            c['freeze_duration']=offset;new['freeze_duration']=total-offset
        elif c.get('playback_mode')=='reverse':
            boundary=c['out']-offset*c.get('speed',1);new['out']=boundary;c['in']=boundary
        else:
            new['in']=c['in']+offset*c.get('speed',1); c['out']=new['in']
        for prefix in ('audio','video'):
            c[f'{prefix}_fade_out']=0; new[f'{prefix}_fade_in']=0
        PROJECT['clips'].append(new)
        PROJECT['texts']=split_clip_bindings(PROJECT['texts'],old_clip,c,new,uid)
    elif a == 'replace_clip_media':
        clip = find(PROJECT['clips'], data.get('clip_id'))
        alternate = find(PROJECT['media'], data.get('media_id'))
        swap_clip_media(clip, alternate, data.get('source_start', 0))
    elif a == 'delete_clip':
        c=find(PROJECT['clips'],data.get('clip_id')); PROJECT['clips'].remove(c)
        PROJECT['texts']=remove_clip_bindings(PROJECT['texts'],c['id'])
    elif a == 'add_text':
        t={k:data.get(k,default) for k,default in [('text',''),('start',0),('duration',3),('x',.5),('y',.1),('size',48),('color','#ffffff'),('font_id',default_font()),('outline_width',2),('outline_color','#000000'),('box_color','#000000'),('box_opacity',0),('shadow_enabled',False),('shadow_color','#000000'),('shadow_opacity',.6),('shadow_blur',2),('shadow_offset_x',2),('shadow_offset_y',2),('shadow_layers',1)]}
        t['id'] = uid()
        for key in ('text_role', 'animation', 'opacity'):
            if key in data: t[key] = data[key]
        validate_text(t)
        if data.get('bind_clip_id') is not None:
            t = bind_text(t,find(PROJECT['clips'],data['bind_clip_id']))
        PROJECT['texts'].append(t)
    elif a == 'update_text':
        t=find(PROJECT['texts'],data.get('text_id')); changes=data.get('changes',{})
        if not isinstance(changes,dict): raise ValueError('字幕變更格式無效')
        if 'text' in changes and changes['text'] != t.get('text'):
            t.pop('uncertain_words',None)
            if t.get('needs_review'): t['review_reasons']=['文字已修改，請對照原音校對']
        for key in ('text','start','duration','needs_review','text_role','animation',*TEXT_STYLE_FIELDS):
            if key in changes: t[key]=changes[key]
        validate_text(t)
        if 'bind_clip_id' in changes:
            clip_id=changes['bind_clip_id']
            updated=unbind_text(t) if clip_id is None else bind_text(t,find(PROJECT['clips'],clip_id))
            t.clear();t.update(updated)
        elif 'binding' in t and ('start' in changes or 'duration' in changes):
            updated=bind_text(t,find(PROJECT['clips'],t['binding']['clip_id']))
            t.clear();t.update(updated)
    elif a == 'update_text_animation':
        texts = selected_texts(data.get('text_ids'))
        if 'animation' not in data:
            raise ValueError('請提供動畫設定，或以 null 移除動畫')
        animation = validate_animation(data['animation'])
        for text in texts:
            if animation is None:
                text.pop('animation', None)
            else:
                text['animation'] = dict(animation)
    elif a == 'update_text_styles':
        texts = selected_texts(data.get('text_ids'))
        changes = data.get('changes')
        if not isinstance(changes, dict) or not changes or set(changes) - set(TEXT_STYLE_FIELDS):
            raise ValueError('批次樣式只支援字型、外觀和畫面位置')
        for text in texts:
            text.update(changes)
            validate_text(text)
    elif a == 'update_texts_shadow':
        changes=data.get('changes',{})
        auto=data.get('auto_contrast',False)
        text_color=data.get('text_color')
        clear_outline=data.get('clear_outline',False)
        clear_background=data.get('clear_background',False)
        if not isinstance(changes,dict) or any(k not in SHADOW_FIELDS for k in changes):
            raise ValueError('批次陰影設定包含不支援的欄位')
        if type(auto) is not bool: raise ValueError('自動反差必須為 true 或 false')
        if type(clear_outline) is not bool or type(clear_background) is not bool:
            raise ValueError('移除外框和背景必須為 true 或 false')
        if text_color is not None and (not isinstance(text_color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',text_color)):
            raise ValueError('文字顏色需為 #RRGGBB')
        if not changes and not auto and text_color is None and not clear_outline and not clear_background:
            raise ValueError('請提供陰影設定')
        if not PROJECT['texts']: raise ValueError('專案沒有字幕')
        for t in PROJECT['texts']:
            for key,value in changes.items(): t[key]=value
            if text_color is not None: t['color']=text_color
            if clear_outline: t['outline_width']=0
            if clear_background: t['box_opacity']=0
            validate_text(t)
            if auto:
                rgb=tuple(int(t['color'][i:i+2],16) for i in (1,3,5))
                is_dark=(.2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2])<128
                t['shadow_color']='#ffffff' if is_dark else '#000000'
                t['shadow_opacity']=float(changes.get('shadow_opacity',.6)) * (.5 if is_dark else 1)
                validate_text(t)
    elif a == 'delete_text':
        t=find(PROJECT['texts'],data.get('text_id')); PROJECT['texts'].remove(t)
    elif a == 'studio': studio.edit(sys.modules[__name__],data)
    elif a == 'global_grade':
        changes = data.get('changes')
        if not isinstance(changes, dict):
            raise ValueError('需要全片調色數值')
        PROJECT['global_grade'] = master_grade.validate(PROJECT.get('global_grade', {}) | changes)
    elif a == 'beat_markers':
        PROJECT['beat_markers'] = validate_beat_markers(data.get('times'))
    elif a == 'lut_source':
        if data.get('project_id') is None or data.get('revision') is None:
            raise ValueError('請重新讀取專案再修改 LUT 來源')
        update_lut_source(PROJECT, data.get('source'), remove=data.get('remove') is True)
    elif a == 'settings':
        if 'name' in data:
            if not isinstance(data['name'],str) or len(data['name'])>100: raise ValueError('專案名稱無效')
            PROJECT['name']=data['name']
        for k in ('width','height'):
            if k in data:
                v=int(num(data[k], 64, 3840, k)); PROJECT[k]=v-v%2
        if 'fps' in data: PROJECT['fps']=int(num(data['fps'], 1, 60, '影格率'))
        if 'output_rotation' in data:
            PROJECT['output_rotation'] = validate_output_rotation(data['output_rotation'])
    elif a == 'clear': PROJECT['clips']=[]; PROJECT['texts']=[]; PROJECT['beat_markers']=[]
    else: raise ValueError('不支援的操作')


def action(data):
    global PROJECT
    if data.get('action') == 'edit_gif':
        return edit_gif(data)
    if data.get('action') == 'create_gif_from_sheet':
        return create_gif_from_sheet(data)
    with LOCK:
        MANAGER.check(data)
        backup = copy.deepcopy(PROJECT)
        history = MANAGER.capture()
        try:
            a = data.get('action')
            apply_edit(data)
            if a not in ('undo','redo'): studio.protect(backup,PROJECT)
            dissolve_links(PROJECT)
            save()
            if a not in ('undo','redo'): MANAGER.record(backup, PROJECT)
            studio.record(sys.modules[__name__],backup,data.get('op',a) if a=='studio' else a,
                          '介面' if data.get('_source')=='ui' else 'API')
            return {'project':view()}
        except Exception:
            PROJECT=backup
            MANAGER.restore(history)
            raise

def gif_clip(clip_id):
    clip = find(PROJECT['clips'], clip_id)
    media = find(PROJECT['media'], clip['media_id'])
    if not gif_frames.is_gif_media(media):
        raise ValueError('請選取時間軸上的 GIF 片段')
    return clip, media


def create_gif_from_sheet(data):
    global PROJECT
    add_to_timeline = data.get('add_to_timeline', False)
    if type(add_to_timeline) is not bool:
        raise ValueError('是否加入時間軸必須為布林值')
    with LOCK:
        MANAGER.check(data)
        guard = {'project_id': MANAGER.current_id, 'revision': MANAGER.revision}
        media = find(PROJECT['media'], data.get('media_id'))
        if media['type'] != 'image':
            raise ValueError('請選取素材庫的一張格線圖片')
        source = gif_frames.local_file(media['path'])
        name = Path(media['name']).stem
    stamp = gif_frames.fingerprint(source)
    frames, delays = gif_frames.sheet_frames(
        source, data.get('columns', 3), data.get('rows', 2),
        data.get('margin', 4), data.get('durations_ms', 150))
    folder = DATA / 'gif-edits'
    folder.mkdir(exist_ok=True)
    target = folder / f'{uuid.uuid4().hex}.gif'
    committed = False
    try:
        gif_frames.write_gif(frames, delays, target)
        if gif_frames.read_animation(target)[2] != delays or gif_frames.fingerprint(source) != stamp:
            raise ValueError('輸出的 GIF 時序與設定不同，或原圖已變更')
        created = probe(target)
        created['name'] = name + '.gif'
        with LOCK:
            MANAGER.check(guard)
            backup, history = copy.deepcopy(PROJECT), MANAGER.capture()
            try:
                PROJECT['media'].append(created)
                if add_to_timeline:
                    clip_request = {'action': 'add_clip', 'media_id': created['id']}
                    if data.get('start') is not None:
                        clip_request['start'] = data['start']
                    apply_edit(clip_request)
                    dissolve_links(PROJECT)
                studio.protect(backup,PROJECT)
                save()
                committed = True
                MANAGER.record(backup, PROJECT)
                studio.record(sys.modules[__name__],backup,data.get('action','GIF'),'GIF')
            except Exception:
                PROJECT = backup
                MANAGER.restore(history)
                raise
            return {'project': view(), 'media': copy.deepcopy(created), 'delays': delays}
    finally:
        if not committed:
            target.unlink(missing_ok=True)


def gif_clip_details(clip_id):
    with LOCK:
        clip, media = gif_clip(clip_id)
        path = gif_frames.local_file(media['path'])
        result = {'media_id': media['id'], 'name': media['name'], 'in': clip['in'], 'out': clip['out']}
    stamp = gif_frames.fingerprint(path)
    _, _, delays = gif_frames.read_animation(path)
    if gif_frames.fingerprint(path) != stamp:
        raise ValueError('GIF 原檔在讀取時已變更，請重新開啟逐格編輯')
    return {**result, 'stamp': stamp, 'delays': delays}


def edit_gif(data):
    global PROJECT
    clip_id = data.get('clip_id')
    with LOCK:
        MANAGER.check(data)
        guard = {'project_id': MANAGER.current_id, 'revision': MANAGER.revision}
        clip, media = gif_clip(clip_id)
        if media['id'] != data.get('media_id'):
            raise ProjectConflict('GIF 片段已變更，請重新開啟逐格編輯')
        source = gif_frames.local_file(media['path'])
        original_clip, original_media = copy.deepcopy(clip), copy.deepcopy(media)
        image_media = {entry['id']: entry['path'] for entry in PROJECT['media'] if entry['type'] == 'image'}

    stamp = data.get('stamp')
    if gif_frames.fingerprint(source) != stamp:
        raise ProjectConflict('GIF 原檔已變更，請重新開啟逐格編輯')
    width, height, delays = gif_frames.read_animation(source)
    plan = gif_frames.validate_plan(data.get('frames'), delays, width, height)
    if len(plan) == len(delays) and all('image_id' not in item and item['duration_ms'] == delay
                                       for item, delay in zip(plan, delays)):
        with LOCK:
            MANAGER.check(guard)
            return {'project': view()}
    images = {}
    for item in plan:
        if 'image_id' in item:
            ident = item['image_id']
            if ident not in image_media:
                raise ValueError('請選擇素材庫中的圖片')
            images[ident] = gif_frames.local_file(image_media[ident])
    remap = gif_frames.time_mapper(delays, plan)
    folder = DATA / 'gif-edits'
    folder.mkdir(exist_ok=True)
    target = folder / f'{uuid.uuid4().hex}.apng'
    committed = False
    try:
        gif_frames.write_animation(source, plan, images, (width, height), target)
        if gif_frames.fingerprint(source) != stamp:
            raise ProjectConflict('GIF 原檔已變更，請重新開啟逐格編輯')
        updated_media = probe(target)
        updated_media['name'] = original_media['name']
        if abs(updated_media['duration'] - remap(sum(delays) / 1000)) > 1e-6:
            raise ValueError('儲存的 GIF 片長與逐格設定不同')
        updated_clip = {**original_clip, 'media_id': updated_media['id'],
                        'in': remap(original_clip['in']), 'out': remap(original_clip['out'])}
        if original_clip.get('speed_curve'):
            updated_clip['speed_curve'] = [
                {**point, 'time': remap(original_clip['in'] + point['time']) - updated_clip['in']}
                for point in original_clip['speed_curve']
            ]
        validate_clip(updated_clip, updated_media)

        with LOCK:
            MANAGER.check(guard)
            backup, history = copy.deepcopy(PROJECT), MANAGER.capture()
            try:
                PROJECT['media'].append(updated_media)
                find(PROJECT['clips'], clip_id).update(updated_clip)
                for text in PROJECT['texts']:
                    binding = text.get('binding', {})
                    if binding.get('clip_id') == clip_id and binding.get('kind') == 'source':
                        for key in ('source_start', 'source_end'):
                            binding[key] = remap(binding[key])
                PROJECT['texts'] = sync_clip_bindings(PROJECT['texts'], original_clip, updated_clip)
                dissolve_links(PROJECT)
                studio.protect(backup,PROJECT)
                save()
                committed = True
                MANAGER.record(backup, PROJECT)
                studio.record(sys.modules[__name__],backup,data.get('action','GIF'),'GIF')
            except Exception:
                PROJECT = backup
                MANAGER.restore(history)
                raise
            return {'project': view()}
    finally:
        if not committed:
            target.unlink(missing_ok=True)


def ffmpeg_path():
    custom=os.environ.get('FFMPEG_PATH')
    choices=[custom,shutil.which('ffmpeg'),str(Path(os.environ.get('LOCALAPPDATA',''))/'Programs'/'TRCCCAPCHT'/'ffmpeg.exe')]
    for p in choices:
        if p and Path(p).is_file(): return p
    raise RuntimeError('找不到 FFmpeg，請安裝或設定 FFMPEG_PATH')

from proxy_store import Store

PROXY_STORE = Store(DATA/'proxies-v2',
    lambda path, temp, gpu: render_proxy(ffmpeg_path(), path, temp, gpu_processing=gpu))


def proxy(m, gpu_processing=False):
    return PROXY_STORE.proxy(m, gpu_processing)


def audio_tempo_filters(speed):
    """Factor tempo into ranges supported by all FFmpeg atempo versions."""
    factors=[]
    while speed > 2:
        factors.append(2.0); speed /= 2
    while speed < .5:
        factors.append(.5); speed /= .5
    factors.append(speed)
    return ','.join(f'atempo={factor:.10g}' for factor in factors)

def cuda_scalable_source(m):
    """Keep higher-bit-depth or other chroma formats in the original CPU path."""
    try:
        with av.open(m['path']) as source:
            video=next((s for s in source.streams if s.type=='video' and not (s.disposition & av.stream.Disposition.attached_pic)),None)
            pixel_format=video.codec_context.format if video else None
            return bool(pixel_format and pixel_format.name in ('yuv420p','nv12'))
    except Exception:
        return False

def keyframe_alpha_filter(keys):
    """Set clip opacity without evaluating each RGB channel for every pixel."""
    if not keys:
        return ''
    if all(k['opacity'] == 1 for k in keys):
        # geq replaces source alpha, even on transparent PNGs/GIFs. Discard
        # it explicitly and keep the planar RGB format expected downstream.
        return 'format=rgb24,format=gbrap,'
    opacity = keyframe_expr(keys, 'opacity', 'T')
    return f"format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='255*({opacity})',"


def motion_filter_args(project, options, cpu_count):
    """Limit per-frame scale thread overhead for small animated NVENC exports."""
    if (options['codec'] != 'h264_nvenc' or options.get('gpu_processing')
            or (cpu_count or 0) < 12
            or max(project['width'], project['height']) > 1280
            or project['width'] * project['height'] > 1280 * 720
            or max(options.get('output_width', 0), options.get('output_height', 0)) > 1280):
        return []
    animated = sum(any(k.get('zoom', 1) != 1 for k in (c.get('keyframes') or []))
                   for c in project['clips'])
    return ['-filter_complex_threads', '4'] if animated >= 2 else []


def render(p, output, options=None, _force_cpu=False, _skip_reuse=False, _state=None):
    state = EXPORT if _state is None else _state
    tmpdir=None
    resultdir=None
    use_gpu=False
    reuse_source=None
    try:
        ffmpeg=ffmpeg_path(); total=duration(p)
        if total<=0: raise ValueError('時間軸沒有內容')
        options=options or resolve_export(str(output), {}, total, ffmpeg, *project_output_size(p))
        story = p.get('quick_style')=='photo_story'
        if story:
            options=dict(options,quick_cuts=True,photo_story=True)
        tmpdir=tempfile.TemporaryDirectory(prefix='ride-editor-')
        # Render in a private directory on the destination volume, then link the
        # completed file into place. This preserves the no-overwrite guarantee,
        # even when a GPU attempt needs to be retried with CPU processing.
        resultdir=tempfile.TemporaryDirectory(prefix='.ride-export-', dir=Path(output).parent)
        staged=Path(resultdir.name)/('render'+Path(output).suffix)
        cmd=[ffmpeg,'-hide_banner','-loglevel','error','-nostdin','-n']
        clips=sorted(p['clips'],key=lambda c:(c['track'],c['start']))
        media={m['id']:m for m in p['media']}
        has_video=any(media[c['media_id']]['type']=='video' for c in clips)
        if not options.get('quick_cuts'):
            cmd += motion_filter_args(p, options, os.cpu_count())
        wants_gpu=bool(options.get('gpu_processing',False)) and has_video
        use_gpu=wants_gpu and not _force_cpu and cuda_available(ffmpeg)
        with LOCK:
            state['acceleration']='gpu_preferred' if use_gpu else ('cpu_fallback' if wants_gpu else 'cpu')
        dissolves=dissolve_links(p)
        outgoing={link['previous_id']:link for link in dissolves.values()}
        for c in clips:
            m=media[c['media_id']]
            validate_clip(c,m)  # Add defaults to legacy project copies and reject invalid state.
            if not Path(m['path']).is_file(): raise ValueError('找不到素材：'+m['name'])
            if gif_frames.is_gif_media(m):
                cmd += ['-i', m['path']]
            elif m['type']=='image': cmd += ['-loop','1','-framerate',str(p['fps']),'-t',str(c['out']-c['in']),'-i',m['path']]
            else:
                # Software output preserves FFmpeg's autorotation before CPU filters.
                if use_gpu and m['type']=='video' and m.get('codec') in ('h264','hevc'):
                    cmd += ['-hwaccel','cuda']
                cmd += ['-ss',str(c['in']),'-t',str(min(c['out']-c['in'],.25) if c['playback_mode']=='freeze' else c['out']-c['in']),'-i',m['path']]
        curve_audio_inputs={}
        for i,c in enumerate(clips):
            m=media[c['media_id']]
            if c.get('speed_curve') and m['has_audio']:
                sound=Path(tmpdir.name)/f'curve-audio-{i}.wav'
                render_curve_audio(ffmpeg,m['path'],c['in'],c['out']-c['in'],c['speed_curve'],sound)
                curve_audio_inputs[i]=len(clips)+len(curve_audio_inputs)
                cmd+=['-i',str(sound)]
        w,h=render_canvas_size(p,options)
        f=p['fps']
        text_scale=min(w/p['width'], h/p['height'])
        raw_rgb=options['codec']=='raw_rgb'
        canvas_format=',format=yuv444p' if raw_rgb else ''
        overlay_format=':format=yuv444' if raw_rgb else ''
        scale_format=':flags=lanczos' if raw_rgb else ''
        graph=[f'color=c=black:s={w}x{h}:r={f}:d={total}{canvas_format}[base]',f'anullsrc=r=48000:cl=stereo,atrim=duration={total}[silence]']
        quick=False
        if options.get('quick_cuts'):
            import fast_cuts
            quick=fast_cuts.eligible(clips,media,f,total,w,h,options)
            if story and not quick:
                raise ValueError('相片版需要連續全畫幅片段與相容的輸出設定，無法保留效果時不會自動省略。')
            cmd += ['-filter_complex_threads','5'] if quick else motion_filter_args(p, options, os.cpu_count())
            state['quick']=quick
            if quick:
                # A still is decoded once; shot() repeats its scaled frame locally.
                for offset in reversed(range(len(cmd))):
                    if cmd[offset]=='-loop':
                        cmd[offset:offset+2]=['-threads','1']
        shots={}
        current='base'; audios=['[silence]']
        audio_graph = [graph[1]]
        staged_luts = {}
        animation_delays = {}
        for i,c in enumerate(clips):
            m=media[c['media_id']]; start=c['start']; source_length=c['out']-c['in']; length=clip_duration(c); speed=c['speed']
            if m['type']!='audio':
                rotate={0:'',90:'transpose=clock,',180:'hflip,vflip,',270:'transpose=cclock,'}[c['rotation']]
                lut_path = c.get('lut_path', '')
                strength = num(c.get('lut_intensity', 1), 0, 1, 'LUT 強度')
                if lut_path and strength > 0:
                    lut_filter = stage_export_lut(lut_path, Path(tmpdir.name), staged_luts)
                timing = (f"trim=end_frame=1,loop=loop={int(length*f)+2}:size=1:start=0,setpts=N/({f}*TB),trim=duration={length:.10g}," if c['playback_mode']=='freeze' else ('reverse,setpts=PTS-STARTPTS,' if c['playback_mode']=='reverse' else ''))
                retime=f"setpts='({curve_pts_expr(c['speed_curve'])})/TB'" if c.get('speed_curve') else f'setpts=(PTS-STARTPTS)/{1 if c["playback_mode"]=="freeze" else speed:.10g}'
                scaler = (f'format=yuv420p,hwupload_cuda,scale_cuda={w}:{h}:force_original_aspect_ratio=decrease,hwdownload,format=yuv420p'
                          if use_gpu and m['type']=='video' and cuda_scalable_source(m) else f'scale={w}:{h}:force_original_aspect_ratio=decrease{scale_format}{canvas_format}')
                rate = f'fps={f}'
                if gif_frames.is_gif_media(m):
                    path = m['path']
                    if path not in animation_delays:
                        animation_delays[path] = (fast_cuts.animation(path) if quick else gif_frames.read_animation(gif_frames.local_file(path)))[2]
                    timing = gif_frames.trim_filter(animation_delays[path], c['in'], c['out']) + timing
                    rate = (f'fps={f}:round=up,tpad=stop_mode=clone:stop_duration={length:.10g},'
                            f'trim=duration={length:.10g}')
                base = f'[{i}:v]{timing}{rotate}{scaler},setsar=1,{retime},{rate},eq=brightness={c["brightness"]:.10g}:contrast={c["contrast"]:.10g}:saturation={c["saturation"]:.10g}'
                fades = ''
                if c['video_fade_in']:
                    fades += f'fade=t=in:st=0:d={c["video_fade_in"]:.10g}:color=black,'
                if c['video_fade_out']:
                    fades += f'fade=t=out:st={length-c["video_fade_out"]:.10g}:d={c["video_fade_out"]:.10g}:color=black,'
                if quick:
                    shots[i]=fast_cuts.shot(i,c,m,timing,scaler,rate,fades,w,h,f,story)
                else:
                    dissolve = c.get('transition_in',0)
                    keys=c.get('keyframes',[])
                    keyalpha=keyframe_alpha_filter(keys)
                    alpha = f'format=rgba,fade=t=in:st=0:d={dissolve:.10g}:alpha=1,' if dissolve else ''
                    finish = f'{fades}pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,{keyalpha}{alpha}setpts=PTS+{start}/TB[v{i}]'
                    if not lut_path or strength == 0:
                        graph.append(base + ',' + finish)
                    elif strength == 1:
                        graph.append(base + f',{lut_filter},' + finish)
                    else:
                        graph.append(base + f',split=2[original{i}][grading{i}]')
                        graph.append(f'[grading{i}]{lut_filter}[graded{i}]')
                        graph.append(f'[original{i}][graded{i}]blend=all_expr=\'A*{1-strength:.9g}+B*{strength:.9g}\',' + finish)
                    xpos=f"({keyframe_expr(keys,'x',f'(t-{start:.10g})')})+({c['reframe_x']:.10g})"
                    ypos=f"({keyframe_expr(keys,'y',f'(t-{start:.10g})')})+({c['reframe_y']:.10g})"
                    layer=f'v{i}'
                    if any(k.get('zoom',1)!=1 for k in keys):
                        factor=keyframe_expr(keys,'zoom',f'(t-{start:.10g})')
                        graph.append(f"[v{i}]scale=w='max(2,2*round(iw*({factor})/2))':h='max(2,2*round(ih*({factor})/2))':eval=frame,setsar=1[scaled{i}]")
                        layer=f'scaled{i}'
                        xpos=f'({xpos})+(W-w)/(2*W)'
                        ypos=f'({ypos})+(H-h)/(2*H)'
                    graph.append(f'[{current}][{layer}]overlay=x=\'W*({xpos})\':y=\'H*({ypos})\':eof_action=pass:repeatlast=0:enable=\'between(t,{start},{start+length})\'{overlay_format}[ov{i}]');current=f'ov{i}'
            if m['has_audio'] and c['playback_mode']!='freeze':
                delay=int(round(start*1000))
                audio_fades = ''
                if c['audio_fade_in']:
                    audio_fades += f',afade=t=in:st=0:d={c["audio_fade_in"]:.10g}'
                if c['audio_fade_out']:
                    audio_fades += f',afade=t=out:st={length-c["audio_fade_out"]:.10g}:d={c["audio_fade_out"]:.10g}'
                if c['id'] in dissolves:
                    audio_fades += f',afade=t=in:st=0:d={dissolves[c["id"]]["duration"]:.10g}'
                if c['id'] in outgoing:
                    link=outgoing[c['id']]
                    audio_fades += f',afade=t=out:st={link["start"]-start:.10g}:d={link["duration"]:.10g}'
                reverse_audio='areverse,asetpts=PTS-STARTPTS,' if c['playback_mode']=='reverse' else ''
                audio_processing = processing_filters(c)
                audio_index=curve_audio_inputs.get(i,i)
                audio_time='' if i in curve_audio_inputs else f'{reverse_audio}{audio_tempo_filters(speed)},'
                input_length=length if i in curve_audio_inputs else source_length
                graph.append(f'[{audio_index}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,atrim=duration={input_length},asetpts=PTS-STARTPTS,{audio_time}atrim=duration={length}{audio_processing}{audio_fades},volume={c.get("volume",1)},adelay={delay}|{delay}[a{i}]')
                audios.append(f'[a{i}]')
                audio_graph.append(graph[-1])
        if quick:
            graph=[]
            current='cutfilm'
        current=master_grade.filter_nodes(p.get('global_grade',{}),graph,current,tmpdir.name,stage_export_lut,staged_luts)
        visible_texts=[t for t in p['texts'] if not t.get('binding_hidden')]
        staged_fonts = {}
        for i,t in enumerate(visible_texts):
            t = dict(t)
            validate_text(t)
            if text_scale != 1:
                for key in ('size', 'outline_width', 'shadow_blur', 'shadow_offset_x', 'shadow_offset_y'):
                    t[key] = round(t[key] * text_scale)
            font = font_path(t['font_id'])
            if t.get('opacity') == 0:
                continue
            if t.get('animation') or t.get('opacity', 1) != 1:
                t['size'] = max(1, t['size'])
                current = append_animation(graph, current, t, i, tmpdir.name, font, f,
                                           overlay_format, round(6*text_scale))
                continue
            filename=f'caption{i}.txt'; (Path(tmpdir.name)/filename).write_text(t['text'],encoding='utf-8')
            if font not in staged_fonts:
                fontname = f'font{len(staged_fonts)}{font.suffix.lower()}'
                if quick and re.fullmatch(r'[A-Za-z]:/[a-zA-Z0-9_./ -]+', font.as_posix()):
                    fontname="'"+font.as_posix().replace(':',r'\:')+"'"
                else:
                    shutil.copyfile(font, Path(tmpdir.name) / fontname)
                staged_fonts[font] = fontname
            fontname = staged_fonts[font]
            color='0x'+t['color'][1:]; end=t['start']+t['duration']
            outline='0x'+t['outline_color'][1:]; box='0x'+t['box_color'][1:]
            if story:
                current=fast_cuts.caption(graph,current,t,i,fontname,filename,text_scale)
                continue
            if t['shadow_enabled'] and t['shadow_opacity'] > 0:
                asset=f'shadow{i}.png'
                metrics=create_shadow(t,font,Path(tmpdir.name)/asset)
                margin=metrics['margin']; height=metrics['height']
                sx=t['shadow_offset_x']; sy=t['shadow_offset_y']
                xexpr=f'(W-(w-{2*margin}))*{t["x"]}-{margin}+{sx}'
                yexpr=f'(H-{height})*{t["y"]}-{margin}+{sy}'
                graph.append(f'movie={asset}:dec_threads=1,format=rgba[shadow_src{i}]')
                graph.append(f'[{current}][shadow_src{i}]overlay=x=\'{xexpr}\':y=\'{yexpr}\':eof_action=repeat:repeatlast=1:enable=\'between(t,{t["start"]},{end})\'{overlay_format}[shadow_out{i}]')
                current=f'shadow_out{i}'
            graph.append(f'[{current}]drawtext=fontfile={fontname}:textfile={filename}:expansion=none:fontcolor={color}:fontsize={t["size"]}:x=(w-text_w)*{t["x"]}:y=(h-text_h)*{t["y"]}:borderw={t["outline_width"]}:bordercolor={outline}@0.65:box=1:boxcolor={box}@{t["box_opacity"]}:boxborderw={round(6*text_scale)}:enable=\'between(t,{t["start"]},{end})\'[text{i}]'); current=f'text{i}'
        angle = p.get('output_rotation', 0)
        if angle:
            w, h = rotated_frame_size(w, h, angle)
            right_angles = {90: 'transpose=clock', -90: 'transpose=cclock',
                            180: 'hflip,vflip', -180: 'hflip,vflip'}
            rotate = right_angles.get(angle)
            if rotate is None:
                rotate = f'rotate={math.radians(angle):.14g}:ow={w}:oh={h}:fillcolor=black'
            graph.append(f'[{current}]{rotate},setsar=1[export_rotated]')
            current = 'export_rotated'
        output_width=options.get('output_width',w); output_height=options.get('output_height',h)
        if (output_width,output_height)!=(w,h):
            if options.get('output_fit','contain') == 'cover':
                graph.append(f'[{current}]scale={output_width}:{output_height}:force_original_aspect_ratio=increase:force_divisible_by=2{scale_format},crop={output_width}:{output_height}:(iw-ow)/2:(ih-oh)/2,setsar=1[export_scaled]')
            else:
                graph.append(f'[{current}]scale={output_width}:{output_height}:force_original_aspect_ratio=decrease:force_divisible_by=2{scale_format},pad={output_width}:{output_height}:(ow-iw)/2:(oh-ih)/2:black,setsar=1[export_scaled]')
            current='export_scaled'
        # Leave 4 dB of headroom before lossy encoding. Disable makeup gain and
        # compensate for lookahead so the mix stays aligned with picture.
        peak_limit = ',alimiter=limit=0.630957:level=0:latency=1' if options.get('limit_audio_peak') else ''
        if quick and current=='cutfilm':
            graph.append('[cutfilm]null[cutout]')
            current='cutout'
        graph.append(''.join(audios)+f'amix=inputs={len(audios)}:duration=longest:normalize=0{peak_limit},atrim=duration={total}[audio]')
        audio_graph.append(graph[-1])
        audio_nodes = set(audio_graph)
        video_graph = [node for node in graph if node not in audio_nodes]
        index = DATA / 'last-export-picture.json'
        key = None if quick else picture_key(options, total, ffmpeg, clips, media, video_graph, tmpdir.name, export_output_args(options))
        reuse_source = None if _skip_reuse else previous_picture(index, key)
        input_args = cmd.copy()

        partial = False
        snapshot = None
        with LOCK:
            state.update(partial_export=False, reused_frames=0, reused_audio=False)
            for field in ('render_range','rendered_frames','partial_fallback'):
                state.pop(field,None)
        try:
            snapshot = incremental_export.snapshot(DATA,p,options,ffmpeg,total,clips,media,
                                                  shots,audio_graph,tmpdir.name,font_path)
            if snapshot and not _skip_reuse and reuse_source is None:
                partial = incremental_export.attempt(snapshot,input_args,video_graph,shots,clips,
                    current,Path(tmpdir.name),incremental_export.with_short_gops(export_output_args(options),f,total),staged,state)
        except Exception as error:
            # A stale index, incompatible GOP or failed sub-render must not block export.
            state['partial_fallback'] = type(error).__name__
            staged.unlink(missing_ok=True)
        if not partial:
            # File-based filtergraphs work with legacy FFmpeg and keep the generated
            # timeline out of the Windows process command line.
            if quick:
                for part,nodes in [('shots',fast_cuts.join_graph(shots,f)),('sound',audio_graph)]:
                    (Path(tmpdir.name)/(part+'.txt')).write_text(';'.join(nodes),encoding='utf-8')
                    cmd += ['-filter_complex_script',part+'.txt']
                graph=video_graph
            (Path(tmpdir.name) / 'filters.txt').write_text(';'.join(graph), encoding='utf-8')
            cmd += ['-filter_complex_script', 'filters.txt', '-map', f'[{current}]', '-map', '[audio]']
            output_args=export_output_args(options)
            if snapshot:
                output_args=incremental_export.with_short_gops(output_args,f,total)
            if quick and output_args[:2]==['-ss','0']:
                output_args=output_args[2:]
            cmd += output_args + ['-progress', 'pipe:1', '-nostats', str(staged)]
            if reuse_source is not None:
                args = export_output_args(options)
                audio_args = ['-t', f'{options["duration"]:.9g}', *args[args.index('-c:a'):]]
                cmd = stream_copy_command(input_args, reuse_source, audio_graph, tmpdir.name, audio_args, staged)
            if os.name == 'nt' and len(subprocess.list2cmdline(cmd).encode('utf-16-le')) >= 32767 * 2:
                raise ValueError('輸入路徑總長超過 Windows 匯出命令上限，請縮短素材所在的資料夾路徑。')
            # Let FFmpeg write diagnostics independently while stdout streams progress.
            # Reading a second pipe only after stdout closes can block both processes.
            with tempfile.TemporaryFile(dir=tmpdir.name) as diagnostics:
                with subprocess.Popen(cmd, cwd=tmpdir.name, stdout=subprocess.PIPE, stderr=diagnostics,
                                      text=True, encoding='utf-8', errors='replace',
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
                    for line in proc.stdout:
                        if line.startswith('out_time_us='):
                            try:
                                elapsed = int(line.split('=', 1)[1]) / 1_000_000
                            except ValueError:
                                continue
                            with LOCK: state['progress'] = min(99, int(elapsed / options['duration'] * 100))
                    code = proc.wait()
                if code:
                    diagnostics.seek(max(0, diagnostics.seek(0, os.SEEK_END) - 4096))
                    error = diagnostics.read().decode('utf-8', errors='replace')
                    raise RuntimeError('匯出失敗：' + error[-1000:])
        # Windows rename fails if the destination exists and also supports
        # local filesystems (such as exFAT) without hard links.
        if os.name=='nt': os.rename(staged,output)
        else: os.link(staged,output)
        incremental_export.remember(snapshot,output)
        if not quick:
            remember_picture(index, key, output)
        with LOCK: state['reused_picture'] = reuse_source is not None
        report={}
        if options.get('check_actual_audio'):
            with LOCK: state.update(phase='checking_audio',progress=99)
            try:
                report['audio_check']=scan_export_audio(output,p,options['range_start'],options['duration'])
            except Exception as e:
                # The finished video is still valid if the optional scan fails.
                report['audio_check_error']=str(e)
        if options.get('delivery_mb'):
            size=Path(output).stat().st_size
            report.update(delivery_bytes=size,over_limit=size>options['delivery_mb']*1000000)
        with LOCK: state.update(status='completed',phase='done',progress=100,path=str(output),**report)
    except Exception as e:
        if p.get('quick_style')!='photo_story' and options and options.get('quick_cuts') and state.get('quick') and isinstance(e,RuntimeError):
            if tmpdir: tmpdir.cleanup(); tmpdir=None
            if resultdir: resultdir.cleanup(); resultdir=None
            state['quick']=False
            return render(p, output, dict(options,quick_cuts=False), _skip_reuse=True, _state=_state)
        if reuse_source is not None and isinstance(e, RuntimeError):
            if tmpdir: tmpdir.cleanup(); tmpdir=None
            if resultdir: resultdir.cleanup(); resultdir=None
            return render(p, output, options, _force_cpu=_force_cpu, _skip_reuse=True,_state=_state)
        if use_gpu and isinstance(e, RuntimeError):
            # A codec/profile, driver, or complex filter can reject CUDA even
            # after capability probing; rerun the complete timeline on CPU.
            with LOCK: state.update(progress=0,acceleration='cpu_fallback')
            if tmpdir: tmpdir.cleanup(); tmpdir=None
            if resultdir: resultdir.cleanup(); resultdir=None
            return render(p, output, options, _force_cpu=True,_state=_state)
        with LOCK: state.update(status='failed',error=str(e))
    finally:
        if tmpdir: tmpdir.cleanup()
        if resultdir: resultdir.cleanup()

def start_export(path, request=None):
    with LOCK:
        MANAGER.check(request or {})
        if EXPORT['status']=='running': raise ValueError('已有匯出進行中')
        p=view()
        if not p['clips'] and not p['texts']: raise ValueError('時間軸沒有內容')
        if request and 'delivery_rotation' in request:
            p['output_rotation']=validate_output_rotation(request['delivery_rotation'])
        options=resolve_export(path, request, duration(p), ffmpeg_path(), *project_output_size(p))
        if request and request.get('quick_cuts') is True:
            options['quick_cuts'] = True
        if request and request.get('delivery_mb'):
            mb=num(request['delivery_mb'],1,100000,'交付容量')
            kb=options.get('bitrate_kbps')
            if not kb or (kb+192)*(options['range_end']-options['range_start'])>mb*8000:
                raise ValueError('估計超過交付容量，請調低位元率或縮短區間')
            options['delivery_mb']=mb
        options['check_actual_audio']=True
        target=Path(options['path'])
        EXPORT.clear(); EXPORT.update(status='running',phase='rendering',progress=0,path=str(target),
                                     project_id=p['_project_id'],revision=p['_revision'])
        threading.Thread(target=render,args=(p,target,options),daemon=True).start()
        return dict(EXPORT)

def begin_audio_separation(request):
    with LOCK:
        MANAGER.check(request)
        media = copy.deepcopy(find(PROJECT['media'],request.get('media_id')))
    return start_separation(media,ffmpeg_path(),DATA)

def add_separated_stem(request):
    """Atomically add a generated stem, preserving the source clip's timing."""
    global PROJECT
    with LOCK:
        MANAGER.check(request)
        source = find(PROJECT['clips'], request.get('clip_id'))
        job = separation_status(request.get('job_id'))
        kind = request.get('stem')
        if kind not in ('vocals','accompaniment') or job.get('status') != 'completed':
            raise ValueError('聲音分離尚未完成或聲部無效')
        if job.get('media_id') != source.get('media_id'):
            raise ValueError('分離結果與選取片段的來源不同')
        if source.get('playback_mode','normal') == 'freeze':
            raise ValueError('定格片段沒有音訊，無法加入分離聲部')
        media = probe(job[kind])
        if source['out'] > media['duration'] + 0.0005:
            raise ValueError('分離音訊短於片段選取範圍，請縮短片段後再試')
        # Metadata rounding can differ by a fraction of a millisecond.
        end = min(source['out'], media['duration'])
        if source.get('speed_curve') and abs(end - source['out']) > 1e-6:
            raise ValueError('分離音訊短於速度曲線範圍，請縮短來源片段後再試')
        new_clip = {'id':uid(), 'media_id':media['id'], 'start':source['start'],
                    'in':source['in'], 'out':end, 'track':1, 'rotation':0,
                    'volume':1, 'speed':source.get('speed',1),
                    'playback_mode':source.get('playback_mode','normal'),
                    'speed_curve':copy.deepcopy(source.get('speed_curve',[])),
                    'audio_fade_in':source.get('audio_fade_in',0),
                    'audio_fade_out':source.get('audio_fade_out',0)}
        validate_clip(new_clip,media)
        backup = copy.deepcopy(PROJECT)
        history = MANAGER.capture()
        try:
            PROJECT['media'].append(media)
            PROJECT['clips'].append(new_clip)
            save()
            MANAGER.record(backup, PROJECT)
        except Exception:
            PROJECT = backup
            MANAGER.restore(history)
            raise
        return {'project':view(),'media':media,'clip':new_clip}

EVENTS = Events(sys.modules[__name__])


class Handler(BaseHTTPRequestHandler):
    server_version='LocalEditor/1.0'
    def log_message(self,*args): pass
    def local(self):
        host=self.headers.get('Host','').lower()
        port = self.server.server_port
        loopback_hosts = (f'127.0.0.1:{port}', f'localhost:{port}')
        if host not in loopback_hosts: return False
        origin=self.headers.get('Origin')
        return not origin or origin in tuple(f'http://{address}' for address in loopback_hosts)
    def respond(self, code, obj):
        data=json.dumps(obj,ensure_ascii=False).encode('utf-8')
        self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
    def do_POST(self):
        if not self.local(): return self.respond(403,{'error':'不允許的來源'})
        try:
            size=int(self.headers.get('Content-Length','0'))
            if size<=0 or size>(3_650_000 if self.path=='/api/voice-studio/action' else 1_000_000): raise ValueError('請求大小無效')
            if not self.headers.get('Content-Type','').lower().startswith('application/json'): raise ValueError('需要 JSON')
            d=json.loads(self.rfile.read(size)); path=urlparse(self.path).path
            if path=='/api/control-mode': result=ride_connection.save_mode(d.get('mode'))
            elif path=='/api/import': result=import_media(d.get('path'),d)
            elif path=='/api/transition-assets': result=create_transition_asset(d)
            elif path=='/api/ride-templates/import':
                file, name = ride_templates.asset(d.get('id'))
                result=import_media(str(file),d,display_name=name)
            elif path=='/api/public-assets/search': result=public_library.search(d.get('query'),d.get('kind','all'),d.get('limit',10))
            elif path=='/api/public-assets/download': result=import_public_asset(d)
            elif path=='/api/spotdl/download': result=spotify_assets.download_track(d.get('url'))
            elif path=='/api/spotdl/import': result=import_spotdl_track(d)
            elif path=='/api/media/import-folder': result=import_media_folder(d)
            elif path=='/api/media/screen': result=screen_media(d)
            elif path=='/api/media/analyze': result=begin_media_analysis(d)
            elif path=='/api/media/analyze-continuous': result=begin_continuous_analysis(d)
            elif path=='/api/media/analysis/save': result=save_media_analysis(d)
            elif path=='/api/batch': result=batch_actions(d)
            elif path=='/api/events': result=EVENTS.action(d)
            elif path=='/api/action': result=action(d)
            elif path=='/api/projects': result=manage_projects(d)
            elif path=='/api/studio':
                result=studio.request(sys.modules[__name__],d)
                if isinstance(result,bytes):
                    self.send_response(200)
                    self.send_header('Content-Type','video/mp4')
                    self.send_header('Content-Length',str(len(result)))
                    self.send_header('Cache-Control','no-store')
                    self.end_headers()
                    return self.wfile.write(result)
            elif path=='/api/checkpoints': result=checkpoint_action(d)
            elif path=='/api/project-file': result=project_file(d)
            elif path=='/api/project-workspace': result=project_folder(d)
            elif path=='/api/pick-project-file':
                with LOCK:
                    MANAGER.check(d)
                    suggested=default_export_filename(PROJECT.get('name',''))
                result=pick_document(d.get('action'),default_export_directory(),suggested)
            elif path=='/api/voice-studio/action': result=voice_studio.act(d)
            elif path=='/api/voice/start': result=personal_voice.start(sys.modules[__name__],d)
            elif path=='/api/voice/apply': result=personal_voice.apply(sys.modules[__name__],d)
            elif path=='/api/transcription': result=new_features.begin_transcription(sys.modules[__name__],d)
            elif path=='/api/transcription/apply': result=new_features.apply_transcription(sys.modules[__name__],d)
            elif path=='/api/quality-check': result=new_features.begin_quality_check(sys.modules[__name__],d)
            elif path=='/api/subtitles': result=subtitles(d)
            elif path=='/api/audio/separate': result=begin_audio_separation(d)
            elif path=='/api/audio/add-stem': result=add_separated_stem(d)
            elif path=='/api/export': result=start_export(d.get('path'),d)
            elif path=='/api/pick-folder': result=pick_export_directory(d.get('initial_path'),d.get('purpose','export'))
            elif path=='/api/proxy':
                with LOCK: m=copy.deepcopy(find(PROJECT['media'],d.get('media_id')))
                result=proxy(m,d.get('gpu_processing',False))
            else: return self.respond(404,{'error':'找不到 API'})
            self.respond(200,result)
        except ProjectConflict as e: self.respond(409,{'error':str(e)})
        except Exception as e: self.respond(400,{'error':str(e)})
    def do_GET(self):
        if not self.local(): return self.respond(403,{'error':'不允許的來源'})
        parsed_url=urlparse(self.path)
        path=parsed_url.path
        if path.startswith(voice_studio.PREFIX): return voice_studio.serve(self,path)
        if path=='/api/voice/profile':
            return self.respond(200,personal_voice.availability())
        if path.startswith('/api/voice/'):
            try:
                with LOCK:
                    owner=MANAGER.current_id
                    if path.startswith('/api/voice/status/'):
                        return self.respond(200,personal_voice.status(path.rsplit('/',1)[1],owner))
                    if not path.startswith('/api/voice/preview/'):
                        raise ValueError('找不到旁白')
                    wav=personal_voice.preview(path.rsplit('/',1)[1],owner)
                return self.send_file(wav,ranges=True,mime='audio/wav')
            except ValueError as exc:
                return self.respond(404,{'error':str(exc)})
        if path.startswith('/api/gif-frames/'):
            parts = path.removeprefix('/api/gif-frames/').split('/')
            try:
                if len(parts) == 1:
                    return self.respond(200, gif_clip_details(parts[0]))
                if len(parts) != 2 or not parts[1].isdigit() or not 0 <= int(parts[1]) < gif_frames.MAX_FRAMES:
                    raise ValueError('找不到這一格')
                with LOCK:
                    _, media = gif_clip(parts[0])
                    source = gif_frames.local_file(media['path'])
                content = gif_frames.preview_png(source, int(parts[1]))
            except (EOFError, OSError, ValueError) as exc:
                return self.respond(404, {'error': str(exc)})
            self.send_response(200)
            self.send_header('Content-Type', 'image/png')
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            try:
                self.wfile.write(content)
            except ConnectionError:
                self.close_connection = True
            return
        if path.startswith('/api/quality-preview/'):
            try:
                preview = quality_preview_path(path.rsplit('/', 1)[1])
            except ValueError as e:
                return self.respond(404, {'error': str(e)})
            return self.send_file(preview, ranges=True, mime='video/mp4')
        if path=='/api/control-mode':
            try: return self.respond(200,ride_connection.status())
            except (OSError, ValueError, KeyError) as error: return self.respond(500,{'error':str(error)})
        if path=='/api/capabilities':
            return self.respond(200,{'personal_voice':True,'voice_studio':True,'incremental_export':True,'studio_review':True,'replace_clip_media':True,'gif_frame_edit':True,'gif_sheet_creation':True,'portrait_reframe':True,'continuous_review':True,'speech_captions':True,'caption_binding':True,'quality_check':True,'media_tags':True,'public_assets':True,'beat_markers':True,'export_audio_review':True,'editorial_screening':True,'spotdl':True,'global_grade':True,'output_rotation':True,'independent_preview':True,'text_animation':True,'text_styles':True,'text_effect_presets':True})
        if path=='/api/spotdl':
            try: return self.respond(200,spotify_assets.list_tracks())
            except (ValueError, OSError) as e: return self.respond(400,{'error':str(e)})
        if path=='/api/transcription-availability':
            return self.respond(200,new_features.availability())
        if path.startswith('/api/transcription/'):
            try: return self.respond(200,new_features.transcription_status(path.rsplit('/',1)[1]))
            except ValueError as e: return self.respond(404,{'error':str(e)})
        if path.startswith('/api/quality-check/'):
            try: return self.respond(200,new_features.quality_check_status(path.rsplit('/',1)[1]))
            except ValueError as e: return self.respond(404,{'error':str(e)})
        if path.startswith('/api/events/job/'):
            try: return self.respond(200,EVENTS.status(path.rsplit('/',1)[1]))
            except ValueError as e: return self.respond(404,{'error':str(e)})
        if path.startswith('/api/media/analysis/'):
            try: return self.respond(200,analysis_status(path.rsplit('/',1)[1]))
            except ValueError as e: return self.respond(404,{'error':str(e)})
        media_request=re.fullmatch(r'/api/media/([A-Za-z0-9_-]{1,64})/(details|thumbnail|frame|frames)',path)
        if media_request:
            ident, operation = media_request.groups()
            try:
                with LOCK:
                    media=copy.deepcopy(find(PROJECT['media'],ident))
                if operation=='details':
                    freshness=None
                    if isinstance(media.get('analysis'),dict):
                        freshness=(media['analysis'].get('source_fingerprint') == source_fingerprint(media))
                    return self.respond(200,{'media':media,'details':media_details(media),
                                             'screening':screening(media),'analysis_fresh':freshness})
                if operation=='thumbnail':
                    result=thumbnail_status(media,ffmpeg_path(),DATA)
                    if result['status']=='ready':
                        return self.send_file(Path(result['path']),mime='image/jpeg')
                    return self.respond(202 if result['status']=='running' else 400,result)
                params=parse_qs(parsed_url.query,keep_blank_values=True)
                rotation_values=params.get('rotation',['0'])
                if len(rotation_values)!=1 or rotation_values[0] not in ('0','90','180','270'):
                    raise ValueError('旋轉角度必須為 0、90、180 或 270')
                rotation=int(rotation_values[0])
                key='time' if operation=='frame' else 'times'
                values=params.get(key,[])
                if len(values)!=1:
                    raise ValueError('請提供時間點')
                entries=values[0].split(',') if operation=='frames' else values
                if not 1<=len(entries)<=8:
                    raise ValueError('每次須提供 1 至 8 個時間點')
                frames=[]
                for raw in entries:
                    try: seconds=float(raw)
                    except (ValueError,TypeError): raise ValueError('時間點無效')
                    result=extract_frame(media,seconds,ffmpeg_path(),DATA,rotation=rotation)
                    if operation=='frame':
                        return self.send_file(Path(result['path']),mime='image/jpeg')
                    query=urlencode({'time':result['time'],'rotation':rotation})
                    frames.append({'time':result['time'],'width':result['width'],'height':result['height'],
                                   'using_proxy':result.get('using_proxy',False),
                                   'url':f'/api/media/{ident}/frame?{query}'})
                return self.respond(200,{'media_id':ident,'frames':frames})
            except (ValueError,RuntimeError,OSError,TypeError) as e:
                return self.respond(400,{'error':str(e)})
        if path=='/api/export-options':
            try: return self.respond(200,export_capabilities(ffmpeg_path()))
            except (ValueError, RuntimeError) as e: return self.respond(400,{'error':str(e)})
        if path=='/api/export-defaults':
            with LOCK: name=PROJECT.get('name','')
            try:
                directory=default_export_directory()
            except ValueError:
                directory=''
            return self.respond(200,{'directory':directory,'filename':default_export_filename(name)})
        if path=='/api/project-workspace':
            with LOCK:
                ident,name = MANAGER.current_id,PROJECT['name']
            try:
                return self.respond(200,dict(project_workspace.location(DATA,ident,name),project_id=ident))
            except (ValueError,OSError) as exc:
                return self.respond(400,{'error':str(exc)})
        if path=='/api/project':
            with LOCK: return self.respond(200,project_sync_view(parse_qs(parsed_url.query)))
        if path=='/api/checkpoints':
            with LOCK:
                return self.respond(200,{'project_id':MANAGER.current_id,'checkpoints':list_checkpoints(DATA,MANAGER.current_id)})
        if path=='/api/projects':
            with LOCK: return self.respond(200,MANAGER.list(PROJECT))
        if path=='/api/export':
            with LOCK: return self.respond(200,dict(EXPORT))
        if path=='/api/health': return self.respond(200,{'ok':True})
        if path.startswith('/api/waveform/'):
            try:
                with LOCK: m=copy.deepcopy(find(PROJECT['media'],path.rsplit('/',1)[1]))
                return self.respond(200,waveform_status(m,ffmpeg_path()))
            except (ValueError,OSError) as e: return self.respond(400,{'error':str(e)})
        if path.startswith('/api/audio/separate/'):
            try: return self.respond(200,separation_status(path.rsplit('/',1)[1]))
            except ValueError as e: return self.respond(404,{'error':str(e)})
        if path=='/api/fonts':
            fonts = available_fonts()
            with LOCK:
                active_texts = {'texts': list(PROJECT['texts'])}
            return self.respond(200, {'fonts': fonts, 'used_font_ids': used_font_ids(DATA, fonts, active_texts)})
        if path=='/api/bundled-assets':
            try: return self.respond(200,catalog())
            except (ValueError, OSError) as e: return self.respond(400,{'error':str(e)})
        if path=='/api/ride-templates':
            try:
                catalogue = ride_templates.catalogue()
                by_id = {f'ride-{p.number:02}':p for p in transition_assets.PRESETS}
                for item in catalogue['items']:
                    preset = by_id.get(item['id'])
                    if preset:
                        item['preset_key'] = preset.key
                        item['source_count'] = len(preset.clips)
                        if item['kind'] == 'matte':
                            item['raw_available'] = item['available']
                            item['available'] = transition_assets.matte_playback.movie(preset.key).is_file()
                            item['preview'] = '/mattes/' + preset.key + '.mp4'
                        try: _, item['component_name'] = transition_assets.component(preset)
                        except ValueError: item['component_name'] = None
                return self.respond(200,catalogue)
            except (ValueError, OSError) as e: return self.respond(400,{'error':str(e)})
        if path.startswith('/api/ride-templates/'):
            try:
                file, _ = ride_templates.asset(path.removeprefix('/api/ride-templates/'))
                return self.send_file(file,ranges=True)
            except (ValueError, OSError) as e: return self.respond(404,{'error':str(e)})
        if path.startswith('/api/bundled-sound/'):
            try: return self.send_file(sound_path(path.rsplit('/',1)[1]), ranges=True)
            except (ValueError, OSError) as e: return self.respond(404,{'error':str(e)})
        if path=='/api/master-lut':
            with LOCK:
                lut_path = PROJECT.get('global_grade', {}).get('lut_path', '')
                query = parse_qs(parsed_url.query, keep_blank_values=True)
                if query and (query.get('project') != [MANAGER.current_id] or query.get('path') != [lut_path]):
                    return self.respond(409, {'error':'預覽的專案或 LUT 已變更'})
            try:
                return self.respond(200, load_cube(lut_path))
            except (ValueError, OSError) as error:
                return self.respond(400, {'error':str(error)})
        if path=='/api/luts': return self.respond(200,preset_list())
        if path.startswith('/api/lut/'):
            try:
                with LOCK:
                    clip=copy.deepcopy(find(PROJECT['clips'],path.rsplit('/',1)[1]))
                return self.respond(200,load_cube(clip.get('lut_path','')))
            except (ValueError, OSError) as e:
                return self.respond(400,{'error':str(e)})
        if path.startswith('/api/font/'):
            try: file=font_path(path.rsplit('/',1)[1])
            except ValueError as e: return self.respond(404,{'error':str(e)})
            return self.send_file(file, mime='font/collection' if file.suffix.lower()=='.ttc' else 'font/ttf')
        if path.startswith('/api/proxy/'):
            try:
                with LOCK:
                    media = dict(find(PROJECT['media'],path.rsplit('/',1)[1]))
                status = PROXY_STORE.status(media)
                return self.respond(200, {k:v for k,v in status.items() if k != 'path'})
            except (ValueError, OSError) as e:
                return self.respond(404, {'error':str(e)})
        if path.startswith('/api/preview/'):
            try:
                ident=path.rsplit('/',1)[1]
                with LOCK:
                    m=dict(find(PROJECT['media'],ident))
                p=PROXY_STORE.status(m)
                if not Path(m['path']).is_file():
                    return self.respond(404,{'error':'找不到素材檔案'})
                if p['status']!='ready':
                    return self.respond(409,{'error':'預覽尚未就緒，請重新準備預覽'})
                file=Path(p['path'])
            except Exception as e: return self.respond(404,{'error':str(e)})
            return self.send_file(file, ranges=True, mime='video/mp4')
        if path.startswith('/api/media/'):
            try:
                with LOCK: media=find(PROJECT['media'],path.rsplit('/',1)[1]); file=Path(media['path'])
            except Exception as e: return self.respond(404,{'error':str(e)})
            return self.send_file(file, ranges=True)
        relative=unquote(path.lstrip('/')) or 'index.html'
        root=(ROOT/'frontend').resolve(); file=(root/relative).resolve()
        if not file.is_relative_to(root) or not file.is_file(): return self.respond(404,{'error':'找不到檔案'})
        return self.send_file(file)
    def send_file(self,file,ranges=False,mime=None):
        # Open before sending headers: a missing or inaccessible file can still
        # receive a useful error response. Once streaming begins, the browser
        # may cancel the request while seeking; do not attempt a second reply.
        try:
            f=file.open('rb')
        except OSError as e:
            return self.respond(404,{'error':str(e)})
        with f:
            try:
                size=os.fstat(f.fileno()).st_size; start=0;end=size-1; code=200
                value=self.headers.get('Range') if ranges else None
                if value:
                    m=re.fullmatch(r'bytes=(\d*)-(\d*)',value)
                    if not m or (not m.group(1) and not m.group(2)):
                        self.send_response(416);self.send_header('Content-Range',f'bytes */{size}');self.end_headers();return
                    if not m.group(1): start=max(0,size-int(m.group(2)))
                    else: start=int(m.group(1));end=min(size-1,int(m.group(2))) if m.group(2) else size-1
                    if start>=size or end<start:
                        self.send_response(416);self.send_header('Content-Range',f'bytes */{size}');self.end_headers();return
                    code=206
                self.send_response(code); self.send_header('Content-Type',mime or mimetypes.guess_type(str(file))[0] or 'application/octet-stream')
                self.send_header('Content-Length',str(end-start+1));self.send_header('Accept-Ranges','bytes');self.send_header('Cache-Control','no-store')
                if code==206:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
                self.end_headers()
                f.seek(start); remaining=end-start+1
                while remaining:
                    chunk=f.read(min(1024*256,remaining))
                    if not chunk:break
                    self.wfile.write(chunk);remaining-=len(chunk)
            except (ConnectionError, TimeoutError):
                self.close_connection=True

if __name__=='__main__':
    print('本機編輯器：http://127.0.0.1:17865',flush=True)
    ThreadingHTTPServer(('127.0.0.1',17865),Handler).serve_forever()
