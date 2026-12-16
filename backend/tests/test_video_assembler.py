"""Stage 3 FFmpeg unit and CLI end-to-end tests for beat-sync assembly."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from app.config import get_settings
from app.models.schemas import CharacterBible, Scene, ScriptOutput
from app.services.video_assembler import prepare_scene_clip, probe_video

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _make_test_clip(
    path: Path,
    duration_sec: float,
    color: str = "blue",
    size: str = "640x360",
    fps: int = 24,
) -> Path:
    """Generate a lightweight synthetic MP4 clip via FFmpeg."""
    ffmpeg_bin = get_settings().ffmpeg_bin
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s={size}:r={fps}:d={duration_sec}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return path


def _make_test_audio(path: Path, duration_sec: float) -> Path:
    """Generate a synthetic MP3 audio track via FFmpeg."""
    ffmpeg_bin = get_settings().ffmpeg_bin
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration_sec}",
            "-b:a",
            "192k",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return path


def test_probe_video_reads_metadata(tmp_path: Path):
    clip = _make_test_clip(tmp_path / "sample.mp4", duration_sec=3.0, size="640x360", fps=24)
    info = probe_video(clip)

    assert abs(info.duration_sec - 3.0) <= 0.05
    assert info.width == 640
    assert info.height == 360
    assert abs(info.fps - 24.0) <= 0.5
    assert info.has_audio is False


def test_prepare_scene_clip_modes_and_aspect_ratios(tmp_path: Path):
    raw_clip = _make_test_clip(tmp_path / "raw.mp4", duration_sec=4.0, color="navy", size="640x360", fps=24)

    # 1. auto_fit -> 16:9 (1920x1080), 30fps, 3.5s
    scene_fit = Scene(
        index=0,
        start_sec=0.0,
        end_sec=3.5,
        target_duration_sec=3.5,
        scene_description="Auto-fit scene",
        video_prompt="Test prompt",
        lip_sync_enabled=False,
        speed_mode="auto_fit",
        transition_in="cut",
    )
    out_fit = prepare_scene_clip(
        raw_clip,
        scene_fit,
        beat_timestamps=[0.5, 1.0, 1.5, 2.0, 2.5, 3.0],
        aspect_ratio="16:9",
        output_path=tmp_path / "fit.mp4",
    )
    info_fit = probe_video(out_fit)
    assert info_fit.width == 1920
    assert info_fit.height == 1080
    assert abs(info_fit.fps - 30.0) <= 0.5
    assert abs(info_fit.duration_sec - 3.5) <= 0.05
    assert info_fit.has_audio is False

    # 2. speed_ramp -> 9:16 (1080x1920), 30fps, 3.8s with internal beats
    scene_ramp = Scene(
        index=1,
        start_sec=3.5,
        end_sec=7.3,
        target_duration_sec=3.8,
        scene_description="Speed-ramp scene",
        video_prompt="Test prompt",
        lip_sync_enabled=False,
        speed_mode="speed_ramp",
        transition_in="flash",
    )
    out_ramp = prepare_scene_clip(
        raw_clip,
        scene_ramp,
        beat_timestamps=[4.5, 5.8, 6.7],
        aspect_ratio="9:16",
        output_path=tmp_path / "ramp.mp4",
    )
    info_ramp = probe_video(out_ramp)
    assert info_ramp.width == 1080
    assert info_ramp.height == 1920
    assert abs(info_ramp.fps - 30.0) <= 0.5
    assert abs(info_ramp.duration_sec - 3.8) <= 0.05

    # 3. trim_only -> exact cut without speed scaling
    scene_trim = Scene(
        index=2,
        start_sec=7.3,
        end_sec=9.8,
        target_duration_sec=2.5,
        scene_description="Trim-only scene",
        video_prompt="Test prompt",
        lip_sync_enabled=True,
        speed_mode="trim_only",
        transition_in="cut",
    )
    out_trim = prepare_scene_clip(
        raw_clip,
        scene_trim,
        beat_timestamps=[],
        aspect_ratio="16:9",
        output_path=tmp_path / "trim.mp4",
    )
    info_trim = probe_video(out_trim)
    assert abs(info_trim.duration_sec - 2.5) <= 0.05


def test_cli_assemble_end_to_end_3_clips_with_transitions_and_audio(tmp_path: Path):
    clips_dir = tmp_path / "clips"
    clips_dir.mkdir()

    # 3 test video clips with different raw durations
    _make_test_clip(clips_dir / "scene_0.mp4", duration_sec=4.0, color="red", size="640x360", fps=24)
    _make_test_clip(clips_dir / "scene_1.mp4", duration_sec=3.5, color="green", size="640x360", fps=30)
    _make_test_clip(clips_dir / "scene_2.mp4", duration_sec=4.2, color="blue", size="640x360", fps=25)

    # Master audio track (longer than total 10.5s scenes so -shortest matches exact video duration)
    audio_path = _make_test_audio(tmp_path / "track.mp3", duration_sec=12.0)

    script = ScriptOutput(
        music_style="Dark Synthwave",
        aspect_ratio="16:9",
        character_bible=CharacterBible(
            description="cyber vocalist",
            has_mask=True,
            mask_description="chrome mask",
            visual_style="neon 35mm",
        ),
        beat_timestamps=[round(i * 0.5, 2) for i in range(24)],
        energy_peaks=[5.0],
        scenes=[
            Scene(
                index=0,
                start_sec=0.0,
                end_sec=3.5,
                target_duration_sec=3.5,
                scene_description="Opening",
                video_prompt="Prompt 0",
                lip_sync_enabled=False,
                speed_mode="auto_fit",
                transition_in="cut",
            ),
            Scene(
                index=1,
                start_sec=3.5,
                end_sec=7.3,
                target_duration_sec=3.8,
                scene_description="Drop",
                video_prompt="Prompt 1",
                lip_sync_enabled=False,
                speed_mode="speed_ramp",
                transition_in="flash",
            ),
            Scene(
                index=2,
                start_sec=7.3,
                end_sec=10.5,
                target_duration_sec=3.2,
                scene_description="Outro",
                video_prompt="Prompt 2",
                lip_sync_enabled=False,
                speed_mode="trim_only",
                transition_in="crossfade",
            ),
        ],
    )
    script_path = tmp_path / "script.json"
    script_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")

    out_video = tmp_path / "final.mp4"
    proc = subprocess.run(
        [
            sys.executable,
            str(BACKEND_DIR / "cli.py"),
            "assemble",
            str(script_path),
            "--clips",
            str(clips_dir),
            "--audio",
            str(audio_path),
            "--out",
            str(out_video),
        ],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, f"CLI assemble failed: {proc.stderr}"
    assert out_video.is_file()

    expected_total = sum(s.target_duration_sec for s in script.scenes)  # 10.5s
    final_info = probe_video(out_video)
    assert final_info.width == 1920
    assert final_info.height == 1080
    assert abs(final_info.fps - 30.0) <= 0.5
    assert final_info.has_audio is True
    assert abs(final_info.duration_sec - expected_total) <= 0.05
