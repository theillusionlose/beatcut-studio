"""Stage 3 FFmpeg Beat-Sync & Dynamic Speed-Ramping Engine.

Handles video probing, resolution/FPS normalization, beat-fit speed scaling
(`auto_fit`), internal beat speed-ramping (`speed_ramp`), lip-sync-safe
`trim_only`, and beat-locked final assembly with original master audio.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from pydantic import BaseModel, Field

from app.config import get_settings
from app.models.schemas import AspectRatio, Scene, TransitionType

MIN_SPEED = 0.75
MAX_SPEED = 1.35
RAMP_BURST_SPEED = 1.35
RAMP_BURST_DURATION_SEC = 0.25
XFADE_DURATION_SEC = 0.1

ASPECT_DIMENSIONS: dict[AspectRatio, tuple[int, int]] = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
}

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}


class VideoProbeInfo(BaseModel):
    """Metadata extracted from a media file via ffprobe."""

    duration_sec: float = Field(gt=0.0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: float = Field(gt=0.0)
    has_audio: bool = False


def _parse_frame_rate(rate_str: str | None) -> float:
    if not rate_str or rate_str in {"0/0", "0"}:
        return 30.0
    try:
        value = float(Fraction(rate_str))
        return round(value, 3) if value > 0 else 30.0
    except (ValueError, ZeroDivisionError):
        return 30.0


def probe_video(path: str | Path) -> VideoProbeInfo:
    """Inspect a video file with ffprobe and return duration, resolution, FPS, and audio presence."""
    media_path = Path(path)
    if not media_path.is_file():
        raise FileNotFoundError(f"Video file not found: {media_path}")

    ffprobe_bin = get_settings().ffprobe_bin
    result = subprocess.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(result.stdout)
    streams = payload.get("streams", [])
    fmt = payload.get("format", {})

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video_stream is None:
        raise ValueError(f"No video stream found in '{media_path}'.")

    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    raw_duration = fmt.get("duration") or video_stream.get("duration")
    if raw_duration is None:
        raise ValueError(f"Could not determine duration for '{media_path}'.")
    duration_sec = round(float(raw_duration), 4)

    width = int(video_stream["width"])
    height = int(video_stream["height"])
    fps = _parse_frame_rate(
        video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")
    )

    return VideoProbeInfo(
        duration_sec=duration_sec,
        width=width,
        height=height,
        fps=fps,
        has_audio=has_audio,
    )


def _normalize_filter_chain(aspect_ratio: AspectRatio, fps: int = 30) -> str:
    width, height = ASPECT_DIMENSIONS[aspect_ratio]
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,fps={fps},format=yuv420p"
    )


def _select_ramp_beats(
    scene: Scene,
    beat_timestamps: list[float],
    min_spacing: float = 1.2,
    max_bursts: int = 4,
) -> list[float]:
    """Select well-spaced internal beat offsets (relative to scene start) for speed ramping."""
    margin = 0.45
    target = scene.target_duration_sec
    selected: list[float] = []

    for beat in sorted(beat_timestamps):
        rel = round(beat - scene.start_sec, 4)
        if rel < margin or rel > target - margin:
            continue
        if selected and (rel - selected[-1]) < min_spacing:
            continue
        selected.append(rel)
        if len(selected) >= max_bursts:
            break

    return selected


def _build_speed_ramp_filter(
    raw_duration: float,
    target_duration: float,
    rel_beats: list[float],
    aspect_ratio: AspectRatio,
    fps: int,
) -> str | None:
    """Build a multi-segment FFmpeg filter_complex that pulses 1.35x on beats and hits exact target_duration."""
    if not rel_beats:
        return None

    # Build target-timeline segments: (target_len, is_burst)
    half_burst = RAMP_BURST_DURATION_SEC / 2.0
    intervals: list[tuple[float, float, bool]] = []
    cursor = 0.0
    for beat_t in rel_beats:
        b_start = max(cursor + 0.05, beat_t - half_burst)
        b_end = min(target_duration - 0.05, b_start + RAMP_BURST_DURATION_SEC)
        if b_end - b_start < 0.1:
            continue
        if b_start > cursor + 0.05:
            intervals.append((cursor, b_start, False))
        intervals.append((b_start, b_end, True))
        cursor = b_end
    if target_duration - cursor > 0.05:
        intervals.append((cursor, target_duration, False))

    if len(intervals) < 2:
        return None

    burst_target_total = sum(e - s for s, e, is_b in intervals if is_b)
    cruise_target_total = sum(e - s for s, e, is_b in intervals if not is_b)
    if cruise_target_total <= 0.1:
        return None

    # Compute cruise speed so total consumed source duration matches raw_duration cleanly.
    burst_source_total = burst_target_total * RAMP_BURST_SPEED
    remaining_source = raw_duration - burst_source_total
    if remaining_source <= 0.2:
        return None

    cruise_speed = remaining_source / cruise_target_total
    cruise_speed = min(MAX_SPEED, max(MIN_SPEED, cruise_speed))

    # Map each target interval onto contiguous source slices [src_start, src_end].
    src_cursor = 0.0
    segment_filters: list[str] = []
    concat_labels: list[str] = []

    for idx, (t_start, t_end, is_burst) in enumerate(intervals):
        seg_target = t_end - t_start
        seg_speed = RAMP_BURST_SPEED if is_burst else cruise_speed
        seg_source = seg_target * seg_speed

        src_start = src_cursor
        src_end = min(raw_duration, src_start + seg_source)
        if src_end - src_start < 0.04:
            continue

        pts_factor = 1.0 / seg_speed
        label = f"seg{idx}"
        segment_filters.append(
            f"[0:v]trim=start={src_start:.4f}:end={src_end:.4f},"
            f"setpts={pts_factor:.6f}*(PTS-STARTPTS)[{label}]"
        )
        concat_labels.append(f"[{label}]")
        src_cursor = src_end

        if src_cursor >= raw_duration - 0.02:
            break

    if len(concat_labels) < 2:
        return None

    norm = _normalize_filter_chain(aspect_ratio, fps=fps)
    # Pad tail defensively in case speed clamping left the concat slightly shorter than target_duration.
    pad_tail = max(0.25, target_duration * 0.25)
    concat_str = "".join(concat_labels)
    segment_filters.append(
        f"{concat_str}concat=n={len(concat_labels)}:v=1:a=0,"
        f"{norm},"
        f"tpad=stop_mode=clone:stop_duration={pad_tail:.3f},"
        f"trim=duration={target_duration:.4f},"
        f"setpts=PTS-STARTPTS[vout]"
    )
    return ";".join(segment_filters)


def prepare_scene_clip(
    clip_path: str | Path,
    scene: Scene,
    beat_timestamps: list[float],
    aspect_ratio: AspectRatio = "16:9",
    output_path: str | Path | None = None,
    fps: int = 30,
) -> Path:
    """Normalize and time-fit a single scene clip according to ``scene.speed_mode``."""
    source = Path(clip_path)
    info = probe_video(source)
    raw_duration = info.duration_sec
    target_duration = scene.target_duration_sec

    out_path = Path(output_path) if output_path else source.with_name(f"prepared_{scene.index:03d}.mp4")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    ffmpeg_bin = get_settings().ffmpeg_bin
    norm = _normalize_filter_chain(aspect_ratio, fps=fps)

    # Golden rule: never speed-ramp a lip-synced scene.
    effective_mode = "trim_only" if (scene.lip_sync_enabled and scene.lipsynced_clip_url) else scene.speed_mode
    if scene.lip_sync_enabled and effective_mode == "speed_ramp":
        effective_mode = "auto_fit"

    if effective_mode == "speed_ramp":
        rel_beats = _select_ramp_beats(scene, beat_timestamps)
        ramp_filter = _build_speed_ramp_filter(
            raw_duration=raw_duration,
            target_duration=target_duration,
            rel_beats=rel_beats,
            aspect_ratio=aspect_ratio,
            fps=fps,
        )
        if ramp_filter is not None:
            subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-i",
                    str(source),
                    "-filter_complex",
                    ramp_filter,
                    "-map",
                    "[vout]",
                    "-an",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "18",
                    "-pix_fmt",
                    "yuv420p",
                    "-r",
                    str(fps),
                    "-movflags",
                    "+faststart",
                    str(out_path),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return out_path
        effective_mode = "auto_fit"

    if effective_mode == "trim_only":
        pts_factor = 1.0
        scaled_duration = raw_duration
    else:
        # auto_fit: factor = target_duration / raw_duration; speed = 1 / factor
        desired_speed = raw_duration / target_duration
        clamped_speed = min(MAX_SPEED, max(MIN_SPEED, desired_speed))
        pts_factor = 1.0 / clamped_speed
        scaled_duration = raw_duration * pts_factor

    filters = [f"setpts={pts_factor:.6f}*(PTS-STARTPTS)", norm]
    if scaled_duration < target_duration + 0.05:
        pad_sec = (target_duration - scaled_duration) + 0.25
        filters.append(f"tpad=stop_mode=clone:stop_duration={max(0.1, pad_sec):.4f}")
    filters.append(f"trim=duration={target_duration:.4f}")
    filters.append("setpts=PTS-STARTPTS")

    vf_chain = ",".join(filters)
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-i",
            str(source),
            "-vf",
            vf_chain,
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(fps),
            "-movflags",
            "+faststart",
            str(out_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return out_path


def assemble_music_video(
    prepared_clips: list[str | Path],
    original_audio_path: str | Path,
    transitions: list[TransitionType],
    output_path: str | Path,
    fps: int = 30,
) -> Path:
    """Concatenate prepared scene clips on exact beats (cut / flash / crossfade) and mux master audio."""
    if not prepared_clips:
        raise ValueError("At least one prepared clip is required for assembly.")

    clip_paths = [Path(p) for p in prepared_clips]
    audio_path = Path(original_audio_path)
    if not audio_path.is_file():
        raise FileNotFoundError(f"Original audio file not found: {audio_path}")

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    clip_durations = [probe_video(p).duration_sec for p in clip_paths]
    total_video_duration = sum(clip_durations)

    # Normalize transitions list to match clip count (transitions[i] is transition INTO clip i).
    norm_transitions: list[TransitionType] = list(transitions[: len(clip_paths)])
    while len(norm_transitions) < len(clip_paths):
        norm_transitions.append("cut")

    ffmpeg_bin = get_settings().ffmpeg_bin
    cmd: list[str] = [ffmpeg_bin, "-y"]
    for cp in clip_paths:
        cmd.extend(["-i", str(cp)])
    cmd.extend(["-i", str(audio_path)])
    audio_input_idx = len(clip_paths)

    if len(clip_paths) == 1:
        filter_complex = f"[0:v]fps={fps},format=yuv420p,setpts=PTS-STARTPTS[vout]"
    else:
        filter_parts: list[str] = []
        for idx in range(len(clip_paths)):
            filter_parts.append(
                f"[{idx}:v]fps={fps},format=yuv420p,settb=AVTB,setpts=PTS-STARTPTS[v{idx}]"
            )

        current_label = "v0"
        cumulative_dur = clip_durations[0]

        for idx in range(1, len(clip_paths)):
            trans = norm_transitions[idx]
            next_label = f"v{idx}"
            out_label = "vout" if idx == len(clip_paths) - 1 else f"m{idx}"

            if trans in {"flash", "crossfade"}:
                xfade_name = "fadewhite" if trans == "flash" else "fade"
                padded_label = f"p{idx}"
                # Pad outgoing stream by XFADE_DURATION_SEC so xfade preserves exact cumulative beat timing.
                filter_parts.append(
                    f"[{current_label}]tpad=stop_mode=clone:stop_duration={XFADE_DURATION_SEC:.3f},"
                    f"settb=AVTB[{padded_label}]"
                )
                filter_parts.append(
                    f"[{padded_label}][{next_label}]"
                    f"xfade=transition={xfade_name}:duration={XFADE_DURATION_SEC:.3f}:offset={cumulative_dur:.4f},"
                    f"settb=AVTB[{out_label}]"
                )
            else:
                filter_parts.append(
                    f"[{current_label}][{next_label}]concat=n=2:v=1:a=0,settb=AVTB[{out_label}]"
                )

            current_label = out_label
            cumulative_dur += clip_durations[idx]

        filter_complex = ";".join(filter_parts)

    cmd.extend(
        [
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            f"{audio_input_idx}:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(fps),
            "-c:a",
            "aac",
            "-b:a",
            "320k",
            "-t",
            f"{total_video_duration:.4f}",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
    )

    subprocess.run(cmd, capture_output=True, text=True, check=True)
    return out_path


def resolve_clips_for_scenes(clips_dir: str | Path, scenes: list[Scene]) -> list[Path]:
    """Match video files in ``clips_dir`` to ``scenes`` in order."""
    directory = Path(clips_dir)
    if not directory.is_dir():
        raise FileNotFoundError(f"Clips directory not found: {directory}")

    available = sorted(
        p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    )
    if len(available) < len(scenes):
        raise ValueError(
            f"Found {len(available)} video clips in '{directory}', "
            f"but script requires {len(scenes)} scenes."
        )

    # Prefer explicit index-named files (e.g. scene_0.mp4, 00.mp4, clip_0.mp4); otherwise sorted order.
    by_stem = {p.stem.lower(): p for p in available}
    resolved: list[Path] = []
    for scene in scenes:
        candidates = (
            f"scene_{scene.index}",
            f"scene_{scene.index:02d}",
            f"scene_{scene.index:03d}",
            f"clip_{scene.index}",
            f"clip_{scene.index:02d}",
            f"{scene.index}",
            f"{scene.index:02d}",
        )
        matched = next((by_stem[c] for c in candidates if c in by_stem), None)
        if matched is None:
            resolved = available[: len(scenes)]
            break
        resolved.append(matched)

    return resolved


def assemble_from_script(
    scenes: list[Scene],
    clips_dir: str | Path,
    original_audio_path: str | Path,
    beat_timestamps: list[float],
    aspect_ratio: AspectRatio,
    output_path: str | Path,
    fps: int = 30,
) -> Path:
    """High-level helper: resolve clips, prepare every scene clip, and assemble final MP4."""
    raw_clips = resolve_clips_for_scenes(clips_dir, scenes)
    with tempfile.TemporaryDirectory(prefix="beatcut_assemble_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        prepared: list[Path] = []
        transitions: list[TransitionType] = []

        for scene, raw_clip in zip(scenes, raw_clips, strict=True):
            prep_out = tmp_root / f"prepared_{scene.index:03d}.mp4"
            prepared.append(
                prepare_scene_clip(
                    clip_path=raw_clip,
                    scene=scene,
                    beat_timestamps=beat_timestamps,
                    aspect_ratio=aspect_ratio,
                    output_path=prep_out,
                    fps=fps,
                )
            )
            transitions.append(scene.transition_in)

        return assemble_music_video(
            prepared_clips=prepared,
            original_audio_path=original_audio_path,
            transitions=transitions,
            output_path=output_path,
            fps=fps,
        )
