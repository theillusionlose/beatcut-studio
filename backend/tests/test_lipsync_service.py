"""Stage 4 tests: conditional lip-sync (2 ON / 2 OFF), SHA-256 caching, golden rule, and GPU adapters."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.config import get_settings
from app.models.schemas import Scene
from app.services.lipsync_service import (
    LatentSyncProvider,
    LipSyncProvider,
    MockLipSyncProvider,
    MuseTalkProvider,
    compute_clip_etag,
    compute_lipsync_cache_hash,
    estimate_render,
    process_scene_with_lipsync,
    render_with_conditional_lipsync,
)
from app.services.video_assembler import probe_video


def _make_clip(path: Path, duration_sec: float, color: str) -> Path:
    ffmpeg_bin = get_settings().ffmpeg_bin
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=640x360:r=24:d={duration_sec}",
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


def _make_wav(path: Path, duration_sec: float, freq: int = 440) -> Path:
    ffmpeg_bin = get_settings().ffmpeg_bin
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:duration={duration_sec}",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return path


def _four_scenes() -> list[Scene]:
    # 2 lip_sync_enabled=True (scenes 0, 2) and 2 lip_sync_enabled=False (scenes 1, 3)
    return [
        Scene(
            index=0,
            start_sec=0.0,
            end_sec=2.5,
            target_duration_sec=2.5,
            scene_description="Vocal close-up 1",
            video_prompt="Close-up 1",
            lip_sync_enabled=True,
            speed_mode="auto_fit",
            transition_in="cut",
        ),
        Scene(
            index=1,
            start_sec=2.5,
            end_sec=5.0,
            target_duration_sec=2.5,
            scene_description="Masked B-roll 1",
            video_prompt="Masked 1",
            lip_sync_enabled=False,
            speed_mode="speed_ramp",
            transition_in="flash",
        ),
        Scene(
            index=2,
            start_sec=5.0,
            end_sec=7.5,
            target_duration_sec=2.5,
            scene_description="Vocal close-up 2",
            video_prompt="Close-up 2",
            lip_sync_enabled=True,
            speed_mode="auto_fit",
            transition_in="cut",
        ),
        Scene(
            index=3,
            start_sec=7.5,
            end_sec=10.0,
            target_duration_sec=2.5,
            scene_description="Masked B-roll 2",
            video_prompt="Masked 2",
            lip_sync_enabled=False,
            speed_mode="auto_fit",
            transition_in="crossfade",
        ),
    ]


def test_four_scene_conditional_lipsync_and_second_render_zero_calls(tmp_path: Path):
    clips_dir = tmp_path / "clips"
    clips_dir.mkdir()
    colors = ("red", "green", "blue", "yellow")
    for idx, color in enumerate(colors):
        _make_clip(clips_dir / f"scene_{idx}.mp4", duration_sec=3.0, color=color)

    audio_path = _make_wav(tmp_path / "master.wav", duration_sec=11.0, freq=440)
    vocals_path = _make_wav(tmp_path / "vocals.wav", duration_sec=11.0, freq=660)
    cache_dir = tmp_path / "lipsync_cache"
    scenes = _four_scenes()
    beats = [round(i * 0.5, 2) for i in range(22)]

    # Render #1: 4 scenes (2 ON, 2 OFF) -> MockLipSyncProvider called EXACTLY 2 times
    provider_1 = MockLipSyncProvider()
    res_1 = render_with_conditional_lipsync(
        scenes=scenes,
        clips_dir=clips_dir,
        original_audio_path=audio_path,
        vocals_path=vocals_path,
        beat_timestamps=beats,
        aspect_ratio="16:9",
        output_path=tmp_path / "final_1.mp4",
        provider=provider_1,
        cache_dir=cache_dir,
    )

    assert provider_1.call_count == 2
    assert res_1.lipsync_calls_made == 2
    assert res_1.lipsync_cache_hits == 0
    assert res_1.lipsync_skipped == 2

    info_1 = probe_video(res_1.output_path)
    assert abs(info_1.duration_sec - 10.0) <= 0.05
    assert info_1.has_audio is True

    # Pre-render estimate after first render should show 2 cached, 0 to process
    etags = {i: compute_clip_etag(clips_dir / f"scene_{i}.mp4") for i in range(4)}
    est = estimate_render(res_1.scenes, provider_name="mock", cache_dir=cache_dir, raw_clip_etags=etags)
    assert est.total_scenes == 4
    assert est.lipsync_enabled_scenes == 2
    assert est.lipsync_cached_scenes == 2
    assert est.lipsync_to_process == 0
    assert est.estimated_cost_usd == 0.0

    # Render #2 with identical clips -> ZERO provider calls (100% cache hit!)
    provider_2 = MockLipSyncProvider()
    res_2 = render_with_conditional_lipsync(
        scenes=scenes,
        clips_dir=clips_dir,
        original_audio_path=audio_path,
        vocals_path=vocals_path,
        beat_timestamps=beats,
        aspect_ratio="16:9",
        output_path=tmp_path / "final_2.mp4",
        provider=provider_2,
        cache_dir=cache_dir,
    )

    assert provider_2.call_count == 0
    assert res_2.lipsync_calls_made == 0
    assert res_2.lipsync_cache_hits == 2
    assert res_2.lipsync_skipped == 2


def test_lipsync_cache_hash_uniqueness():
    h1 = compute_lipsync_cache_hash("etag_a", 0.0, 8.0, "musetalk")
    h2 = compute_lipsync_cache_hash("etag_b", 0.0, 8.0, "musetalk")
    h3 = compute_lipsync_cache_hash("etag_a", 0.0, 7.5, "musetalk")
    h4 = compute_lipsync_cache_hash("etag_a", 0.0, 8.0, "latentsync")
    assert len({h1, h2, h3, h4}) == 4


def test_golden_rule_prefit_before_lipsync(tmp_path: Path):
    """Verify video is fitted to target_duration_sec BEFORE entering LipSyncProvider."""
    raw_clip = _make_clip(tmp_path / "raw_4s.mp4", duration_sec=4.0, color="purple")
    vocals = _make_wav(tmp_path / "vocals.wav", duration_sec=10.0)
    scene = Scene(
        index=0,
        start_sec=2.0,
        end_sec=5.0,
        target_duration_sec=3.0,
        scene_description="Vocal scene",
        video_prompt="Close-up",
        lip_sync_enabled=True,
        speed_mode="auto_fit",
        transition_in="cut",
    )

    observed_durations: dict[str, float] = {}

    class InspectingProvider(LipSyncProvider):
        name = "inspect"

        def generate(self, video_path: Path, audio_segment_path: Path, output_path: Path) -> Path:
            observed_durations["video_in"] = probe_video(video_path).duration_sec
            # Probe audio slice duration via ffprobe
            res = subprocess.run(
                [
                    get_settings().ffprobe_bin,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(audio_segment_path),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            observed_durations["audio_in"] = float(res.stdout.strip())
            output_path.write_bytes(video_path.read_bytes())
            return output_path

    prepared, updated, called, hit = process_scene_with_lipsync(
        raw_clip_path=raw_clip,
        scene=scene,
        vocals_path=vocals,
        beat_timestamps=[],
        aspect_ratio="16:9",
        provider=InspectingProvider(),
        cache_dir=tmp_path / "cache",
        work_dir=tmp_path / "work",
    )

    assert called is True
    assert hit is False
    assert updated.lipsync_cache_hash is not None
    # Video was already fitted from 4.0s -> 3.0s BEFORE lip-sync!
    assert abs(observed_durations["video_in"] - 3.0) <= 0.05
    assert abs(observed_durations["audio_in"] - 3.0) <= 0.05
    assert abs(probe_video(prepared).duration_sec - 3.0) <= 0.05


def test_musetalk_and_latentsync_providers_http_adapter(tmp_path: Path):
    with pytest.raises(ValueError, match="LIPSYNC_API_URL"):
        MuseTalkProvider(api_url="")
    with pytest.raises(ValueError, match="LIPSYNC_API_URL"):
        LatentSyncProvider(api_url="")

    vid = tmp_path / "in.mp4"
    aud = tmp_path / "in.wav"
    out = tmp_path / "out.mp4"
    vid.write_bytes(b"fake-mp4")
    aud.write_bytes(b"fake-wav")

    mock_response = MagicMock()
    mock_response.content = b"lipsynced-mp4-bytes"
    mock_response.raise_for_status = MagicMock()

    mock_client_instance = MagicMock()
    mock_client_instance.post.return_value = mock_response
    mock_client_cm = MagicMock()
    mock_client_cm.__enter__.return_value = mock_client_instance
    mock_client_cm.__exit__.return_value = None

    provider = MuseTalkProvider(api_url="http://gpu-worker.local/lipsync", api_key="secret")
    with patch("app.services.lipsync_service.httpx.Client", return_value=mock_client_cm):
        result_path = provider.generate(vid, aud, out)

    assert result_path == out
    assert out.read_bytes() == b"lipsynced-mp4-bytes"
    call_kwargs = mock_client_instance.post.call_args.kwargs
    assert call_kwargs["headers"]["Authorization"] == "Bearer secret"
    assert call_kwargs["data"]["provider"] == "musetalk"
