"""Local-only MCP tools for the Ride Editor HTTP service.

Start the editor first. This process communicates with the editor over
127.0.0.1. Project metadata and analysis results are returned to the MCP
client; frame return is disabled by default because a client may be remote.
"""

from __future__ import annotations

import json
import math
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import ProxyHandler, Request, build_opener

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.utilities.types import Image
from mcp.types import ImageContent, TextContent, ToolAnnotations

server = MCPServer("Ride Editor")
_READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
from ride_connection import BASE_URL
_LOCAL_OPENER = build_opener(ProxyHandler({}))


def _request(method: str, endpoint: str, payload: dict[str, Any] | None = None, timeout: int = 15) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = Request(BASE_URL + endpoint, data=data, headers=headers, method=method)
    try:
        with _LOCAL_OPENER.open(request, timeout=timeout) as response:
            result = json.load(response)
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise ToolError(f"Editor rejected the request ({exc.code}): {body}") from exc
    except (URLError, TimeoutError) as exc:
        raise ToolError("Cannot connect to the local editor at 127.0.0.1:17866. Start the editor first.") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ToolError("The service on the editor port returned invalid JSON. Make sure the editor is running.") from exc
    if not isinstance(result, dict):
        raise ToolError("Editor returned an unexpected response")
    return result



@server.tool()
def apply_edit_plan(operations: list[dict[str, Any]], project_id: str, revision: int) -> dict[str, Any]:
    """Apply ordered timeline edits as one undoable change. Returns IDs and timing."""
    return _request("POST", "/api/batch", dict(operations=operations, project_id=project_id, revision=revision), timeout=60)


@server.tool()
def footage_events(action: str, media_id: str, project_id: str, revision: int | None = None,
                   event_id: str | None = None, changes: dict[str, Any] | None = None,
                   start: float | None = None, track: int | None = None) -> dict[str, Any]:
    """Scan, list, update, delete or add_clip using automatically found source events."""
    args = {k:v for k,v in locals().items() if v is not None}
    return _request("POST", "/api/events", args)


@server.tool(annotations=_READ_ONLY)
def footage_event_status(job_id: str) -> dict[str, Any]:
    """Poll one event scan until completed or failed."""
    return _request("GET", "/api/events/job/" + quote(job_id,safe=""))


def _action(action: str, **params: Any) -> dict[str, Any]:
    return _request("POST", "/api/action", {"action": action, **params})


def _guard(project_id: str | None, revision: int | None) -> dict[str, Any]:
    return {k: v for k, v in {"project_id": project_id, "revision": revision}.items() if v is not None}


def _require_capability(name: str) -> None:
    try:
        supported = _request("GET", "/api/capabilities").get(name) is True
    except ToolError as exc:
        raise ToolError("The editor service is an older version. Restart it before using the requested tools.") from exc
    if not supported:
        raise ToolError("The editor service does not support this feature. Restart it before using the requested tools.")


@server.tool(annotations=_READ_ONLY)
def get_project() -> dict[str, Any]:
    """Inspect the current project, media library, timeline, text, and duration in seconds."""
    return _request("GET", "/api/project")


@server.tool()
def import_media(path: str, project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Add a local video, image, or audio file by absolute path; source files stay in place."""
    return _request("POST", "/api/import", {"path": path, **_guard(project_id, revision)})


@server.tool()
def search_public_assets(query: str, kind: str = 'image', limit: int = 12) -> dict[str, Any]:
    """Search Wikimedia Commons using ONLY the provided query text. The query is sent to Wikimedia; private media is not uploaded. Inspect each source page and license; metadata may be incomplete."""
    _require_capability('public_assets')
    return _request('POST', '/api/public-assets/search', {'query':query, 'kind':kind, 'limit':limit})


@server.tool()
def import_public_asset(page_id: int, project_id: str, revision: int) -> dict[str, Any]:
    """Download a selected public Commons file locally and add it to the current project. Review its original page and rights before use. This may take several minutes."""
    _require_capability('public_assets')
    return _request('POST', '/api/public-assets/download', {'page_id':page_id, 'project_id':project_id, 'revision':revision}, timeout=600)


@server.tool(annotations=_READ_ONLY)
def list_spotdl_tracks() -> dict[str, Any]:
    """List MP3s in the local spotDL folder and flag available timed LRC lyrics."""
    _require_capability('spotdl')
    return _request('GET', '/api/spotdl')


@server.tool()
def download_spotdl_track(url: str) -> dict[str, Any]:
    """Fetch a single public Spotify track via installed spotDL or reuse a local copy.

    Only the URL is used for online lookup. Music and available LRC stay in the
    local spotDL folder. Import into a project separately with import_spotdl_track.
    """
    _require_capability('spotdl')
    return _request('POST', '/api/spotdl/download', {'url': url}, timeout=180)


@server.tool()
def import_spotdl_track(filename: str, project_id: str, revision: int,
                        start: float = 0, add_to_timeline: bool = True) -> dict[str, Any]:
    """Import a filename from list_spotdl_tracks; optionally add music and bound lyrics to the timeline.

    Start is measured in timeline seconds. Use the current project ID and revision.
    """
    _require_capability('spotdl')
    result = _request('POST', '/api/spotdl/import', {
        'filename': filename, 'project_id': project_id, 'revision': revision,
        'start': start, 'add_to_timeline': add_to_timeline,
    })
    project = result.pop('project')
    return {**result, 'project_id': project['_project_id'], 'revision': project['_revision']}


@server.tool()
def import_media_folder(path: str, project_id: str | None = None,
                        revision: int | None = None) -> dict[str, Any]:
    """Import supported local media from one folder, report per-file failures and skip DJI LRF proxies."""
    return _request("POST", "/api/media/import-folder", {"path": path, **_guard(project_id, revision)})


@server.tool(annotations=_READ_ONLY)
def get_media_details(media_id: str) -> dict[str, Any]:
    """Inspect a media asset's duration, local metadata, screening mark, rating, classification tags and source in/out."""
    return _request("GET", "/api/media/" + quote(media_id, safe="") + "/details")


@server.tool()
def mark_media(media_id: str, verdict: str | None = None, rating: int | None = None,
               source_in: float | None = None, source_out: float | None = None,
               note: str | None = None, tags: list[str] | None = None,
               project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Mark an asset, set a source range and reason, or replace its whole-file classification tags (empty list clears)."""
    if tags is not None:
        _require_capability("media_tags")
    else:
        # A pre-tag editor reconstructs screening on every write and would
        # silently discard tags saved by a newer version. Inspect raw project
        # metadata, then pin the write to the same project and revision.
        capabilities = _request("GET", "/api/capabilities")
        if capabilities.get("media_tags") is not True:
            project = _request("GET", "/api/project")
            if not isinstance(project.get("_project_id"), str) or type(project.get("_revision")) is not int:
                raise ToolError("Cannot verify this older editor's project version; restart the updated editor")
            if project_id is not None and project_id != project.get("_project_id"):
                raise ToolError("Project has changed; refresh before screening media")
            if revision is not None and revision != project.get("_revision"):
                raise ToolError("Project has changed; refresh before screening media")
            media = next((m for m in project.get("media", []) if m.get("id") == media_id), None)
            if media and (media.get("screening") or {}).get("tags"):
                raise ToolError("This media has classification tags; restart the updated editor before changing its screening")
            if project_id is None: project_id = project.get("_project_id")
            if revision is None: revision = project.get("_revision")
    changes = {k: v for k, v in {"verdict": verdict, "rating": rating,
               "source_in": source_in, "source_out": source_out, "note": note, "tags": tags}.items() if v is not None}
    if not changes:
        raise ToolError("Provide at least one screening property")
    return _request("POST", "/api/media/screen", {"media_id": media_id, "changes": changes,
                    **_guard(project_id, revision)})


@server.tool()
def start_footage_analysis(media_id: str, include_descriptions: bool = False,
                           project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Start local candidate screening; poll footage_analysis_status and optionally save the result.

    Sampling and optional Qwen vision run on this computer. This tool returns only
    candidate times, numbers and text, never image bytes. Measurements are sparse
    samples, not guarantees of stability, quality or interesting content.
    """
    return _request("POST", "/api/media/analyze", {"media_id": media_id,
                    "include_descriptions": include_descriptions, **_guard(project_id, revision)})


@server.tool(annotations=_READ_ONLY)
def footage_analysis_status(job_id: str) -> dict[str, Any]:
    """Read a local footage-analysis job's progress, candidates and optional text descriptions."""
    return _request("GET", "/api/media/analysis/" + quote(job_id, safe=""))


@server.tool()
def start_continuous_footage_analysis(media_id: str, start: float, end: float,
                                      sample_fps: int = 8, project_id: str | None = None,
                                      revision: int | None = None, spatial_scope: str = 'full') -> dict[str, Any]:
    """Start a bounded local-only interval check; poll footage_analysis_status.

    Use source-relative seconds, up to 30 seconds per job. Only numeric metrics,
    timestamps and caveats are returned; original footage and sampled frames do
    not leave this computer. Sampled edge detail and global image movement are
    approximate: low texture, subject motion, cuts, frame interpolation, variable
    source timing and low light can mislead. spatial_scope='portrait_center'
    inspects only the source's central 9:16 crop, matching source preview; it
    does not follow subjects or a timeline clip's custom reframing. 'full' is
    the default. The metrics cannot judge sharpness, camera
    shake, the subject, occlusion, or whether a moment is visually interesting.
    """
    return _request("POST", "/api/media/analyze-continuous", {"media_id": media_id,
                    "start": start, "end": end, "sample_fps": sample_fps, "spatial_scope": spatial_scope,
                    **_guard(project_id, revision)})


@server.tool()
def save_footage_analysis(media_id: str, job_id: str, project_id: str | None = None,
                          revision: int | None = None) -> dict[str, Any]:
    """Save completed candidate ranges to their source media in the current project as one undoable edit."""
    return _request("POST", "/api/media/analysis/save", {"media_id": media_id, "job_id": job_id,
                    **_guard(project_id, revision)})


@server.tool(annotations=_READ_ONLY)
def list_checkpoints() -> dict[str, Any]:
    """List saved checkpoints for the current project."""
    return _request("GET", "/api/checkpoints")


@server.tool()
def create_checkpoint(label: str, project_id: str, revision: int) -> dict[str, Any]:
    """Save a persistent snapshot before edits. Project identity and revision must be current."""
    return _request("POST", "/api/checkpoints", {"action": "create", "label": label,
                    "project_id": project_id, "revision": revision})


@server.tool(annotations=_READ_ONLY)
def compare_checkpoint(checkpoint_id: str, project_id: str, revision: int) -> dict[str, Any]:
    """Compare all changes since a checkpoint, including both user and AI edits."""
    return _request("POST", "/api/checkpoints", {"action": "compare", "checkpoint_id": checkpoint_id,
                    "project_id": project_id, "revision": revision})


@server.tool()
def restore_checkpoint(checkpoint_id: str, project_id: str, revision: int) -> dict[str, Any]:
    """Restore a reviewed checkpoint as one undoable edit; this changes the current project."""
    return _request("POST", "/api/checkpoints", {"action": "restore", "checkpoint_id": checkpoint_id,
                    "project_id": project_id, "revision": revision})


@server.tool()
def delete_checkpoint(checkpoint_id: str, project_id: str, revision: int) -> dict[str, Any]:
    """Delete one saved checkpoint permanently when the user specifically requests its removal."""
    return _request("POST", "/api/checkpoints", {"action": "delete", "checkpoint_id": checkpoint_id,
                    "project_id": project_id, "revision": revision})


@server.tool()
def inspect_media_frames(media_id: str, times: list[float] | None = None,
                         rotation: int = 0) -> list[TextContent | ImageContent]:
    """Return 1–8 time-labelled local preview images for visual footage screening.

    Times are seconds in the source. By default sample 20%, 50%, and 80%.
    Rotation adds 0, 90, 180 or 270 degrees clockwise after media orientation metadata.
    Frame return is disabled by default. With explicit user consent, set
    RIDE_EDITOR_ALLOW_FRAME_RETURN=user-consented to allow image return.
    Returned frames are sent to the MCP client, which may transmit them to a
    cloud model service. This server cannot verify client locality or prevent
    downstream transmission. The legacy local-client-only value remains accepted
    and does not verify that the client is offline.
    Prefer the text-only local analysis tools when footage must remain local.
    """
    if os.environ.get("RIDE_EDITOR_ALLOW_FRAME_RETURN") not in ("user-consented", "local-client-only"):
        raise ToolError(
            "Frame return is disabled in local-processing mode. Use the local "
            "editor preview or text-only footage analysis; image frames are not "
            "sent to this MCP client."
        )
    asset = quote(media_id, safe="")
    info = _request("GET", "/api/media/" + asset + "/details")
    if info["media"].get("type") == "audio":
        raise ToolError("Audio assets have no video frames")
    length = float(info["media"]["duration"])
    if times is None:
        times = [0.0] if info["media"].get("type") == "image" else [length * ratio for ratio in (0.2, 0.5, 0.8)]
    if not 1 <= len(times) <= 8 or any(not math.isfinite(t) or t < 0 for t in times):
        raise ToolError("Provide 1–8 finite, nonnegative source times")
    if info["media"].get("type") == "image" and any(t != 0 for t in times):
        raise ToolError("Still images can only be sampled at time 0")
    if info["media"].get("type") == "video" and any(t >= length for t in times):
        raise ToolError("Frame times must be earlier than the video duration")
    if rotation not in (0, 90, 180, 270):
        raise ToolError("Rotation must be 0, 90, 180 or 270 degrees")
    blocks: list[TextContent | ImageContent] = []
    for time_sec in times:
        query = urlencode({"time": f"{time_sec:.3f}", "rotation": rotation})
        request = Request(BASE_URL + "/api/media/" + asset + "/frame?" + query,
                          headers={"Accept": "image/jpeg"})
        try:
            with _LOCAL_OPENER.open(request, timeout=60) as response:
                if response.headers.get_content_type() != "image/jpeg":
                    raise ToolError("Frame endpoint did not return a JPEG")
                data = response.read(4_000_001)
                if len(data) > 4_000_000: raise ToolError("Preview image exceeds size limit")
        except (HTTPError, URLError, TimeoutError) as exc:
            raise ToolError(f"Unable to read preview frame at {time_sec:.3f} s: {exc}") from exc
        blocks.extend([TextContent(type="text", text=f"{time_sec:.3f} s; clockwise rotation {rotation}°"),
                       Image(data=data, format="jpeg").to_image_content()])
    return blocks


@server.tool()
def add_clip(media_id: str, start: float | None = None, source_in: float = 0,
             source_out: float | None = None, track: int | None = None,
             volume: float = 1, project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Add media to the timeline. Times are seconds; source_out defaults to the file duration.

    Use an imported audio media ID to add music or sound, typically on track 1.
    The source is not modified; tracks are numbered 0 through 9.
    """
    payload: dict[str, Any] = {"media_id": media_id, "in": source_in, "volume": volume}
    if start is not None:
        payload["start"] = start
    if track is not None:
        payload["track"] = track
    if source_out is not None:
        payload["out"] = source_out
    return _action("add_clip", **payload, **_guard(project_id, revision))


@server.tool()
def update_clip(clip_id: str, start: float | None = None, source_in: float | None = None,
                source_out: float | None = None, track: int | None = None,
                rotation: int | None = None, volume: float | None = None,
                lut_path: str | None = None, lut_intensity: float | None = None,
                speed: float | None = None, brightness: float | None = None,
                contrast: float | None = None, saturation: float | None = None,
                audio_fade_in: float | None = None, audio_fade_out: float | None = None,
                video_fade_in: float | None = None, video_fade_out: float | None = None,
                transition_in: float | None = None, denoise: float | None = None,
                normalize: bool | None = None, playback_mode: str | None = None,
                freeze_duration: float | None = None, keyframes: list[dict[str, float]] | None = None,
                speed_curve: list[dict[str, float]] | None = None,
                reframe_x: float | None = None, reframe_y: float | None = None,
                project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Edit a clip. Time and fade values are seconds; speed is 0.25–4 and LUT strength is 0–1.

    Video fades transition to/from black. For a cross-dissolve, overlap two clips on the
    same track and set transition_in on the later clip. An empty LUT path clears the LUT.
    Playback modes are normal, reverse and freeze. Keyframes are clip-relative times
    with normalized x/y offsets and opacity. Speed-curve points have source-relative
    time and speed; audio pitch changes along the curve. reframe_x and reframe_y
    move the entire clip by a fraction of the project canvas (-0.5 to 0.5),
    without moving subtitles; these values persist and affect every output aspect.
    """
    if reframe_x is not None or reframe_y is not None:
        _require_capability("portrait_reframe")
    changes = {k: v for k, v in {"start": start, "in": source_in, "out": source_out,
                                  "track": track, "rotation": rotation, "volume": volume,
                                  "lut_path": lut_path, "lut_intensity": lut_intensity,
                                  "speed": speed, "brightness": brightness,
                                  "contrast": contrast, "saturation": saturation,
                                  "audio_fade_in": audio_fade_in, "audio_fade_out": audio_fade_out,
                                  "video_fade_in": video_fade_in, "video_fade_out": video_fade_out,
                                  "transition_in": transition_in, "denoise": denoise,
                                  "normalize": normalize, "playback_mode": playback_mode,
                                  "freeze_duration": freeze_duration, "keyframes": keyframes,
                                  "speed_curve": speed_curve, "reframe_x": reframe_x,
                                  "reframe_y": reframe_y}.items() if v is not None}
    if not changes:
        raise ToolError("Provide at least one clip property to update")
    return _action("update_clip", clip_id=clip_id, changes=changes, **_guard(project_id, revision))


@server.tool()
def split_clip(clip_id: str, at: float, project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Split a timeline clip at an absolute timeline time in seconds."""
    return _action("split", clip_id=clip_id, at=at, **_guard(project_id, revision))


@server.tool()
def delete_clip(clip_id: str, project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Remove one timeline clip without deleting its source file."""
    return _action("delete_clip", clip_id=clip_id, **_guard(project_id, revision))


@server.tool()
def add_text(text: str, start: float, duration: float, x: float = 0.5, y: float = 0.2,
             size: int = 48, color: str = "#ffffff", font_id: str = "msjh",
             outline_width: int = 2, outline_color: str = "#000000",
             box_color: str = "#000000", box_opacity: float = 0,
             project_id: str | None = None, revision: int | None = None,
             shadow_enabled: bool = False, shadow_color: str = "#000000",
             shadow_opacity: float = .6, shadow_blur: float = 2,
             shadow_offset_x: float = 2, shadow_offset_y: float = 2,
             shadow_layers: int = 1) -> dict[str, Any]:
    """Add a text overlay for a time range. x and y are normalized 0–1 positions."""
    return _action("add_text", text=text, start=start, duration=duration, x=x, y=y, size=size, color=color,
                   font_id=font_id, outline_width=outline_width, outline_color=outline_color,
                   box_color=box_color, box_opacity=box_opacity, shadow_enabled=shadow_enabled,
                   shadow_color=shadow_color, shadow_opacity=shadow_opacity, shadow_blur=shadow_blur,
                   shadow_offset_x=shadow_offset_x, shadow_offset_y=shadow_offset_y, shadow_layers=shadow_layers,
                   **_guard(project_id, revision))


@server.tool()
def update_text(text_id: str, text: str | None = None, start: float | None = None,
                duration: float | None = None, x: float | None = None, y: float | None = None,
                size: int | None = None, color: str | None = None, font_id: str | None = None,
                outline_width: int | None = None, outline_color: str | None = None,
                box_color: str | None = None, box_opacity: float | None = None,
                project_id: str | None = None, revision: int | None = None,
                shadow_enabled: bool | None = None, shadow_color: str | None = None,
                shadow_opacity: float | None = None, shadow_blur: float | None = None,
                shadow_offset_x: float | None = None, shadow_offset_y: float | None = None,
                shadow_layers: int | None = None) -> dict[str, Any]:
    """Update a text overlay; omitted fields are unchanged."""
    changes = {k: v for k, v in {"text": text, "start": start, "duration": duration,
                                  "x": x, "y": y, "size": size, "color": color, "font_id": font_id,
                                  "outline_width": outline_width, "outline_color": outline_color,
                                  "box_color": box_color, "box_opacity": box_opacity,
                                  "shadow_enabled": shadow_enabled, "shadow_color": shadow_color,
                                  "shadow_opacity": shadow_opacity, "shadow_blur": shadow_blur,
                                  "shadow_offset_x": shadow_offset_x, "shadow_offset_y": shadow_offset_y,
                                  "shadow_layers": shadow_layers}.items() if v is not None}
    if not changes:
        raise ToolError("Provide at least one text property to update")
    return _action("update_text", text_id=text_id, changes=changes, **_guard(project_id, revision))


@server.tool()
def bind_caption(text_id: str, clip_id: str | None, project_id: str, revision: int) -> dict[str, Any]:
    """Bind a caption to a clip, or pass null to detach. The caption must fit inside the clip."""
    _require_capability('caption_binding')
    return _action('update_text', text_id=text_id, changes={'bind_clip_id': clip_id}, project_id=project_id, revision=revision)


@server.tool(annotations=_READ_ONLY)
def local_transcription_availability() -> dict[str, Any]:
    """Check availability of the local speech model; no download or media processing."""
    return _request('GET', '/api/transcription-availability')


@server.tool()
def start_local_transcription(clip_id: str, project_id: str, revision: int, device: str = 'cpu') -> dict[str, Any]:
    """Transcribe a timeline clip locally. Poll and review before applying; no cloud processing."""
    _require_capability('speech_captions')
    return _request('POST', '/api/transcription', {'clip_id':clip_id, 'project_id':project_id, 'revision':revision, 'device':device})


@server.tool(annotations=_READ_ONLY)
def local_transcription_status(job_id: str) -> dict[str, Any]:
    """Get local speech job status and transcript. Transcript text is returned to this MCP client."""
    return _request('GET', '/api/transcription/' + quote(job_id, safe=''))


@server.tool()
def apply_local_transcription(job_id: str, segments: list[dict[str, Any]], project_id: str, revision: int) -> dict[str, Any]:
    """Add reviewed transcription segments to the original clip; source timestamps are in seconds."""
    return _request('POST', '/api/transcription/apply', {'job_id':job_id, 'segments':segments, 'project_id':project_id, 'revision':revision})


@server.tool()
def start_export_quality_check(project_id: str, revision: int) -> dict[str, Any]:
    """Analyze a temporary local preview for candidate visual and subtitle issues before export."""
    _require_capability('quality_check')
    return _request('POST', '/api/quality-check', {'project_id':project_id, 'revision':revision})


@server.tool(annotations=_READ_ONLY)
def export_quality_check_status(job_id: str) -> dict[str, Any]:
    """Get suspected issue times from a local preview; verify findings by watching the edit."""
    return _request('GET', '/api/quality-check/' + quote(job_id, safe=''))


@server.tool()
def update_texts_shadow(shadow_enabled: bool | None = None, shadow_color: str | None = None,
                        shadow_opacity: float | None = None, shadow_blur: float | None = None,
                        shadow_offset_x: float | None = None, shadow_offset_y: float | None = None,
                        auto_contrast: bool = False, project_id: str | None = None,
                        revision: int | None = None, text_color: str | None = None,
                        clear_outline: bool = False, clear_background: bool = False,
                        shadow_layers: int | None = None) -> dict[str, Any]:
    """Set shadow styles on all captions as one undoable edit.

    With auto_contrast, light captions get a dark shadow and dark captions a
    light shadow at half opacity. Existing captions are never uploaded.
    """
    changes={k:v for k,v in {'shadow_enabled':shadow_enabled, 'shadow_color':shadow_color,
                             'shadow_opacity':shadow_opacity, 'shadow_blur':shadow_blur,
                             'shadow_offset_x':shadow_offset_x, 'shadow_offset_y':shadow_offset_y,
                             'shadow_layers':shadow_layers}.items()
             if v is not None}
    if not changes and not auto_contrast and text_color is None and not clear_outline and not clear_background:
        raise ToolError('Provide at least one shadow property to update')
    return _action('update_texts_shadow', changes=changes, auto_contrast=auto_contrast,
                   text_color=text_color, clear_outline=clear_outline, clear_background=clear_background,
                   **_guard(project_id, revision))


@server.tool()
def delete_text(text_id: str, project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Remove a text overlay from the timeline."""
    return _action("delete_text", text_id=text_id, **_guard(project_id, revision))


@server.tool(annotations=_READ_ONLY)
def list_fonts() -> dict[str, Any]:
    """List available local fonts and font IDs for text overlays."""
    return _request("GET", "/api/fonts")


@server.tool(annotations=_READ_ONLY)
def list_luts() -> dict[str, Any]:
    """List built-in local .cube LUT presets for clip color grading."""
    return _request("GET", "/api/luts")


@server.tool(annotations=_READ_ONLY)
def list_projects() -> dict[str, Any]:
    """List locally saved editor projects and identify the current project."""
    return _request("GET", "/api/projects")


@server.tool()
def new_project(name: str = "我的影片", project_id: str | None = None,
                revision: int | None = None) -> dict[str, Any]:
    """Create a new local project. Optional project_id and revision prevent stale switches."""
    payload = {"action": "new", "name": name}
    if project_id is not None: payload["project_id"] = project_id
    if revision is not None: payload["revision"] = revision
    return _request("POST", "/api/projects", payload)


@server.tool()
def open_project(id: str, project_id: str | None = None,
                 revision: int | None = None) -> dict[str, Any]:
    """Switch to a saved local project by ID. Optional current identity/version protect against stale switches."""
    payload = {"action": "open", "id": id}
    if project_id is not None: payload["project_id"] = project_id
    if revision is not None: payload["revision"] = revision
    return _request("POST", "/api/projects", payload)


@server.tool()
def save_project_as(name: str, project_id: str | None = None,
                    revision: int | None = None) -> dict[str, Any]:
    """Save a copy of the current project under a new name and switch to it."""
    payload = {"action": "save_as", "name": name}
    if project_id is not None: payload["project_id"] = project_id
    if revision is not None: payload["revision"] = revision
    return _request("POST", "/api/projects", payload)


@server.tool()
def export_project_file(path: str, project_id: str | None = None,
                        revision: int | None = None) -> dict[str, Any]:
    """Write the current project to a new local JSON file; media remain at their original paths."""
    return _request("POST", "/api/project-file", {"action": "export", "path": path,
                    **_guard(project_id, revision)})


@server.tool()
def import_project_file(path: str, project_id: str | None = None,
                        revision: int | None = None) -> dict[str, Any]:
    """Import a local project JSON as a separate project and switch to it; report missing media."""
    return _request("POST", "/api/project-file", {"action": "import", "path": path,
                    **_guard(project_id, revision)})


@server.tool()
def undo(project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Undo one project edit. History is in memory and resets on project switch or service restart."""
    return _action("undo", **{k: v for k, v in {"project_id": project_id, "revision": revision}.items() if v is not None})


@server.tool()
def redo(project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Redo one undone project edit; optional identity/version prevent stale actions."""
    return _action("redo", **{k: v for k, v in {"project_id": project_id, "revision": revision}.items() if v is not None})


@server.tool()
def import_subtitles(path: str, project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Import local SRT captions into the timeline as text. Existing text is retained."""
    payload = {"action": "import", "path": path}
    if project_id is not None: payload["project_id"] = project_id
    if revision is not None: payload["revision"] = revision
    return _request("POST", "/api/subtitles", payload)


@server.tool()
def export_subtitles(path: str, project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Export current timeline text as UTF-8 SRT at a new local path without overwriting."""
    payload = {"action": "export", "path": path}
    if project_id is not None: payload["project_id"] = project_id
    if revision is not None: payload["revision"] = revision
    return _request("POST", "/api/subtitles", payload)


@server.tool()
def configure_project(name: str | None = None, width: int | None = None,
                      height: int | None = None, fps: int | None = None,
                      project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Change project name or export dimensions and frame rate; omit fields to keep them."""
    changes = {k: v for k, v in {"name": name, "width": width, "height": height, "fps": fps}.items() if v is not None}
    if not changes:
        raise ToolError("Provide at least one project setting")
    return _action("settings", **changes, **_guard(project_id, revision))


@server.tool()
def start_export(path: str, project_id: str | None = None, revision: int | None = None,
                 codec: str | None = None, bitrate_kbps: int | None = None,
                 range_start: float | None = None, range_end: float | None = None,
                 output_width: int | None = None, output_height: int | None = None,
                 output_fit: str | None = None, gpu_processing: bool | None = None) -> dict[str, Any]:
    """Render to a new local file; poll export_status. Container follows extension.

    Discover supported codecs with list_export_options. Range times use absolute timeline seconds.
    Optional GPU picture processing attempts CUDA decode and scaling, falling back to CPU;
    it is off by default and independent of the selected output encoder.
    """
    current = _request("GET", "/api/project")
    if any(float(c.get("reframe_x", 0) or 0) != 0 or float(c.get("reframe_y", 0) or 0) != 0
           for c in current.get("clips", [])):
        _require_capability("portrait_reframe")
    if project_id is None: project_id = current.get("_project_id")
    if revision is None: revision = current.get("_revision")
    options = {k: v for k, v in {"codec": codec, "bitrate_kbps": bitrate_kbps,
               "range_start": range_start, "range_end": range_end,
               "output_width": output_width, "output_height": output_height,
               "output_fit": output_fit, "gpu_processing": gpu_processing}.items() if v is not None}
    return _request("POST", "/api/export", {"path": path, **options, **_guard(project_id, revision)})


@server.tool(annotations=_READ_ONLY)
def list_export_options() -> dict[str, Any]:
    """List locally available export containers, encoders and codec combinations."""
    return _request("GET", "/api/export-options")


@server.tool()
def get_waveform(media_id: str) -> dict[str, Any]:
    """Generate or retrieve a local media waveform. If running, poll again later."""
    from urllib.parse import quote
    return _request("GET", "/api/waveform/" + quote(media_id, safe=""))


@server.tool()
def separate_audio(media_id: str, project_id: str | None = None,
                   revision: int | None = None) -> dict[str, Any]:
    """Start offline vocal/accompaniment separation of a whole local source; poll separation_status.

    Results are local WAV files and are not automatically added to the timeline.
    """
    return _request("POST", "/api/audio/separate", {"media_id": media_id, **_guard(project_id, revision)})


@server.tool(annotations=_READ_ONLY)
def separation_status(job_id: str) -> dict[str, Any]:
    """Get an offline separation job's progress, output paths or failure."""
    from urllib.parse import quote
    return _request("GET", "/api/audio/separate/" + quote(job_id, safe=""))


@server.tool()
def add_separated_stem(job_id: str, stem: str, clip_id: str, project_id: str | None = None,
                       revision: int | None = None) -> dict[str, Any]:
    """Add a completed vocals or accompaniment stem aligned to its source clip.

    The original clip is not muted; adjust its volume if both would play at once.
    """
    return _request("POST", "/api/audio/add-stem", {"job_id": job_id, "stem": stem,
                    "clip_id": clip_id, **_guard(project_id, revision)})


@server.tool(annotations=_READ_ONLY)
def export_status() -> dict[str, Any]:
    """Check the progress, output path, or error of the current local export."""
    return _request("GET", "/api/export")


@server.tool(annotations=_READ_ONLY)
def list_ride_templates() -> dict[str, Any]:
    """List the workspace templates, transitions, overlays, mattes and audio."""
    return _request("GET", "/api/ride-templates")


@server.tool()
def import_ride_template(id: str, project_id: str | None = None, revision: int | None = None) -> dict[str, Any]:
    """Import one catalog asset into the current project."""
    return _request("POST", "/api/ride-templates/import", {"id": id, **_guard(project_id, revision)})


@server.tool()
def create_transition_asset(key: str, project_id: str, revision: int,
                            sources: list[dict[str, Any]] | None = None,
                            component: bool = False, place_at: float | None = None) -> dict[str, Any]:
    """Add a reusable transition result or standalone mask/light to the current media library."""
    return _request("POST","/api/transition-assets",{"key":key,"sources":sources or [],
                    "component":component,"place_at":place_at,"project_id":project_id,"revision":revision}, timeout=300)


if __name__ == "__main__":
    server.run(transport="stdio")
