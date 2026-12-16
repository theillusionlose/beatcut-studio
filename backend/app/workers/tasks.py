"""Celery asynchronous tasks for audio analysis and full music video rendering."""

from __future__ import annotations

import logging
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models.db_models import JobModel, ProjectModel, SceneModel
from app.models.schemas import AspectRatio, Scene, SpeedMode, TransitionType
from app.services.audio_analyzer import analyze_audio
from app.services.lipsync_service import (
    compute_lipsync_cache_hash,
    get_lipsync_provider,
    process_scene_with_lipsync,
)
from app.services.storage import get_storage
from app.services.video_assembler import assemble_music_video
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


def _update_job(
    db: Session,
    job_id: str,
    *,
    status: str | None = None,
    progress: int | None = None,
    current_step: str | None = None,
    error: str | None = None,
    result: dict | None = None,
) -> None:
    job = db.get(JobModel, job_id)
    if job is None:
        return
    if status is not None:
        job.status = status
    if progress is not None:
        job.progress = max(0, min(100, int(progress)))
    if current_step is not None:
        job.current_step = current_step
    if error is not None:
        job.error = error
    if result is not None:
        job.result = result
    job.updated_at = datetime.now(UTC)
    db.commit()


def _scene_model_to_schema(scene: SceneModel) -> Scene:
    return Scene(
        id=scene.id,
        project_id=scene.project_id,
        index=scene.index,
        start_sec=scene.start_sec,
        end_sec=scene.end_sec,
        target_duration_sec=scene.target_duration_sec,
        lyrics_segment=scene.lyrics_segment,
        scene_description=scene.scene_description,
        video_prompt=scene.video_prompt,
        lip_sync_enabled=scene.lip_sync_enabled,
        speed_mode=cast(SpeedMode, scene.speed_mode),
        transition_in=cast(TransitionType, scene.transition_in),
        raw_clip_url=scene.raw_clip_key,
        raw_clip_duration_sec=scene.raw_clip_duration_sec,
        lipsynced_clip_url=scene.lipsynced_clip_key,
        lipsync_cache_hash=scene.lipsync_cache_hash,
        status=scene.status,  # type: ignore[arg-type]
    )


@celery_app.task(name="beatcut.analyze_project")
def analyze_project_task(
    job_id: str,
    project_id: str,
    skip_demucs: bool = False,
) -> dict:
    """Download project audio from storage, run Stage 1 audio analysis, and persist results."""
    db = SessionLocal()
    storage = get_storage()
    try:
        project = db.get(ProjectModel, project_id)
        if project is None:
            raise ValueError(f"Project not found: {project_id}")
        if not project.audio_key:
            raise ValueError("Project has no uploaded audio file.")

        project.status = "analyzing"
        db.commit()
        _update_job(db, job_id, status="running", progress=10, current_step="Downloading audio")

        with tempfile.TemporaryDirectory(prefix="beatcut_analyze_") as tmp_dir:
            tmp_root = Path(tmp_dir)
            ext = Path(project.audio_key).suffix or ".mp3"
            local_audio = tmp_root / f"audio{ext}"
            storage.download_file(project.audio_key, local_audio)

            _update_job(db, job_id, progress=40, current_step="Analyzing beats, energy, and lyrics")
            try:
                analysis = analyze_audio(
                    audio_path=local_audio,
                    lyrics_raw=project.lyrics_raw,
                    target_clip_duration=project.target_clip_duration,
                    skip_demucs=skip_demucs,
                    vocals_output_dir=tmp_root / "stems",
                )
            except RuntimeError as exc:
                if not skip_demucs and "Demucs is not installed" in str(exc):
                    logger.warning("Demucs unavailable in worker; retrying with skip_demucs=True.")
                    analysis = analyze_audio(
                        audio_path=local_audio,
                        lyrics_raw=project.lyrics_raw,
                        target_clip_duration=project.target_clip_duration,
                        skip_demucs=True,
                    )
                else:
                    raise

            vocals_key: str | None = None
            if analysis.vocals_path and Path(analysis.vocals_path).is_file():
                _update_job(db, job_id, progress=80, current_step="Uploading vocal stem")
                vocals_key = f"projects/{project_id}/vocals.wav"
                storage.upload_file(analysis.vocals_path, vocals_key, content_type="audio/wav")

            _update_job(db, job_id, progress=92, current_step="Saving analysis")
            project.vocals_key = vocals_key
            project.audio_analysis = analysis.model_dump()
            project.status = "draft"
            db.commit()

        result_payload = {
            "project_id": project_id,
            "bpm": analysis.bpm,
            "duration_sec": analysis.duration_sec,
            "scene_window_count": len(analysis.scene_windows),
        }
        _update_job(
            db,
            job_id,
            status="completed",
            progress=100,
            current_step="Analysis completed",
            result=result_payload,
        )
        return result_payload
    except Exception as exc:
        logger.exception("analyze_project_task failed for project %s", project_id)
        project = db.get(ProjectModel, project_id)
        if project is not None:
            project.status = "failed"
            db.commit()
        _update_job(
            db,
            job_id,
            status="failed",
            current_step="Analysis failed",
            error=str(exc),
        )
        raise
    finally:
        db.close()


@celery_app.task(name="beatcut.render_project")
def render_project_task(
    job_id: str,
    project_id: str,
    lipsync_provider: str | None = None,
) -> dict:
    """Run conditional lip-sync (with storage caching) and assemble the final beat-synced MP4."""
    db = SessionLocal()
    storage = get_storage()
    try:
        project = db.get(ProjectModel, project_id)
        if project is None:
            raise ValueError(f"Project not found: {project_id}")
        if not project.audio_key:
            raise ValueError("Project has no master audio file.")

        scenes_db = list(
            db.scalars(
                select(SceneModel)
                .where(SceneModel.project_id == project_id)
                .order_by(SceneModel.index)
            )
        )
        if not scenes_db:
            raise ValueError("Project has no generated scenes.")
        missing = [s.index for s in scenes_db if not s.raw_clip_key]
        if missing:
            raise ValueError(f"Missing uploaded video clips for scene indices: {missing}")

        project.status = "rendering"
        db.commit()
        _update_job(db, job_id, status="running", progress=5, current_step="Downloading project media")

        provider = get_lipsync_provider(lipsync_provider)
        beats: list[float] = []
        if project.audio_analysis and isinstance(project.audio_analysis, dict):
            beats = [float(b) for b in project.audio_analysis.get("beat_timestamps", [])]

        aspect_ratio = cast(AspectRatio, project.aspect_ratio)
        total_scenes = len(scenes_db)
        lipsync_calls = 0
        lipsync_cache_hits = 0

        with tempfile.TemporaryDirectory(prefix="beatcut_render_job_") as tmp_dir:
            tmp_root = Path(tmp_dir)
            cache_dir = tmp_root / "lipsync_cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            work_dir = tmp_root / "work"
            work_dir.mkdir(parents=True, exist_ok=True)

            audio_ext = Path(project.audio_key).suffix or ".mp3"
            local_audio = tmp_root / f"master{audio_ext}"
            storage.download_file(project.audio_key, local_audio)

            if project.vocals_key and storage.object_exists(project.vocals_key):
                local_vocals = tmp_root / "vocals.wav"
                storage.download_file(project.vocals_key, local_vocals)
            else:
                local_vocals = local_audio

            prepared_clips: list[Path] = []
            transitions: list[TransitionType] = []

            for i, scene_row in enumerate(scenes_db):
                step_pct = 15 + int((i / max(1, total_scenes)) * 60)
                step_label = (
                    f"Lip-sync & beat-fit scene {i + 1}/{total_scenes}"
                    if scene_row.lip_sync_enabled
                    else f"Beat-fitting scene {i + 1}/{total_scenes}"
                )
                _update_job(db, job_id, progress=step_pct, current_step=step_label)

                clip_ext = Path(scene_row.raw_clip_key or "").suffix or ".mp4"
                local_raw = tmp_root / f"raw_{scene_row.index:03d}{clip_ext}"
                storage.download_file(scene_row.raw_clip_key or "", local_raw)

                scene_schema = _scene_model_to_schema(scene_row)
                etag = scene_row.raw_clip_etag
                if scene_row.lip_sync_enabled and etag:
                    expected_hash = compute_lipsync_cache_hash(
                        etag, scene_row.start_sec, scene_row.end_sec, provider.name
                    )
                    remote_cache_key = f"lipsync_cache/{expected_hash}.mp4"
                    local_cached = cache_dir / f"{expected_hash}.mp4"
                    if not local_cached.is_file() and storage.object_exists(remote_cache_key):
                        storage.download_file(remote_cache_key, local_cached)

                if scene_row.lip_sync_enabled:
                    scene_row.status = "lipsyncing"
                    db.commit()

                prepared_path, updated_scene, called, hit = process_scene_with_lipsync(
                    raw_clip_path=local_raw,
                    scene=scene_schema,
                    vocals_path=local_vocals,
                    beat_timestamps=beats,
                    aspect_ratio=aspect_ratio,
                    provider=provider,
                    cache_dir=cache_dir,
                    work_dir=work_dir,
                    raw_clip_etag=etag,
                )

                if called and updated_scene.lipsync_cache_hash and updated_scene.lipsynced_clip_url:
                    remote_cache_key = f"lipsync_cache/{updated_scene.lipsync_cache_hash}.mp4"
                    storage.upload_file(
                        updated_scene.lipsynced_clip_url,
                        remote_cache_key,
                        content_type="video/mp4",
                    )
                    scene_row.lipsynced_clip_key = remote_cache_key
                    scene_row.lipsync_cache_hash = updated_scene.lipsync_cache_hash
                    lipsync_calls += 1
                elif hit and updated_scene.lipsync_cache_hash:
                    scene_row.lipsynced_clip_key = f"lipsync_cache/{updated_scene.lipsync_cache_hash}.mp4"
                    scene_row.lipsync_cache_hash = updated_scene.lipsync_cache_hash
                    lipsync_cache_hits += 1

                scene_row.status = "ready"
                db.commit()

                prepared_clips.append(prepared_path)
                transitions.append(cast(TransitionType, scene_row.transition_in))

            _update_job(db, job_id, progress=82, current_step="Assembling final beat-synced MP4")
            final_local = tmp_root / "final_music_video.mp4"
            assemble_music_video(
                prepared_clips=prepared_clips,
                original_audio_path=local_audio,
                transitions=transitions,
                output_path=final_local,
            )

            _update_job(db, job_id, progress=94, current_step="Uploading final video")
            final_key = f"projects/{project_id}/final_music_video.mp4"
            storage.upload_file(final_local, final_key, content_type="video/mp4")

            project.final_video_key = final_key
            project.status = "completed"
            db.commit()

        result_payload = {
            "project_id": project_id,
            "final_video_key": final_key,
            "lipsync_calls_made": lipsync_calls,
            "lipsync_cache_hits": lipsync_cache_hits,
        }
        _update_job(
            db,
            job_id,
            status="completed",
            progress=100,
            current_step="Render completed",
            result=result_payload,
        )
        return result_payload
    except Exception as exc:
        logger.exception("render_project_task failed for project %s", project_id)
        project = db.get(ProjectModel, project_id)
        if project is not None:
            project.status = "failed"
            db.commit()
        _update_job(
            db,
            job_id,
            status="failed",
            current_step="Render failed",
            error=str(exc),
        )
        raise
    finally:
        db.close()
