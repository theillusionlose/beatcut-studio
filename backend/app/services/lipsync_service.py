"""Stage 4 Conditional Lip-Sync Pipeline & Content-Addressed Caching.

Golden Rule (PRD Section 9):
NEVER apply setpts speed scaling to an already lip-synced clip.
Always: (1) fit raw clip to target_duration_sec via auto_fit,
(2) slice vocals.wav to [start_sec, end_sec],
(3) run LipSyncProvider, and
(4) pass the lip-synced clip through trim_only during final assembly.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path

import httpx
from pydantic import BaseModel, Field

from app.config import get_settings
from app.models.schemas import AspectRatio, Scene, TransitionType
from app.services.video_assembler import (
    assemble_music_video,
    prepare_scene_clip,
    resolve_clips_for_scenes,
)


class RenderEstimate(BaseModel):
    """Pre-render summary of lip-sync work, cache hits, and estimated cost/time."""

    total_scenes: int
    lipsync_enabled_scenes: int
    lipsync_cached_scenes: int
    lipsync_to_process: int
    provider_name: str
    estimated_cost_usd: float = Field(ge=0.0)
    estimated_seconds: int = Field(ge=0)


class RenderPipelineResult(BaseModel):
    """Summary returned by the full conditional lip-sync + beat-sync render pipeline."""

    output_path: str
    scenes: list[Scene]
    lipsync_calls_made: int = 0
    lipsync_cache_hits: int = 0
    lipsync_skipped: int = 0


def compute_clip_etag(clip_path: str | Path) -> str:
    """Compute a deterministic SHA-256 content hash for a local raw clip file."""
    path = Path(clip_path)
    if not path.is_file():
        raise FileNotFoundError(f"Clip file not found: {path}")

    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_lipsync_cache_hash(
    raw_clip_etag: str,
    start_sec: float,
    end_sec: float,
    provider_name: str,
) -> str:
    """Compute cache key sha256(raw_clip_etag + start_sec + end_sec + provider_name)."""
    payload = f"{raw_clip_etag}|{start_sec:.3f}|{end_sec:.3f}|{provider_name.strip().lower()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def slice_audio_segment(
    audio_path: str | Path,
    start_sec: float,
    end_sec: float,
    output_path: str | Path,
) -> Path:
    """Cut the exact [start_sec, end_sec] segment from vocals/audio as 16kHz mono WAV."""
    source = Path(audio_path)
    if not source.is_file():
        raise FileNotFoundError(f"Audio/vocals file not found: {source}")

    duration = round(end_sec - start_sec, 4)
    if duration <= 0:
        raise ValueError(f"Invalid audio slice range: [{start_sec}, {end_sec}].")

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    ffmpeg_bin = get_settings().ffmpeg_bin
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-ss",
            f"{start_sec:.4f}",
            "-t",
            f"{duration:.4f}",
            "-i",
            str(source),
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(out_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return out_path


class LipSyncProvider(ABC):
    """Abstract interface for open-source or hosted Lip-Sync providers."""

    name: str = "base"
    cost_per_scene_usd: float = 0.0
    seconds_per_scene: int = 15

    @abstractmethod
    def generate(
        self,
        video_path: Path,
        audio_segment_path: Path,
        output_path: Path,
    ) -> Path:
        """Apply lip-sync from ``audio_segment_path`` onto ``video_path`` and write ``output_path``."""


class MockLipSyncProvider(LipSyncProvider):
    """Zero-cost local test provider that stamps a [LIPSYNC_MOCK] watermark via FFmpeg."""

    name = "mock"
    cost_per_scene_usd = 0.0
    seconds_per_scene = 2

    def __init__(self) -> None:
        self.call_count = 0

    @staticmethod
    def _watermark_filter() -> str:
        # Use Windows Arial if available for crisp [LIPSYNC_MOCK] text; fall back safely to drawbox.
        arial = Path("C:/Windows/Fonts/arial.ttf")
        if arial.is_file():
            return (
                "drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':"
                "text='[LIPSYNC_MOCK]':x=24:y=24:fontsize=36:"
                "fontcolor=white:box=1:boxcolor=black@0.65:boxborderw=8"
            )
        return "drawbox=x=20:y=20:w=280:h=56:color=black@0.7:t=fill"

    def generate(
        self,
        video_path: Path,
        audio_segment_path: Path,
        output_path: Path,
    ) -> Path:
        if not video_path.is_file():
            raise FileNotFoundError(f"Input video not found: {video_path}")
        if not audio_segment_path.is_file():
            raise FileNotFoundError(f"Input vocal slice not found: {audio_segment_path}")

        self.call_count += 1
        output_path.parent.mkdir(parents=True, exist_ok=True)
        ffmpeg_bin = get_settings().ffmpeg_bin

        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(video_path),
                "-vf",
                self._watermark_filter(),
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(output_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return output_path


class _HttpGpuLipSyncProvider(LipSyncProvider):
    """Base HTTP client for self-hosted / Modal / RunPod open-source GPU lip-sync workers."""

    def __init__(
        self,
        api_url: str | None = None,
        api_key: str | None = None,
        timeout_sec: float = 300.0,
    ) -> None:
        settings = get_settings()
        self.api_url = (api_url if api_url is not None else settings.lipsync_api_url).strip()
        self.api_key = (api_key if api_key is not None else settings.lipsync_api_key).strip()
        self.timeout_sec = timeout_sec

        if not self.api_url:
            raise ValueError(
                f"LIPSYNC_API_URL is required for provider '{self.name}'. "
                "Configure a local/Modal/RunPod GPU worker URL or use MockLipSyncProvider."
            )

    def generate(
        self,
        video_path: Path,
        audio_segment_path: Path,
        output_path: Path,
    ) -> Path:
        headers: dict[str, str] = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        with (
            video_path.open("rb") as v_fh,
            audio_segment_path.open("rb") as a_fh,
        ):
            files = {
                "video": (video_path.name, v_fh, "video/mp4"),
                "audio": (audio_segment_path.name, a_fh, "audio/wav"),
            }
            data = {"provider": self.name}
            with httpx.Client(timeout=self.timeout_sec) as client:
                response = client.post(
                    self.api_url,
                    files=files,
                    data=data,
                    headers=headers,
                )
                response.raise_for_status()

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(response.content)
        return output_path


class MuseTalkProvider(_HttpGpuLipSyncProvider):
    """Open-source MuseTalk GPU worker provider ($0 API fee on self-hosted GPU)."""

    name = "musetalk"
    cost_per_scene_usd = 0.0
    seconds_per_scene = 15


class LatentSyncProvider(_HttpGpuLipSyncProvider):
    """Open-source LatentSync GPU worker provider ($0 API fee on self-hosted GPU)."""

    name = "latentsync"
    cost_per_scene_usd = 0.0
    seconds_per_scene = 20


def get_lipsync_provider(provider_name: str | None = None) -> LipSyncProvider:
    """Instantiate the configured LipSyncProvider."""
    selected = (provider_name or get_settings().lipsync_provider).strip().lower()
    if selected == "mock":
        return MockLipSyncProvider()
    if selected == "musetalk":
        return MuseTalkProvider()
    if selected == "latentsync":
        return LatentSyncProvider()
    raise ValueError(
        f"Unsupported lip-sync provider: '{selected}'. "
        "Expected 'mock', 'musetalk', or 'latentsync'."
    )


def estimate_render(
    scenes: list[Scene],
    provider_name: str | None = None,
    cache_dir: str | Path | None = None,
    raw_clip_etags: dict[int, str] | None = None,
) -> RenderEstimate:
    """Compute pre-render lip-sync counts, cache hits, and estimated cost/time."""
    selected = (provider_name or get_settings().lipsync_provider).strip().lower()
    cost_per_scene = 0.0
    secs_per_scene = 2 if selected == "mock" else 18

    cache_root = Path(cache_dir) if cache_dir else None
    etags = raw_clip_etags or {}

    enabled_count = 0
    cached_count = 0
    for scene in scenes:
        if not scene.lip_sync_enabled:
            continue
        enabled_count += 1

        etag = etags.get(scene.index)
        if etag:
            expected_hash = compute_lipsync_cache_hash(
                etag, scene.start_sec, scene.end_sec, selected
            )
            if (
                scene.lipsync_cache_hash == expected_hash
                and scene.lipsynced_clip_url
                and Path(scene.lipsynced_clip_url).is_file()
            ):
                cached_count += 1
                continue
            if cache_root and (cache_root / f"{expected_hash}.mp4").is_file():
                cached_count += 1

    to_process = enabled_count - cached_count
    return RenderEstimate(
        total_scenes=len(scenes),
        lipsync_enabled_scenes=enabled_count,
        lipsync_cached_scenes=cached_count,
        lipsync_to_process=to_process,
        provider_name=selected,
        estimated_cost_usd=round(to_process * cost_per_scene, 4),
        estimated_seconds=to_process * secs_per_scene + max(5, len(scenes) * 2),
    )


def process_scene_with_lipsync(
    *,
    raw_clip_path: str | Path,
    scene: Scene,
    vocals_path: str | Path,
    beat_timestamps: list[float],
    aspect_ratio: AspectRatio,
    provider: LipSyncProvider,
    cache_dir: str | Path,
    work_dir: str | Path,
    raw_clip_etag: str | None = None,
    fps: int = 30,
) -> tuple[Path, Scene, bool, bool]:
    """Prepare a single scene clip, running conditional lip-sync with caching when enabled.

    Returns ``(prepared_clip_path, updated_scene, provider_called, cache_hit)``.
    """
    raw_path = Path(raw_clip_path)
    work_root = Path(work_dir)
    work_root.mkdir(parents=True, exist_ok=True)
    final_prep_path = work_root / f"prepared_{scene.index:03d}.mp4"

    # Lip-sync OFF: skip provider completely and apply scene's configured speed_mode.
    if not scene.lip_sync_enabled:
        prepared = prepare_scene_clip(
            clip_path=raw_path,
            scene=scene,
            beat_timestamps=beat_timestamps,
            aspect_ratio=aspect_ratio,
            output_path=final_prep_path,
            fps=fps,
        )
        updated = scene.model_copy(update={"status": "ready"})
        return prepared, updated, False, False

    # Lip-sync ON: check cache hash first.
    etag = raw_clip_etag or compute_clip_etag(raw_path)
    cache_hash = compute_lipsync_cache_hash(
        raw_clip_etag=etag,
        start_sec=scene.start_sec,
        end_sec=scene.end_sec,
        provider_name=provider.name,
    )
    cache_root = Path(cache_dir)
    cache_root.mkdir(parents=True, exist_ok=True)
    cached_file = cache_root / f"{cache_hash}.mp4"

    provider_called = False
    cache_hit = False

    if (
        scene.lipsync_cache_hash == cache_hash
        and scene.lipsynced_clip_url
        and Path(scene.lipsynced_clip_url).is_file()
    ):
        lipsynced_path = Path(scene.lipsynced_clip_url)
        cache_hit = True
    elif cached_file.is_file():
        lipsynced_path = cached_file
        cache_hit = True
    else:
        # Step 1 (Golden Rule): Fit raw clip to target_duration_sec FIRST via auto_fit.
        pre_fit_scene = scene.model_copy(
            update={"speed_mode": "auto_fit", "lipsynced_clip_url": None}
        )
        fitted_path = work_root / f"prefit_{scene.index:03d}.mp4"
        prepare_scene_clip(
            clip_path=raw_path,
            scene=pre_fit_scene,
            beat_timestamps=beat_timestamps,
            aspect_ratio=aspect_ratio,
            output_path=fitted_path,
            fps=fps,
        )

        # Step 2: Slice vocals.wav to exact [start_sec, end_sec].
        vocal_slice_path = work_root / f"vocals_{scene.index:03d}.wav"
        slice_audio_segment(
            audio_path=vocals_path,
            start_sec=scene.start_sec,
            end_sec=scene.end_sec,
            output_path=vocal_slice_path,
        )

        # Step 3: Run LipSyncProvider and persist to cache.
        tmp_lipsync_out = work_root / f"lipsync_tmp_{scene.index:03d}.mp4"
        provider.generate(
            video_path=fitted_path,
            audio_segment_path=vocal_slice_path,
            output_path=tmp_lipsync_out,
        )
        shutil.copy2(tmp_lipsync_out, cached_file)
        lipsynced_path = cached_file
        provider_called = True

    updated_scene = scene.model_copy(
        update={
            "lipsynced_clip_url": str(lipsynced_path),
            "lipsync_cache_hash": cache_hash,
            "status": "ready",
        }
    )

    # Step 4 (Golden Rule): Pass lip-synced clip through trim_only (NEVER setpts!).
    trim_only_scene = updated_scene.model_copy(update={"speed_mode": "trim_only"})
    prepared = prepare_scene_clip(
        clip_path=lipsynced_path,
        scene=trim_only_scene,
        beat_timestamps=beat_timestamps,
        aspect_ratio=aspect_ratio,
        output_path=final_prep_path,
        fps=fps,
    )
    return prepared, updated_scene, provider_called, cache_hit


def render_with_conditional_lipsync(
    *,
    scenes: list[Scene],
    clips_dir: str | Path,
    original_audio_path: str | Path,
    vocals_path: str | Path | None,
    beat_timestamps: list[float],
    aspect_ratio: AspectRatio,
    output_path: str | Path,
    provider: LipSyncProvider | None = None,
    cache_dir: str | Path | None = None,
    fps: int = 30,
) -> RenderPipelineResult:
    """Run the full Stage 4 + Stage 3 render pipeline (Conditional Lip-Sync + Beat-Sync Assembly)."""
    raw_clips = resolve_clips_for_scenes(clips_dir, scenes)
    active_provider = provider or get_lipsync_provider()
    effective_vocals = Path(vocals_path) if vocals_path else Path(original_audio_path)

    cache_root = Path(cache_dir) if cache_dir else Path(output_path).parent / ".lipsync_cache"
    cache_root.mkdir(parents=True, exist_ok=True)

    calls_made = 0
    cache_hits = 0
    skipped = 0
    updated_scenes: list[Scene] = []
    prepared_clips: list[Path] = []
    transitions: list[TransitionType] = []

    with tempfile.TemporaryDirectory(prefix="beatcut_render_") as tmp_dir:
        for scene, raw_clip in zip(scenes, raw_clips, strict=True):
            prepared_path, updated_scene, called, hit = process_scene_with_lipsync(
                raw_clip_path=raw_clip,
                scene=scene,
                vocals_path=effective_vocals,
                beat_timestamps=beat_timestamps,
                aspect_ratio=aspect_ratio,
                provider=active_provider,
                cache_dir=cache_root,
                work_dir=tmp_dir,
                fps=fps,
            )
            prepared_clips.append(prepared_path)
            updated_scenes.append(updated_scene)
            transitions.append(updated_scene.transition_in)

            if not scene.lip_sync_enabled:
                skipped += 1
            elif called:
                calls_made += 1
            elif hit:
                cache_hits += 1

        final_video = assemble_music_video(
            prepared_clips=prepared_clips,
            original_audio_path=original_audio_path,
            transitions=transitions,
            output_path=output_path,
            fps=fps,
        )

    return RenderPipelineResult(
        output_path=str(final_video),
        scenes=updated_scenes,
        lipsync_calls_made=calls_made,
        lipsync_cache_hits=cache_hits,
        lipsync_skipped=skipped,
    )
