"""Stage 1 Audio Analysis Engine ('The Musician').

Extracts BPM, beat grid, downbeats, RMS energy peaks, vocal stems (Demucs),
aligned lyrics (WhisperX with proportional fallback), and beat-locked scene windows.
"""

from __future__ import annotations

import importlib.util
import logging
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import librosa
import numpy as np
from scipy.signal import find_peaks

from app.config import get_settings
from app.models.schemas import AlignedLyricLine, AudioAnalysis, SceneWindow

logger = logging.getLogger(__name__)

_SECTION_HEADER_RE = re.compile(r"^\s*\[[^\]]+\]\s*$")


def _load_audio_mono(audio_path: Path, sr: int = 22050) -> tuple[np.ndarray, int]:
    """Load an audio file as mono float32, falling back to FFmpeg decoding if needed."""
    if not audio_path.is_file():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    try:
        y, loaded_sr = librosa.load(str(audio_path), sr=sr, mono=True)
        return y, int(loaded_sr)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Direct librosa.load failed (%s); falling back to FFmpeg decode.", exc)

    ffmpeg_bin = get_settings().ffmpeg_bin
    if shutil.which(ffmpeg_bin) is None:
        raise RuntimeError(
            f"Could not load '{audio_path}' directly and '{ffmpeg_bin}' is not available on PATH."
        )

    with tempfile.TemporaryDirectory(prefix="beatcut_decode_") as tmp_dir:
        wav_path = Path(tmp_dir) / "decoded.wav"
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(audio_path),
                "-ac",
                "1",
                "-ar",
                str(sr),
                str(wav_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        y, loaded_sr = librosa.load(str(wav_path), sr=sr, mono=True)
        return y, int(loaded_sr)


def _detect_downbeats(
    beat_frames: np.ndarray,
    onset_env: np.ndarray,
    sr: int,
    hop_length: int = 512,
    beats_per_bar: int = 4,
) -> list[float]:
    """Select bar-1 downbeats (every 4th beat) aligned to the strongest metric phase."""
    if len(beat_frames) == 0:
        return []

    if len(beat_frames) < beats_per_bar:
        times = librosa.frames_to_time(beat_frames[:1], sr=sr, hop_length=hop_length)
        return [round(float(t), 3) for t in times]

    # Pick the phase (0..3) with highest mean onset strength (tie-break: earliest phase).
    best_phase = 0
    best_strength = -1.0
    max_frame = len(onset_env) - 1

    for phase in range(beats_per_bar):
        phase_frames = np.clip(beat_frames[phase::beats_per_bar], 0, max_frame)
        if len(phase_frames) == 0:
            continue
        strength = float(np.mean(onset_env[phase_frames]))
        if strength > best_strength + 1e-6:
            best_strength = strength
            best_phase = phase

    downbeat_frames = beat_frames[best_phase::beats_per_bar]
    downbeat_times = librosa.frames_to_time(downbeat_frames, sr=sr, hop_length=hop_length)
    return [round(float(t), 3) for t in downbeat_times]


def _detect_energy_peaks(
    y: np.ndarray,
    sr: int,
    hop_length: int = 512,
    min_distance_sec: float = 4.0,
) -> list[float]:
    """Detect high-energy drop/climax timestamps from smoothed RMS energy."""
    rms = librosa.feature.rms(y=y, hop_length=hop_length)[0]
    if len(rms) < 3:
        return []

    fps = sr / hop_length
    smooth_win = max(1, round(fps * 0.75))
    if smooth_win > 1 and len(rms) >= smooth_win:
        kernel = np.ones(smooth_win, dtype=np.float64) / smooth_win
        rms_smooth = np.convolve(rms, kernel, mode="same")
    else:
        rms_smooth = rms.astype(np.float64)

    std = float(np.std(rms_smooth))
    if std < 1e-6:
        return []

    mean = float(np.mean(rms_smooth))
    min_distance_frames = max(1, round(min_distance_sec * fps))
    peaks, _ = find_peaks(
        rms_smooth,
        distance=min_distance_frames,
        height=mean + 0.5 * std,
        prominence=0.25 * std,
    )
    peak_times = librosa.frames_to_time(peaks, sr=sr, hop_length=hop_length)
    return [round(float(t), 3) for t in peak_times]


def extract_vocals(
    audio_path: str | Path,
    output_dir: str | Path | None = None,
    skip_demucs: bool = False,
    model_name: str = "htdemucs",
) -> str | None:
    """Separate vocals from instrumental using Demucs.

    Returns the path to the generated ``vocals.wav`` file, or ``None`` when
    ``skip_demucs=True``.
    """
    if skip_demucs:
        return None

    source = Path(audio_path)
    if not source.is_file():
        raise FileNotFoundError(f"Audio file not found: {source}")

    if importlib.util.find_spec("demucs") is None and shutil.which("demucs") is None:
        raise RuntimeError(
            "Demucs is not installed in this environment. "
            "Install 'demucs' or pass skip_demucs=True / --skip-demucs for fast local runs."
        )

    target_dir = Path(output_dir) if output_dir else source.parent / "separated"
    target_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "demucs",
        "--two-stems=vocals",
        "-n",
        model_name,
        "-o",
        str(target_dir),
        str(source),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)

    vocals_file = target_dir / model_name / source.stem / "vocals.wav"
    if not vocals_file.is_file():
        matches = list(target_dir.rglob("vocals.wav"))
        if not matches:
            raise FileNotFoundError(
                f"Demucs finished but vocals.wav was not found under {target_dir}."
            )
        vocals_file = matches[0]

    return str(vocals_file)


def _clean_lyric_lines(lyrics_raw: str) -> list[str]:
    """Extract non-empty singable lyric lines, stripping section headers like [Chorus]."""
    lines: list[str] = []
    for raw_line in lyrics_raw.splitlines():
        stripped = raw_line.strip()
        if not stripped or _SECTION_HEADER_RE.match(stripped):
            continue
        lines.append(stripped)
    return lines


def _align_lyrics_proportional(
    lines: list[str],
    duration_sec: float,
) -> list[AlignedLyricLine]:
    """Distribute lyric lines proportionally by character weight across [0, duration_sec]."""
    if not lines or duration_sec <= 0:
        return []

    weights = [max(len(line), 1) for line in lines]
    total_weight = sum(weights)

    aligned: list[AlignedLyricLine] = []
    cursor = 0.0
    for idx, (line, weight) in enumerate(zip(lines, weights, strict=True)):
        start_sec = round(cursor, 3)
        if idx == len(lines) - 1:
            end_sec = round(duration_sec, 3)
        else:
            cursor += duration_sec * (weight / total_weight)
            end_sec = round(min(cursor, duration_sec), 3)
            if end_sec <= start_sec:
                end_sec = round(min(start_sec + 0.001, duration_sec), 3)

        aligned.append(
            AlignedLyricLine(
                text=line,
                start_sec=start_sec,
                end_sec=end_sec,
            )
        )
    return aligned


def _try_whisperx_align(
    audio_path: Path,
    lines: list[str],
    duration_sec: float,
) -> list[AlignedLyricLine] | None:
    """Attempt forced alignment with WhisperX when installed and CUDA GPU is available."""
    if importlib.util.find_spec("whisperx") is None or importlib.util.find_spec("torch") is None:
        return None

    try:
        import torch  # type: ignore[import-not-found]
        import whisperx  # type: ignore[import-not-found]

        if not torch.cuda.is_available():
            logger.info("WhisperX detected but CUDA GPU is unavailable; using proportional fallback.")
            return None

        device = "cuda"
        audio = whisperx.load_audio(str(audio_path))
        model = whisperx.load_model("base", device, compute_type="float16")
        result = model.transcribe(audio, batch_size=8)
        language_code = result.get("language", "en")

        align_model, metadata = whisperx.load_align_model(
            language_code=language_code,
            device=device,
        )
        # Provide the known lyric lines as coarse segments for forced alignment.
        coarse = [
            {
                "text": item.text,
                "start": item.start_sec,
                "end": item.end_sec,
            }
            for item in _align_lyrics_proportional(lines, duration_sec)
        ]
        aligned_res = whisperx.align(coarse, align_model, metadata, audio, device)
        segments = aligned_res.get("segments", [])
        if not segments:
            return None

        output: list[AlignedLyricLine] = []
        for seg in segments:
            text = str(seg.get("text", "")).strip()
            if not text:
                continue
            start_s = round(max(0.0, float(seg.get("start", 0.0))), 3)
            end_s = round(min(duration_sec, max(start_s, float(seg.get("end", start_s)))), 3)
            output.append(AlignedLyricLine(text=text, start_sec=start_s, end_sec=end_s))
        return output or None
    except Exception as exc:  # noqa: BLE001
        logger.warning("WhisperX alignment failed (%s); falling back to proportional alignment.", exc)
        return None


def align_lyrics(
    audio_path: str | Path,
    lyrics_raw: str,
    duration_sec: float | None = None,
    use_whisperx: bool = True,
) -> list[AlignedLyricLine]:
    """Align raw lyrics to the audio track using WhisperX or proportional fallback."""
    lines = _clean_lyric_lines(lyrics_raw)
    if not lines:
        return []

    source = Path(audio_path)
    if duration_sec is None:
        y, sr = _load_audio_mono(source)
        duration_sec = round(float(librosa.get_duration(y=y, sr=sr)), 3)

    if use_whisperx:
        whisperx_result = _try_whisperx_align(source, lines, duration_sec)
        if whisperx_result is not None:
            return whisperx_result

    return _align_lyrics_proportional(lines, duration_sec)


def _match_lyrics_to_window(
    aligned_lyrics: list[AlignedLyricLine],
    start_sec: float,
    end_sec: float,
    is_last: bool,
) -> str:
    """Return lyric lines whose midpoint falls inside [start_sec, end_sec)."""
    matched: list[str] = []
    for line in aligned_lyrics:
        midpoint = (line.start_sec + line.end_sec) / 2.0
        if is_last:
            in_window = start_sec <= midpoint <= end_sec
        else:
            in_window = start_sec <= midpoint < end_sec
        if in_window:
            matched.append(line.text)
    return "\n".join(matched)


def _solve_downbeat_windows_dp(
    sorted_downbeats: list[float],
    total_duration: float,
    target_sec: float,
    min_sec: float,
    max_sec: float,
) -> list[float] | None:
    """Find an exact downbeat-aligned partition where every window is in [min_sec, max_sec]."""
    points = [0.0, *sorted_downbeats, total_duration]
    n = len(points)
    inf = float("inf")
    cost = [inf] * n
    prev = [-1] * n
    cost[0] = 0.0

    for i in range(n - 1):
        if cost[i] == inf:
            continue
        start_t = points[i]
        for j in range(i + 1, n):
            span = points[j] - start_t
            if span < min_sec - 1e-6:
                continue
            if span > max_sec + 1e-6:
                break
            candidate_cost = cost[i] + (span - target_sec) ** 2
            if candidate_cost < cost[j]:
                cost[j] = candidate_cost
                prev[j] = i

    if cost[n - 1] == inf:
        return None

    cuts: list[float] = []
    idx = n - 1
    while idx != -1:
        cuts.append(points[idx])
        idx = prev[idx]
    cuts.reverse()
    return cuts


def _build_fallback_cut_points(
    sorted_downbeats: list[float],
    total_duration: float,
    target_sec: float,
    min_sec: float,
    max_sec: float,
) -> list[float]:
    """Fallback splitter when downbeats are missing or too sparse for an exact DP solution."""
    num_windows = max(1, round(total_duration / target_sec))
    while total_duration / num_windows > max_sec:
        num_windows += 1
    while num_windows > 1 and total_duration / num_windows < min_sec:
        num_windows -= 1

    step = total_duration / num_windows
    cut_points: list[float] = [0.0]
    for i in range(1, num_windows):
        ideal = i * step
        prev_cut = cut_points[-1]
        remaining_windows = num_windows - i
        low = max(prev_cut + min_sec, total_duration - remaining_windows * max_sec)
        high = min(prev_cut + max_sec, total_duration - remaining_windows * min_sec)
        candidates = [db for db in sorted_downbeats if low - 1e-6 <= db <= high + 1e-6]
        if candidates:
            chosen = min(candidates, key=lambda db: abs(db - ideal))
        else:
            chosen = round(min(max(ideal, low), high), 3)
        cut_points.append(chosen)
    cut_points.append(total_duration)
    return cut_points


def build_scene_windows(
    downbeats: list[float],
    duration: float,
    target_sec: float = 8.0,
    min_sec: float = 6.0,
    max_sec: float = 9.5,
    aligned_lyrics: list[AlignedLyricLine] | None = None,
) -> list[SceneWindow]:
    """Split a track into contiguous beat-locked scene windows spanning [0.0, duration].

    Guarantees:
    - ``windows[0].start_sec == 0.0``
    - ``windows[-1].end_sec == round(duration, 3)``
    - ``windows[i].end_sec == windows[i + 1].start_sec`` for every adjacent pair
    - Each window targets ``[min_sec, max_sec]`` seconds snapped to ``downbeats``
      whenever a suitable downbeat exists.
    """
    total_duration = round(float(duration), 3)
    if total_duration <= 0:
        raise ValueError("Track duration must be positive.")

    sorted_downbeats = sorted({round(float(d), 3) for d in downbeats if 0.0 < d < total_duration})
    lyrics = aligned_lyrics or []

    if total_duration <= max_sec + 1e-6:
        cut_points = [0.0, total_duration]
    else:
        cut_points = _solve_downbeat_windows_dp(
            sorted_downbeats=sorted_downbeats,
            total_duration=total_duration,
            target_sec=target_sec,
            min_sec=min_sec,
            max_sec=max_sec,
        )
        if cut_points is None:
            cut_points = _build_fallback_cut_points(
                sorted_downbeats=sorted_downbeats,
                total_duration=total_duration,
                target_sec=target_sec,
                min_sec=min_sec,
                max_sec=max_sec,
            )

    windows: list[SceneWindow] = []
    num_windows = len(cut_points) - 1
    for idx in range(num_windows):
        start_s = cut_points[idx]
        end_s = cut_points[idx + 1]
        segment_lyrics = _match_lyrics_to_window(
            lyrics,
            start_s,
            end_s,
            is_last=(idx == num_windows - 1),
        )
        windows.append(
            SceneWindow(
                index=idx,
                start_sec=start_s,
                end_sec=end_s,
                target_duration_sec=round(end_s - start_s, 3),
                lyrics_segment=segment_lyrics,
            )
        )

    return windows


def analyze_audio(
    audio_path: str | Path,
    lyrics_raw: str = "",
    target_clip_duration: float = 8.0,
    skip_demucs: bool = False,
    vocals_output_dir: str | Path | None = None,
    use_whisperx: bool = True,
) -> AudioAnalysis:
    """Run full Stage 1 audio analysis on an audio file."""
    source = Path(audio_path)
    y, sr = _load_audio_mono(source, sr=22050)
    duration_sec = round(float(librosa.get_duration(y=y, sr=sr)), 3)

    hop_length = 512
    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop_length)
    tempo, beat_frames = librosa.beat.beat_track(
        onset_envelope=onset_env,
        sr=sr,
        hop_length=hop_length,
    )

    bpm = round(float(np.atleast_1d(tempo)[0]), 2)
    if bpm <= 0.0:
        bpm = 120.0

    beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop_length)
    beat_timestamps = [round(float(t), 3) for t in beat_times]
    downbeat_timestamps = _detect_downbeats(
        beat_frames=beat_frames,
        onset_env=onset_env,
        sr=sr,
        hop_length=hop_length,
    )
    energy_peaks = _detect_energy_peaks(y=y, sr=sr, hop_length=hop_length)

    aligned_lyrics = align_lyrics(
        audio_path=source,
        lyrics_raw=lyrics_raw,
        duration_sec=duration_sec,
        use_whisperx=use_whisperx,
    )
    vocals_path = extract_vocals(
        audio_path=source,
        output_dir=vocals_output_dir,
        skip_demucs=skip_demucs,
    )
    scene_windows = build_scene_windows(
        downbeats=downbeat_timestamps,
        duration=duration_sec,
        target_sec=target_clip_duration,
        aligned_lyrics=aligned_lyrics,
    )

    return AudioAnalysis(
        duration_sec=duration_sec,
        bpm=bpm,
        beat_timestamps=beat_timestamps,
        downbeat_timestamps=downbeat_timestamps,
        energy_peaks=energy_peaks,
        aligned_lyrics=aligned_lyrics,
        vocals_path=vocals_path,
        scene_windows=scene_windows,
    )
