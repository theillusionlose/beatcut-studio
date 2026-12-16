"""Stage 1 unit and CLI tests on synthetic 120 BPM click-track audio."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from app.config import get_settings
from app.models.schemas import AudioAnalysis
from app.services.audio_analyzer import (
    align_lyrics,
    analyze_audio,
    build_scene_windows,
    extract_vocals,
)

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _generate_click_track_wav(
    path: Path,
    bpm: float = 120.0,
    duration_sec: float = 24.0,
    sr: int = 22050,
    climax_at_sec: float | None = 16.0,
) -> Path:
    """Synthesize a clean click track with accented bar downbeats and an optional energy drop."""
    num_samples = round(duration_sec * sr)
    y = np.zeros(num_samples, dtype=np.float32)

    beat_interval = 60.0 / bpm
    click_len = int(0.03 * sr)
    t_click = np.linspace(0.0, 0.03, click_len, endpoint=False)
    envelope = np.exp(-t_click * 110.0)

    beat_idx = 0
    while True:
        beat_time = beat_idx * beat_interval
        if beat_time >= duration_sec - 0.05:
            break
        start = round(beat_time * sr)
        end = min(start + click_len, num_samples)
        is_downbeat = beat_idx % 4 == 0
        freq = 1200.0 if is_downbeat else 750.0
        amp = 0.65 if is_downbeat else 0.35
        click = (amp * np.sin(2.0 * np.pi * freq * t_click[: end - start]) * envelope[: end - start]).astype(
            np.float32
        )
        y[start:end] += click
        beat_idx += 1

    # Add a distinct 2-second RMS energy climax so energy_peaks detection is exercised.
    if climax_at_sec is not None and climax_at_sec + 2.0 < duration_sec:
        c_start = int(climax_at_sec * sr)
        c_end = int((climax_at_sec + 2.0) * sr)
        t_c = np.linspace(0.0, 2.0, c_end - c_start, endpoint=False)
        window = np.hanning(c_end - c_start)
        y[c_start:c_end] += (0.5 * window * np.sin(2.0 * np.pi * 110.0 * t_c)).astype(np.float32)

    y = np.clip(y, -0.98, 0.98)
    sf.write(str(path), y, sr)
    return path


def test_analyze_synthetic_120bpm_click_track(tmp_path: Path):
    wav_path = _generate_click_track_wav(tmp_path / "click_120bpm.wav", bpm=120.0, duration_sec=24.0)
    lyrics = """
    [Verse 1]
    Neon streets under midnight rain
    Shadows moving through the chrome light

    [Chorus]
    Feel the pulse drop on the floor
    Running faster than before
    """

    result = analyze_audio(
        audio_path=wav_path,
        lyrics_raw=lyrics,
        target_clip_duration=8.0,
        skip_demucs=True,
        use_whisperx=False,
    )

    assert abs(result.duration_sec - 24.0) < 0.05
    assert 115.0 <= result.bpm <= 125.0
    assert len(result.beat_timestamps) >= 40
    assert len(result.downbeat_timestamps) >= 10
    assert len(result.energy_peaks) >= 1
    assert any(abs(p - 17.0) < 2.5 for p in result.energy_peaks)
    assert result.vocals_path is None
    assert len(result.aligned_lyrics) == 4

    # Contiguity & full-duration coverage invariants.
    windows = result.scene_windows
    assert len(windows) >= 3
    assert windows[0].start_sec == 0.0
    assert windows[-1].end_sec == result.duration_sec
    for idx in range(len(windows) - 1):
        assert windows[idx].end_sec == windows[idx + 1].start_sec
    for w in windows:
        assert 6.0 <= w.target_duration_sec <= 9.5
    assert abs(sum(w.target_duration_sec for w in windows) - result.duration_sec) < 0.01


@pytest.mark.parametrize("duration", [5.0, 16.0, 25.0, 33.7, 180.0])
def test_build_scene_windows_contiguity_and_bounds(duration: float):
    # 120 BPM -> bar downbeat every 2.0 seconds
    downbeats = [round(t, 3) for t in np.arange(0.0, duration, 2.0)]
    windows = build_scene_windows(downbeats=downbeats, duration=duration, target_sec=8.0)

    assert windows[0].start_sec == 0.0
    assert windows[-1].end_sec == round(duration, 3)
    for idx in range(len(windows) - 1):
        assert windows[idx].end_sec == windows[idx + 1].start_sec
        assert windows[idx].index == idx
    assert abs(sum(w.target_duration_sec for w in windows) - duration) < 0.01

    if duration >= 6.0:
        for w in windows:
            assert 6.0 <= w.target_duration_sec <= 9.5


def test_build_scene_windows_without_downbeats():
    windows = build_scene_windows(downbeats=[], duration=30.0, target_sec=8.0)
    assert windows[0].start_sec == 0.0
    assert windows[-1].end_sec == 30.0
    for idx in range(len(windows) - 1):
        assert windows[idx].end_sec == windows[idx + 1].start_sec
    assert abs(sum(w.target_duration_sec for w in windows) - 30.0) < 0.01


def test_align_lyrics_proportional_strips_headers(tmp_path: Path):
    wav_path = _generate_click_track_wav(tmp_path / "short.wav", bpm=120.0, duration_sec=16.0)
    lyrics = "[Intro]\n\nღამის ქალაქი ანათებს\n[Chorus]\nრიტმი მიგვყავს ბოლომდე\n"

    aligned = align_lyrics(wav_path, lyrics, duration_sec=16.0, use_whisperx=False)
    assert len(aligned) == 2
    assert aligned[0].text == "ღამის ქალაქი ანათებს"
    assert aligned[1].text == "რიტმი მიგვყავს ბოლომდე"
    assert aligned[0].start_sec == 0.0
    assert aligned[0].end_sec == aligned[1].start_sec
    assert aligned[-1].end_sec == 16.0


def test_extract_vocals_skip_and_mocked_demucs(tmp_path: Path):
    wav_path = _generate_click_track_wav(tmp_path / "track.wav", bpm=120.0, duration_sec=4.0)

    assert extract_vocals(wav_path, skip_demucs=True) is None

    out_dir = tmp_path / "stems"

    def fake_run(cmd, check, capture_output, text):
        vocals_file = out_dir / "htdemucs" / "track" / "vocals.wav"
        vocals_file.parent.mkdir(parents=True, exist_ok=True)
        vocals_file.write_bytes(b"RIFF")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    with (
        patch("app.services.audio_analyzer.importlib.util.find_spec", return_value=object()),
        patch("app.services.audio_analyzer.subprocess.run", side_effect=fake_run) as mock_run,
    ):
        vocals = extract_vocals(wav_path, output_dir=out_dir, skip_demucs=False)

    assert vocals is not None
    assert Path(vocals).name == "vocals.wav"
    assert Path(vocals).is_file()
    mock_run.assert_called_once()


def test_cli_analyze_generates_valid_json_from_mp3(tmp_path: Path):
    wav_path = _generate_click_track_wav(tmp_path / "track.wav", bpm=120.0, duration_sec=24.0)
    mp3_path = tmp_path / "track.mp3"

    subprocess.run(
        [get_settings().ffmpeg_bin, "-y", "-i", str(wav_path), "-b:a", "192k", str(mp3_path)],
        check=True,
        capture_output=True,
        text=True,
    )

    lyrics_path = tmp_path / "lyrics.txt"
    lyrics_path.write_text(
        "[Verse 1]\nLine one on the beat\nLine two in the night\n[Chorus]\nDrop hits at the peak\n",
        encoding="utf-8",
    )
    out_json = tmp_path / "analysis.json"

    proc = subprocess.run(
        [
            sys.executable,
            str(BACKEND_DIR / "cli.py"),
            "analyze",
            str(mp3_path),
            "--lyrics",
            str(lyrics_path),
            "--out",
            str(out_json),
            "--skip-demucs",
        ],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, f"CLI failed: {proc.stderr}"
    assert out_json.is_file()

    parsed = AudioAnalysis.model_validate_json(out_json.read_text(encoding="utf-8"))
    assert 115.0 <= parsed.bpm <= 125.0
    assert len(parsed.scene_windows) >= 3
    assert parsed.scene_windows[0].start_sec == 0.0
    assert parsed.scene_windows[-1].end_sec == parsed.duration_sec
    for idx in range(len(parsed.scene_windows) - 1):
        assert parsed.scene_windows[idx].end_sec == parsed.scene_windows[idx + 1].start_sec
    assert len(parsed.aligned_lyrics) == 3
