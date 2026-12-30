"""Checkpoint-driven validation and registration of an existing long-form video."""

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path

from integrations import youtube_production as production


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_youtube_asset(relative_text, suffix):
    if (
        not isinstance(relative_text, str)
        or not relative_text
        or "\\" in relative_text
        or ":" in relative_text
    ):
        raise production.YouTubeProductionError(
            "Long-form asset path is invalid."
        )

    relative = Path(relative_text)
    if (
        relative.is_absolute()
        or relative.drive
        or ".." in relative.parts
        or len(relative.parts) < 3
        or tuple(part.lower() for part in relative.parts[:2])
        != ("exports", "final")
        or relative.suffix.lower() != suffix
        or any(part in ("", ".") for part in relative.parts)
    ):
        raise production.YouTubeProductionError(
            "Long-form asset path must identify a file under exports/final."
        )

    configured_root = (
        Path.home() / "HermesResearch" / "youtube-viral-bot"
    )
    if configured_root.is_symlink():
        raise production.YouTubeProductionError(
            "YouTube project root must not be a symlink."
        )

    root = configured_root.resolve(strict=True)
    if not root.is_dir():
        raise production.YouTubeProductionError(
            "YouTube project root is unavailable."
        )

    candidate = root.joinpath(relative)
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise production.YouTubeProductionError(
                "Long-form asset path contains a symlink."
            )

    resolved = candidate.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise production.YouTubeProductionError(
            "Long-form asset is not a regular file inside the project."
        )
    return resolved


def _parse_srt(content, video_duration):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise production.YouTubeProductionError(
            "Subtitle file is not valid UTF-8."
        ) from exc

    if "\x00" in text:
        raise production.YouTubeProductionError(
            "Subtitle file contains invalid NUL characters."
        )

    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    blocks = re.split(r"\n[ \t]*\n", text)
    timestamp = re.compile(
        r"^(\d{2,}):([0-5]\d):([0-5]\d),(\d{3})"
        r"\s+-->\s+"
        r"(\d{2,}):([0-5]\d):([0-5]\d),(\d{3})$"
    )

    cues = []
    previous_end = 0.0
    over_20 = 0
    over_25 = 0
    maximum_cps = 0.0
    maximum_lines = 0
    total_cps = 0.0

    for expected_number, block in enumerate(blocks, start=1):
        lines = block.split("\n")
        if len(lines) < 3 or not lines[0].strip().isdigit():
            raise production.YouTubeProductionError(
                "Subtitle cue numbering or block structure is invalid."
            )

        if int(lines[0].strip()) != expected_number:
            raise production.YouTubeProductionError(
                "Subtitle cue numbering is not sequential."
            )

        match = timestamp.fullmatch(lines[1].strip())
        if not match:
            raise production.YouTubeProductionError(
                "Subtitle cue has an invalid timestamp."
            )

        values = [int(value) for value in match.groups()]
        start = (
            values[0] * 3600 + values[1] * 60
            + values[2] + values[3] / 1000
        )
        end = (
            values[4] * 3600 + values[5] * 60
            + values[6] + values[7] / 1000
        )

        caption_lines = [line.strip() for line in lines[2:]]
        if (
            not all(caption_lines)
            or len(caption_lines) > 2
            or start < previous_end
            or end <= start
            or end > video_duration
        ):
            raise production.YouTubeProductionError(
                "Subtitle timing, overlap, bounds or line count is invalid."
            )

        caption = " ".join(caption_lines)
        cps = len(caption) / (end - start)
        over_20 += int(cps > 20)
        over_25 += int(cps > 25)
        maximum_cps = max(maximum_cps, cps)
        maximum_lines = max(maximum_lines, len(caption_lines))
        total_cps += cps
        cues.append({
            "start_seconds": round(start, 3),
            "end_seconds": round(end, 3),
            "characters_per_second": round(cps, 2),
        })
        previous_end = end

        if len(cues) > 100000:
            raise production.YouTubeProductionError(
                "Subtitle cue count exceeds the safety limit."
            )

    if not cues:
        raise production.YouTubeProductionError(
            "Subtitle file contains no valid cues."
        )

    return {
        "cue_count": len(cues),
        "first_cue_start_seconds": cues[0]["start_seconds"],
        "last_cue_end_seconds": cues[-1]["end_seconds"],
        "invalid_cues": 0,
        "overlapping_cues": 0,
        "cues_over_20_cps": over_20,
        "cues_over_25_cps": over_25,
        "maximum_characters_per_second": round(maximum_cps, 2),
        "average_characters_per_second": round(
            total_cps / len(cues), 2
        ),
        "maximum_lines_per_cue": maximum_lines,
        "readability_status": (
            "attention_required" if over_20 else "within_reading_threshold"
        ),
        "visual_caption_qa_status": "not_assessed",
    }


def _find_ffprobe():
    executable = shutil.which("ffprobe")
    if executable:
        path = Path(executable)
        if path.is_file() and not path.is_symlink():
            return str(path.resolve())

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        packages = (
            Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        )
        matches = sorted(
            packages.glob("Gyan.FFmpeg*/ffmpeg-*/bin/ffprobe.exe")
        )
        for path in matches:
            if path.is_file() and not path.is_symlink():
                return str(path.resolve())

    raise production.YouTubeProductionError(
        "FFprobe executable was not found."
    )


def execute_longform_production_stage(task, context, workflow_id):
    request = context.workflow_request_payload()
    if (
        not isinstance(request, dict)
        or request.get("schema_version") != production.SCHEMA_VERSION
        or isinstance(request.get("schema_version"), bool)
        or request.get("workflow") != production.WORKFLOW
    ):
        raise production.YouTubeProductionError(
            "Long-form production request is invalid."
        )

    assets = request.get("longform_assets")
    if not isinstance(assets, dict):
        raise production.YouTubeProductionError(
            "Explicit long-form video and subtitle identities are required."
        )

    video = _resolve_youtube_asset(
        assets.get("video_path"), ".mp4"
    )
    subtitle = _resolve_youtube_asset(
        assets.get("subtitle_path"), ".srt"
    )

    expected_video_hash = assets.get("video_sha256")
    expected_subtitle_hash = assets.get("subtitle_sha256")
    hash_pattern = re.compile(r"^[0-9a-fA-F]{64}$")

    if (
        not isinstance(expected_video_hash, str)
        or not hash_pattern.fullmatch(expected_video_hash)
        or not isinstance(expected_subtitle_hash, str)
        or not hash_pattern.fullmatch(expected_subtitle_hash)
    ):
        raise production.YouTubeProductionError(
            "Expected long-form SHA256 identities are invalid."
        )

    expected_video_hash = expected_video_hash.lower()
    expected_subtitle_hash = expected_subtitle_hash.lower()

    video_before = video.stat()
    subtitle_before = subtitle.stat()

    if (
        video_before.st_size <= 0
        or video_before.st_size > 2 * 1024**3
        or subtitle_before.st_size <= 0
        or subtitle_before.st_size > 25 * 1024**2
        or _sha256(video) != expected_video_hash
        or _sha256(subtitle) != expected_subtitle_hash
    ):
        raise production.YouTubeProductionError(
            "Long-form video or subtitle failed size/hash verification."
        )

    command = [
        _find_ffprobe(),
        "-v", "error",
        "-show_entries",
        "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate",
        "-of", "json",
        str(video),
    ]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise production.YouTubeProductionError(
            "FFprobe failed or timed out on the long-form video."
        ) from exc

    if result.returncode != 0:
        raise production.YouTubeProductionError(
            "FFprobe could not inspect the long-form video."
        )

    try:
        metadata = json.loads(result.stdout or "")
    except json.JSONDecodeError as exc:
        raise production.YouTubeProductionError(
            "FFprobe returned invalid JSON."
        ) from exc

    streams = metadata.get("streams")
    format_data = metadata.get("format")
    if not isinstance(streams, list) or not isinstance(format_data, dict):
        raise production.YouTubeProductionError(
            "Long-form media metadata is incomplete."
        )

    videos = [
        item for item in streams
        if isinstance(item, dict) and item.get("codec_type") == "video"
    ]
    audios = [
        item for item in streams
        if isinstance(item, dict) and item.get("codec_type") == "audio"
    ]

    if not videos or not audios:
        raise production.YouTubeProductionError(
            "Long-form video must contain video and audio streams."
        )

    video_stream = videos[0]
    audio_stream = audios[0]
    try:
        duration = float(format_data.get("duration"))
        numerator, denominator = video_stream["avg_frame_rate"].split("/")
        fps = float(numerator) / float(denominator)
    except (TypeError, ValueError, KeyError, ZeroDivisionError) as exc:
        raise production.YouTubeProductionError(
            "Long-form duration or frame rate is invalid."
        ) from exc

    if (
        not math.isfinite(duration)
        or not math.isfinite(fps)
        or duration <= 0
        or video_stream.get("codec_name") != "h264"
        or audio_stream.get("codec_name") != "aac"
        or video_stream.get("width") != 1920
        or video_stream.get("height") != 1080
        or abs(fps - 60.0) > 0.01
    ):
        raise production.YouTubeProductionError(
            "Long-form video failed H.264/AAC 1080p60 technical QA."
        )

    subtitle_report = _parse_srt(subtitle.read_bytes(), duration)

    if (
        video.stat().st_size != video_before.st_size
        or video.stat().st_mtime_ns != video_before.st_mtime_ns
        or subtitle.stat().st_size != subtitle_before.st_size
        or subtitle.stat().st_mtime_ns != subtitle_before.st_mtime_ns
        or _sha256(video) != expected_video_hash
        or _sha256(subtitle) != expected_subtitle_hash
    ):
        raise production.YouTubeProductionError(
            "Long-form source assets changed during validation."
        )

    attempt = getattr(task, "attempts", 1)
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
        raise production.YouTubeProductionError(
            "Long-form task attempt number is invalid."
        )

    workflow_hash = hashlib.sha256(
        workflow_id.encode("utf-8")
    ).hexdigest()[:24]
    task_hash = hashlib.sha256(
        task.task_id.encode("utf-8")
    ).hexdigest()[:32]
    output_dir = production._safe_project_directory(
        "state", "youtube_production", workflow_hash
    )
    manifest_path = output_dir / (
        f"{task_hash}.attempt-{attempt:03d}.longform.json"
    )
    from integrations import youtube_background_music as music
    from integrations.youtube_local_render import executable
    music_video = output_dir / f"{task_hash}.attempt-{attempt:03d}.music.mp4"
    if Path(str(video) + '.music.json').is_file():
        music_record = music.verified_record(video)
        music_video = video
    else:
        music_record = music.mix(video, music_video, duration, workflow_id, str(assets.get("video_path")),
                                 "longform", executable("ffmpeg"))
    relative_manifest = manifest_path.relative_to(
        production.PROJECT_ROOT
    ).as_posix()

    manifest = {
        "schema_version": production.SCHEMA_VERSION,
        "kind": "youtube_longform_registration",
        "workflow": production.WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "production_method": "verified_existing_artifact_with_music",
        "music": {"path": Path(str(music_video) + '.music.json').relative_to(production.PROJECT_ROOT).as_posix(),
                  "sha256": _sha256(Path(str(music_video) + '.music.json')),
                  "size_bytes": Path(str(music_video) + '.music.json').stat().st_size},
        "video": {
            "path": music_video.relative_to(production.PROJECT_ROOT).as_posix(),
            "sha256": _sha256(music_video),
            "size_bytes": music_video.stat().st_size,
            "duration_seconds": round(duration, 3),
            "width": 1920,
            "height": 1080,
            "fps": round(fps, 3),
            "video_codec": "h264",
            "audio_codec": "aac",
        },
        "subtitles": {
            "path": assets["subtitle_path"],
            "sha256": expected_subtitle_hash,
            "size_bytes": subtitle_before.st_size,
            **subtitle_report,
        },
        "external_actions_performed": [],
        "publishing_performed": False,
    }

    content = json.dumps(
        manifest, ensure_ascii=False, allow_nan=False, indent=2
    ).encode("utf-8")
    manifest_hash = hashlib.sha256(content).hexdigest()

    try:
        with manifest_path.open("xb") as stream:
            stream.write(content)
    except FileExistsError as exc:
        raise production.YouTubeProductionError(
            "Long-form manifest already exists; refusing overwrite."
        ) from exc

    checkpoint = {
        "schema_version": production.SCHEMA_VERSION,
        "kind": "youtube_longform_registration",
        "workflow": production.WORKFLOW,
        "workflow_id": workflow_id,
        "task_id": task.task_id,
        "assigned_agent": getattr(task, "assigned_agent", None),
        "stage": "longform_production",
        "status": "completed",
        "artifact": {
            "path": relative_manifest,
            "size_bytes": len(content),
            "sha256": manifest_hash,
        },
        "video_sha256": _sha256(music_video),
        "subtitle_sha256": expected_subtitle_hash,
        "subtitle_cue_count": subtitle_report["cue_count"],
        "fast_caption_cue_count": subtitle_report["cues_over_20_cps"],
        "readability_status": subtitle_report["readability_status"],
        "visual_caption_qa_status": "not_assessed",
        "external_actions_performed": [],
        "publishing_performed": False,
    }

    context.checkpoint(checkpoint)
    return {
        "status": "completed",
        "stage": "longform_production",
        "production_method": "verified_existing_artifact_with_music",
        "manifest_path": relative_manifest,
        "manifest_sha256": manifest_hash,
        "video_path": assets["video_path"],
        "subtitle_path": assets["subtitle_path"],
        "subtitle_cue_count": subtitle_report["cue_count"],
        "fast_caption_cue_count": subtitle_report["cues_over_20_cps"],
        "readability_status": subtitle_report["readability_status"],
        "visual_caption_qa_status": "not_assessed",
        "publishing_performed": False,
    }