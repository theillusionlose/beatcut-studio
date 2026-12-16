"""Pydantic data contracts matching PRD Section 4."""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

AspectRatio = Literal["16:9", "9:16"]
SpeedMode = Literal["auto_fit", "speed_ramp", "trim_only"]
TransitionType = Literal["cut", "flash", "crossfade"]
SceneStatus = Literal["empty", "uploaded", "lipsyncing", "ready", "error"]


class AlignedLyricLine(BaseModel):
    """A single sung lyric line with start and end timestamps in seconds."""

    text: str
    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(ge=0.0)


class SceneWindow(BaseModel):
    """A beat-aligned scene window spanning [start_sec, end_sec]."""

    index: int = Field(ge=0)
    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(ge=0.0)
    target_duration_sec: float = Field(gt=0.0)
    lyrics_segment: str = ""


class AudioAnalysis(BaseModel):
    """Complete audio analysis output produced by Stage 1 ('The Musician')."""

    duration_sec: float = Field(gt=0.0)
    bpm: float = Field(gt=0.0)
    beat_timestamps: list[float] = Field(default_factory=list)
    downbeat_timestamps: list[float] = Field(default_factory=list)
    energy_peaks: list[float] = Field(default_factory=list)
    aligned_lyrics: list[AlignedLyricLine] = Field(default_factory=list)
    vocals_path: str | None = None
    scene_windows: list[SceneWindow] = Field(default_factory=list)


class CharacterBible(BaseModel):
    """Consistent character and visual direction across all scenes."""

    description: str
    has_mask: bool = False
    mask_description: str | None = None
    visual_style: str
    use_reference_images: bool = False
    reference_image_count: int = Field(default=0, ge=0)


class Scene(BaseModel):
    """Single ~8-second beat-aligned scene matching PRD Section 4."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    project_id: str = Field(default_factory=lambda: str(uuid4()))
    index: int = Field(ge=0)
    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(ge=0.0)
    target_duration_sec: float = Field(gt=0.0)
    lyrics_segment: str = ""
    scene_description: str
    video_prompt: str
    lip_sync_enabled: bool
    speed_mode: SpeedMode = "auto_fit"
    transition_in: TransitionType = "cut"
    raw_clip_url: str | None = None
    raw_clip_duration_sec: float | None = None
    lipsynced_clip_url: str | None = None
    lipsync_cache_hash: str | None = None
    status: SceneStatus = "empty"


class ScriptOutput(BaseModel):
    """Complete Stage 2 script output saved to script.json and consumed by Stage 3."""

    project_id: str = Field(default_factory=lambda: str(uuid4()))
    music_style: str
    aspect_ratio: AspectRatio = "16:9"
    character_bible: CharacterBible
    beat_timestamps: list[float] = Field(default_factory=list)
    energy_peaks: list[float] = Field(default_factory=list)
    scenes: list[Scene] = Field(default_factory=list)
