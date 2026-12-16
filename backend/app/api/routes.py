"""FastAPI REST API routes matching PRD Section 5."""

from __future__ import annotations

import mimetypes
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.db import get_db
from app.models.db_models import JobModel, ProjectModel, SceneModel
from app.models.schemas import (
    AspectRatio,
    AudioAnalysis,
    CharacterBible,
    Scene,
    SpeedMode,
    TransitionType,
)
from app.services.lipsync_service import (
    RenderEstimate,
    compute_lipsync_cache_hash,
)
from app.services.script_generator import (
    generate_script,
    get_llm_provider,
    regenerate_single_scene_prompt,
)
from app.services.storage import StorageService, get_storage
from app.services.video_assembler import VideoProbeInfo, probe_video
from app.workers.tasks import analyze_project_task, render_project_task

router = APIRouter()

ProjectStatus = Literal["draft", "analyzing", "script_ready", "rendering", "completed", "failed"]


# ---------------------------------------------------------------------------
# Request / Response Schemas
# ---------------------------------------------------------------------------


class CreateProjectRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    music_style: str = Field(min_length=1, max_length=120)
    aspect_ratio: AspectRatio = "16:9"
    target_clip_duration: float = Field(default=8.0, ge=5.0, le=10.0)
    lyrics_raw: str = ""
    character_bible: CharacterBible


class UploadUrlRequest(BaseModel):
    filename: str = Field(default="media.mp4", min_length=1, max_length=255)
    content_type: str = Field(default="application/octet-stream", min_length=1, max_length=120)


class UploadUrlResponse(BaseModel):
    upload_url: str
    object_key: str
    expires_in: int = 3600


class AnalyzeRequest(BaseModel):
    skip_demucs: bool = False


class GenerateScriptRequest(BaseModel):
    provider: Literal["gemini", "mock"] | None = None


class UpdateSceneRequest(BaseModel):
    lip_sync_enabled: bool | None = None
    speed_mode: SpeedMode | None = None
    video_prompt: str | None = None
    scene_description: str | None = None
    transition_in: TransitionType | None = None


class RegeneratePromptRequest(BaseModel):
    lip_sync_enabled: bool | None = None
    provider: Literal["gemini", "mock"] | None = None


class RenderRequest(BaseModel):
    lipsync_provider: Literal["mock", "musetalk", "latentsync"] | None = None


class JobCreatedResponse(BaseModel):
    job_id: str
    status: str


class JobResponse(BaseModel):
    id: str
    project_id: str
    job_type: str
    status: str
    progress: int
    current_step: str
    error: str | None = None
    result: dict | None = None
    created_at: datetime
    updated_at: datetime


class SceneResponse(Scene):
    """Scene payload returned by the REST API with presigned media URLs."""


class ProjectSummaryResponse(BaseModel):
    id: str
    title: str
    music_style: str
    aspect_ratio: AspectRatio
    target_clip_duration: float
    status: ProjectStatus
    scene_count: int
    created_at: datetime


class ProjectResponse(BaseModel):
    id: str
    title: str
    music_style: str
    aspect_ratio: AspectRatio
    target_clip_duration: float
    lyrics_raw: str
    character_bible: CharacterBible
    reference_image_urls: list[str] = Field(default_factory=list)
    audio_url: str | None = None
    vocals_url: str | None = None
    status: ProjectStatus
    audio_analysis: AudioAnalysis | None = None
    final_video_url: str | None = None
    created_at: datetime
    scenes: list[SceneResponse] = Field(default_factory=list)


class ConfirmUploadResponse(BaseModel):
    scene: SceneResponse
    probe: VideoProbeInfo


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _serialize_scene(row: SceneModel, storage: StorageService) -> SceneResponse:
    raw_url = storage.create_presigned_download_url(row.raw_clip_key) if row.raw_clip_key else None
    lipsync_url = (
        storage.create_presigned_download_url(row.lipsynced_clip_key)
        if row.lipsynced_clip_key
        else None
    )
    return SceneResponse(
        id=row.id,
        project_id=row.project_id,
        index=row.index,
        start_sec=row.start_sec,
        end_sec=row.end_sec,
        target_duration_sec=row.target_duration_sec,
        lyrics_segment=row.lyrics_segment,
        scene_description=row.scene_description,
        video_prompt=row.video_prompt,
        lip_sync_enabled=row.lip_sync_enabled,
        speed_mode=cast(SpeedMode, row.speed_mode),
        transition_in=cast(TransitionType, row.transition_in),
        raw_clip_url=raw_url,
        raw_clip_duration_sec=row.raw_clip_duration_sec,
        lipsynced_clip_url=lipsync_url,
        lipsync_cache_hash=row.lipsync_cache_hash,
        status=row.status,  # type: ignore[arg-type]
    )


def _serialize_project(project: ProjectModel, storage: StorageService) -> ProjectResponse:
    audio_url = (
        storage.create_presigned_download_url(project.audio_key) if project.audio_key else None
    )
    vocals_url = (
        storage.create_presigned_download_url(project.vocals_key) if project.vocals_key else None
    )
    final_url = (
        storage.create_presigned_download_url(project.final_video_key)
        if project.final_video_key
        else None
    )
    ref_keys = project.reference_image_keys or []
    ref_urls = [storage.create_presigned_download_url(k) for k in ref_keys]
    analysis = (
        AudioAnalysis.model_validate(project.audio_analysis) if project.audio_analysis else None
    )
    return ProjectResponse(
        id=project.id,
        title=project.title,
        music_style=project.music_style,
        aspect_ratio=cast(AspectRatio, project.aspect_ratio),
        target_clip_duration=project.target_clip_duration,
        lyrics_raw=project.lyrics_raw,
        character_bible=CharacterBible.model_validate(project.character_bible),
        reference_image_urls=ref_urls,
        audio_url=audio_url,
        vocals_url=vocals_url,
        status=cast(ProjectStatus, project.status),
        audio_analysis=analysis,
        final_video_url=final_url,
        created_at=project.created_at,
        scenes=[_serialize_scene(s, storage) for s in project.scenes],
    )


def _get_project_or_404(db: Session, project_id: str) -> ProjectModel:
    stmt = (
        select(ProjectModel)
        .options(selectinload(ProjectModel.scenes))
        .where(ProjectModel.id == project_id)
    )
    project = db.scalar(stmt)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


def _get_scene_or_404(db: Session, scene_id: str) -> SceneModel:
    scene = db.get(SceneModel, scene_id)
    if scene is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scene not found")
    return scene


# ---------------------------------------------------------------------------
# Endpoints (PRD Section 5)
# ---------------------------------------------------------------------------


@router.post("/projects", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: CreateProjectRequest,
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> ProjectResponse:
    project = ProjectModel(
        title=payload.title,
        music_style=payload.music_style,
        aspect_ratio=payload.aspect_ratio,
        target_clip_duration=payload.target_clip_duration,
        lyrics_raw=payload.lyrics_raw,
        character_bible=payload.character_bible.model_dump(),
        status="draft",
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return _serialize_project(project, storage)


@router.get("/projects", response_model=list[ProjectSummaryResponse])
def list_projects(db: Session = Depends(get_db)) -> list[ProjectSummaryResponse]:
    projects = list(
        db.scalars(
            select(ProjectModel)
            .options(selectinload(ProjectModel.scenes))
            .order_by(ProjectModel.created_at.desc())
        )
    )
    return [
        ProjectSummaryResponse(
            id=p.id,
            title=p.title,
            music_style=p.music_style,
            aspect_ratio=cast(AspectRatio, p.aspect_ratio),
            target_clip_duration=p.target_clip_duration,
            status=cast(ProjectStatus, p.status),
            scene_count=len(p.scenes),
            created_at=p.created_at,
        )
        for p in projects
    ]


@router.get("/projects/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: str,
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> ProjectResponse:
    project = _get_project_or_404(db, project_id)
    return _serialize_project(project, storage)


@router.post("/projects/{project_id}/audio-upload-url", response_model=UploadUrlResponse)
def get_audio_upload_url(
    project_id: str,
    payload: UploadUrlRequest | None = None,
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> UploadUrlResponse:
    project = _get_project_or_404(db, project_id)
    req = payload or UploadUrlRequest(filename="track.mp3", content_type="audio/mpeg")
    ext = Path(req.filename).suffix.lower() or ".mp3"
    object_key = f"projects/{project.id}/audio{ext}"

    storage.ensure_bucket()
    upload_url = storage.create_presigned_upload_url(
        key=object_key,
        content_type=req.content_type,
        expires_in=3600,
    )
    project.audio_key = object_key
    db.commit()

    return UploadUrlResponse(upload_url=upload_url, object_key=object_key, expires_in=3600)


@router.post("/projects/{project_id}/reference-image-upload-url", response_model=UploadUrlResponse)
def get_reference_image_upload_url(
    project_id: str,
    payload: UploadUrlRequest | None = None,
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> UploadUrlResponse:
    project = _get_project_or_404(db, project_id)
    req = payload or UploadUrlRequest(filename="character_ref.jpg", content_type="image/jpeg")
    ext = Path(req.filename).suffix.lower() or ".jpg"
    object_key = f"projects/{project.id}/references/{uuid4().hex[:10]}{ext}"

    storage.ensure_bucket()
    upload_url = storage.create_presigned_upload_url(
        key=object_key,
        content_type=req.content_type,
        expires_in=3600,
    )

    updated_keys = [*(project.reference_image_keys or []), object_key]
    project.reference_image_keys = updated_keys
    bible = dict(project.character_bible or {})
    bible["use_reference_images"] = True
    bible["reference_image_count"] = len(updated_keys)
    project.character_bible = bible
    db.commit()

    return UploadUrlResponse(upload_url=upload_url, object_key=object_key, expires_in=3600)


@router.post(
    "/projects/{project_id}/analyze",
    response_model=JobCreatedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_analyze(
    project_id: str,
    payload: AnalyzeRequest | None = None,
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> JobCreatedResponse:
    project = _get_project_or_404(db, project_id)
    if not project.audio_key or not storage.object_exists(project.audio_key):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Audio file must be uploaded before running analysis.",
        )

    req = payload or AnalyzeRequest()
    job = JobModel(
        project_id=project.id,
        job_type="analyze",
        status="queued",
        progress=0,
        current_step="Queued for audio analysis",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    analyze_project_task.delay(job.id, project.id, req.skip_demucs)
    db.refresh(job)
    return JobCreatedResponse(job_id=job.id, status=job.status)


@router.post("/projects/{project_id}/generate-script", response_model=ProjectResponse)
def trigger_generate_script(
    project_id: str,
    payload: GenerateScriptRequest | None = None,
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> ProjectResponse:
    project = _get_project_or_404(db, project_id)
    if not project.audio_analysis:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Audio analysis must be completed before generating a script.",
        )

    req = payload or GenerateScriptRequest()
    analysis = AudioAnalysis.model_validate(project.audio_analysis)
    character = CharacterBible.model_validate(project.character_bible)
    provider = get_llm_provider(req.provider)

    reference_images: list[tuple[bytes, str]] = []
    if character.use_reference_images and project.reference_image_keys:
        with tempfile.TemporaryDirectory(prefix="beatcut_refs_") as tmp_dir:
            for idx, key in enumerate(project.reference_image_keys[:5]):
                if not storage.object_exists(key):
                    continue
                ext = Path(key).suffix.lower() or ".jpg"
                local_img = Path(tmp_dir) / f"ref_{idx}{ext}"
                storage.download_file(key, local_img)
                mime, _ = mimetypes.guess_type(local_img.name)
                reference_images.append((local_img.read_bytes(), mime or "image/jpeg"))

    script_out = generate_script(
        analysis=analysis,
        music_style=project.music_style,
        character_bible=character,
        provider=provider,
        aspect_ratio=cast(AspectRatio, project.aspect_ratio),
        project_id=project.id,
        reference_images=reference_images or None,
    )

    # Replace existing scenes cleanly.
    for existing in list(project.scenes):
        db.delete(existing)
    db.flush()

    for scene in script_out.scenes:
        db.add(
            SceneModel(
                id=scene.id,
                project_id=project.id,
                index=scene.index,
                start_sec=scene.start_sec,
                end_sec=scene.end_sec,
                target_duration_sec=scene.target_duration_sec,
                lyrics_segment=scene.lyrics_segment,
                scene_description=scene.scene_description,
                video_prompt=scene.video_prompt,
                lip_sync_enabled=scene.lip_sync_enabled,
                speed_mode=scene.speed_mode,
                transition_in=scene.transition_in,
                status="empty",
            )
        )

    project.status = "script_ready"
    db.commit()
    db.expire_all()
    project = _get_project_or_404(db, project_id)
    return _serialize_project(project, storage)


@router.patch("/scenes/{scene_id}", response_model=SceneResponse)
def update_scene(
    scene_id: str,
    payload: UpdateSceneRequest,
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> SceneResponse:
    scene = _get_scene_or_404(db, scene_id)
    if payload.lip_sync_enabled is not None:
        scene.lip_sync_enabled = payload.lip_sync_enabled
        if scene.lip_sync_enabled and scene.speed_mode == "speed_ramp":
            scene.speed_mode = "auto_fit"
    if payload.speed_mode is not None:
        if scene.lip_sync_enabled and payload.speed_mode == "speed_ramp":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="speed_ramp is not allowed when lip_sync_enabled is true.",
            )
        scene.speed_mode = payload.speed_mode
    if payload.video_prompt is not None:
        scene.video_prompt = payload.video_prompt
    if payload.scene_description is not None:
        scene.scene_description = payload.scene_description
    if payload.transition_in is not None:
        scene.transition_in = payload.transition_in

    db.commit()
    db.refresh(scene)
    return _serialize_scene(scene, storage)


@router.post("/scenes/{scene_id}/regenerate-prompt", response_model=SceneResponse)
def regenerate_scene_prompt_endpoint(
    scene_id: str,
    payload: RegeneratePromptRequest | None = None,
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> SceneResponse:
    scene_row = _get_scene_or_404(db, scene_id)
    project = _get_project_or_404(db, scene_row.project_id)
    req = payload or RegeneratePromptRequest()

    target_lipsync = (
        req.lip_sync_enabled if req.lip_sync_enabled is not None else scene_row.lip_sync_enabled
    )
    character = CharacterBible.model_validate(project.character_bible)
    provider = get_llm_provider(req.provider)

    scene_schema = Scene(
        id=scene_row.id,
        project_id=scene_row.project_id,
        index=scene_row.index,
        start_sec=scene_row.start_sec,
        end_sec=scene_row.end_sec,
        target_duration_sec=scene_row.target_duration_sec,
        lyrics_segment=scene_row.lyrics_segment,
        scene_description=scene_row.scene_description,
        video_prompt=scene_row.video_prompt,
        lip_sync_enabled=scene_row.lip_sync_enabled,
        speed_mode=cast(SpeedMode, scene_row.speed_mode),
        transition_in=cast(TransitionType, scene_row.transition_in),
    )

    updated = regenerate_single_scene_prompt(
        scene=scene_schema,
        lip_sync_enabled=target_lipsync,
        character_bible=character,
        provider=provider,
        music_style=project.music_style,
    )

    scene_row.lip_sync_enabled = updated.lip_sync_enabled
    scene_row.scene_description = updated.scene_description
    scene_row.video_prompt = updated.video_prompt
    scene_row.speed_mode = updated.speed_mode
    db.commit()
    db.refresh(scene_row)
    return _serialize_scene(scene_row, storage)


@router.post("/scenes/{scene_id}/clip-upload-url", response_model=UploadUrlResponse)
def get_clip_upload_url(
    scene_id: str,
    payload: UploadUrlRequest | None = None,
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> UploadUrlResponse:
    scene = _get_scene_or_404(db, scene_id)
    req = payload or UploadUrlRequest(filename=f"scene_{scene.index}.mp4", content_type="video/mp4")
    ext = Path(req.filename).suffix.lower() or ".mp4"
    object_key = f"projects/{scene.project_id}/clips/scene_{scene.index:03d}{ext}"

    storage.ensure_bucket()
    upload_url = storage.create_presigned_upload_url(
        key=object_key,
        content_type=req.content_type,
        expires_in=3600,
    )
    scene.raw_clip_key = object_key
    db.commit()

    return UploadUrlResponse(upload_url=upload_url, object_key=object_key, expires_in=3600)


@router.post("/scenes/{scene_id}/confirm-upload", response_model=ConfirmUploadResponse)
def confirm_clip_upload(
    scene_id: str,
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> ConfirmUploadResponse:
    scene = _get_scene_or_404(db, scene_id)
    if not scene.raw_clip_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No clip upload URL has been requested for this scene.",
        )

    try:
        meta = storage.head_object(scene.raw_clip_key)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Uploaded clip was not found in storage.",
        ) from exc

    with tempfile.TemporaryDirectory(prefix="beatcut_probe_") as tmp_dir:
        ext = Path(scene.raw_clip_key).suffix or ".mp4"
        local_clip = Path(tmp_dir) / f"clip{ext}"
        storage.download_file(scene.raw_clip_key, local_clip)
        probe = probe_video(local_clip)

    scene.raw_clip_etag = str(meta["etag"])
    scene.raw_clip_duration_sec = probe.duration_sec
    scene.status = "uploaded"
    db.commit()
    db.refresh(scene)

    return ConfirmUploadResponse(scene=_serialize_scene(scene, storage), probe=probe)


@router.get("/projects/{project_id}/render-estimate", response_model=RenderEstimate)
def get_render_estimate(
    project_id: str,
    lipsync_provider: Literal["mock", "musetalk", "latentsync"] | None = None,
    db: Session = Depends(get_db),
    storage: StorageService = Depends(get_storage),
) -> RenderEstimate:
    project = _get_project_or_404(db, project_id)
    selected_provider = (lipsync_provider or get_settings().lipsync_provider).strip().lower()

    enabled = 0
    cached = 0
    for scene in project.scenes:
        if not scene.lip_sync_enabled:
            continue
        enabled += 1
        if scene.raw_clip_etag:
            cache_hash = compute_lipsync_cache_hash(
                scene.raw_clip_etag,
                scene.start_sec,
                scene.end_sec,
                selected_provider,
            )
            if storage.object_exists(f"lipsync_cache/{cache_hash}.mp4"):
                cached += 1

    to_process = enabled - cached
    secs_per_scene = 2 if selected_provider == "mock" else 18
    return RenderEstimate(
        total_scenes=len(project.scenes),
        lipsync_enabled_scenes=enabled,
        lipsync_cached_scenes=cached,
        lipsync_to_process=to_process,
        provider_name=selected_provider,
        estimated_cost_usd=0.0,
        estimated_seconds=to_process * secs_per_scene + max(5, len(project.scenes) * 2),
    )


@router.post(
    "/projects/{project_id}/render",
    response_model=JobCreatedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_render(
    project_id: str,
    payload: RenderRequest | None = None,
    db: Session = Depends(get_db),
) -> JobCreatedResponse:
    project = _get_project_or_404(db, project_id)
    if not project.scenes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Generate script scenes before rendering.",
        )
    missing = [s.index for s in project.scenes if not s.raw_clip_key]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Upload clips for all scenes before rendering. Missing indices: {missing}",
        )

    req = payload or RenderRequest()
    job = JobModel(
        project_id=project.id,
        job_type="render",
        status="queued",
        progress=0,
        current_step="Queued for rendering",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    render_project_task.delay(job.id, project.id, req.lipsync_provider)
    db.refresh(job)
    return JobCreatedResponse(job_id=job.id, status=job.status)


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job_status(job_id: str, db: Session = Depends(get_db)) -> JobResponse:
    job = db.get(JobModel, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return JobResponse(
        id=job.id,
        project_id=job.project_id,
        job_type=job.job_type,
        status=job.status,
        progress=job.progress,
        current_step=job.current_step,
        error=job.error,
        result=job.result,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )
