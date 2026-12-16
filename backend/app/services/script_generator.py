"""Stage 2 AI Script Generator & Masked/Unmasked Video Prompt Engine.

Provides an abstract LLMProvider interface with:
- GeminiProvider (default: google-genai SDK with gemini-2.5-flash Structured Output)
- MockLLMProvider (deterministic, zero-cost provider for automated tests & offline runs)
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from uuid import uuid4

from pydantic import BaseModel, Field

from app.config import get_settings
from app.models.schemas import (
    AspectRatio,
    AudioAnalysis,
    CharacterBible,
    Scene,
    SceneWindow,
    ScriptOutput,
    SpeedMode,
    TransitionType,
)
from app.services.audio_analyzer import build_scene_windows

SCRIPT_SYSTEM_PROMPT = """\
You are an elite AI music video director and cinematographer creating ~8-second beat-locked \
scene prompts for AI video generators (Veo, Kling, Runway, Sora, Seedance).

STRICT RULES (NEVER VIOLATE):
1. Return ONLY valid JSON matching the requested Pydantic schema.
2. Preserve 100% visual consistency with `character_bible` (character appearance, wardrobe, \
mask details, and visual style) across EVERY scene.
3. Produce EXACTLY one scene per input `scene_window`, preserving its exact `index`.
4. Lip-Sync & Mask Rules:
   - If `character_bible.has_mask` is true:
     * Set `lip_sync_enabled` to false.
     * NEVER request visible lips, mouth movement, or lip-sync framing.
     * For vocal/performance shots, explicitly include natural masked singing choreography: \
rhythmic head and shoulder motion, expressive hand gestures, singing posture beneath the mask, \
microphone/stage presence, and cinematic lighting.
   - If `character_bible.has_mask` is false and the scene is a vocal performance shot:
     * Set `lip_sync_enabled` to true.
     * In `video_prompt`, specify front or three-quarter medium close-up framing, clear and even \
facial lighting, steady camera movement, and an unobstructed face ready for Lip-Sync AI.
     * Set `speed_mode` to "auto_fit" (never "speed_ramp" when `lip_sync_enabled` is true).
   - If `lip_sync_enabled` is false for an unmasked B-roll or wide atmospheric shot:
     * Focus on environment, silhouette, back/wide angles, or cinematic motion without close-up \
lip movement.
5. Beat & Energy Rules:
   - For non-lip-sync scenes containing an energy peak (drop/climax), prefer \
`speed_mode: "speed_ramp"` and `transition_in: "flash"`.
   - Otherwise prefer `speed_mode: "auto_fit"` and `transition_in: "cut"`.
6. Reference Image Rules (Reference-to-Video / Image-to-Video):
   - If `character_bible.use_reference_images` is true:
     * The user WILL upload the attached character reference image(s) directly into the AI video \
generator (Veo, Kling, Runway, Seedance) alongside each prompt.
     * Explicitly reference the uploaded character image(s) in every character shot (e.g., \
"the exact character from the attached reference image(s), maintaining identical face, wardrobe, \
and mask details from the reference").
     * Do NOT invent conflicting facial features or clothing changes; focus the prompt primarily \
on camera movement, environment, lighting, beat-synced choreography, and mood.
7. Write `video_prompt` in rich, concrete English ready to paste into a video generator. \
Write `scene_description` concisely summarizing the action and mood.
"""

REGENERATE_SYSTEM_PROMPT = """\
You are an AI music video director updating a SINGLE scene's video prompt after the user \
toggled `lip_sync_enabled`.

STRICT RULES:
1. Return ONLY valid JSON matching the requested schema (`scene_description`, `video_prompt`).
2. Keep visual consistency with `character_bible` and the scene's lyric/mood context.
3. If `character_bible.use_reference_images` is true, explicitly refer to the character from \
the attached reference image(s) so the prompt works seamlessly in Reference-to-Video mode without \
contradicting the reference photo.
4. If `lip_sync_enabled` is true:
   - Compose a steady front or three-quarter medium close-up with clear facial lighting and an \
unobstructed face suitable for Lip-Sync AI.
5. If `lip_sync_enabled` is false:
   - NEVER request visible lips, mouth movement, or lip-syncing.
   - If `character_bible.has_mask` is true, describe expressive masked performance body language \
(rhythmic head and shoulder movement, hand gestures, singing posture beneath the mask, cinematic \
lighting, no mouth visible).
   - If unmasked, use wide/atmospheric/silhouette or expressive non-mouth-focused framing.
"""


class GeneratedSceneDraft(BaseModel):
    """Structured LLM output for a single scene."""

    index: int = Field(ge=0)
    scene_description: str
    video_prompt: str
    lip_sync_enabled: bool
    speed_mode: SpeedMode = "auto_fit"
    transition_in: TransitionType = "cut"


class GeneratedScriptDraft(BaseModel):
    """Structured LLM output for the full storyboard."""

    scenes: list[GeneratedSceneDraft]


class RegeneratedPromptDraft(BaseModel):
    """Structured LLM output when regenerating a single scene prompt."""

    scene_description: str
    video_prompt: str


class LLMProvider(ABC):
    """Abstract interface for script & prompt generation providers."""

    @abstractmethod
    def generate_script(
        self,
        analysis: AudioAnalysis,
        music_style: str,
        character_bible: CharacterBible,
        aspect_ratio: AspectRatio = "16:9",
        reference_images: list[tuple[bytes, str]] | None = None,
    ) -> GeneratedScriptDraft:
        """Generate structured scene drafts for all scene windows in ``analysis``."""

    @abstractmethod
    def regenerate_scene_prompt(
        self,
        scene: Scene,
        lip_sync_enabled: bool,
        character_bible: CharacterBible,
        music_style: str = "",
        reference_images: list[tuple[bytes, str]] | None = None,
    ) -> RegeneratedPromptDraft:
        """Regenerate a single scene's description and video prompt for the new lip-sync state."""


def _window_has_energy_peak(window: SceneWindow, energy_peaks: list[float]) -> bool:
    return any(window.start_sec <= peak <= window.end_sec for peak in energy_peaks)


class GeminiProvider(LLMProvider):
    """Default LLM provider powered by the official google-genai SDK (gemini-2.5-flash)."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else settings.gemini_api_key).strip()
        self.model = model or settings.gemini_model

        if not self.api_key or self.api_key == "your-gemini-api-key-here":
            raise ValueError(
                "GEMINI_API_KEY is missing or still set to placeholder. "
                "Set GEMINI_API_KEY in backend/.env or use MockLLMProvider (--provider mock)."
            )

    def _get_client(self):
        from google import genai

        return genai.Client(api_key=self.api_key)

    def generate_script(
        self,
        analysis: AudioAnalysis,
        music_style: str,
        character_bible: CharacterBible,
        aspect_ratio: AspectRatio = "16:9",
        reference_images: list[tuple[bytes, str]] | None = None,
    ) -> GeneratedScriptDraft:
        from google.genai import types

        windows = analysis.scene_windows or build_scene_windows(
            downbeats=analysis.downbeat_timestamps,
            duration=analysis.duration_sec,
            aligned_lyrics=analysis.aligned_lyrics,
        )

        payload = {
            "music_style": music_style,
            "aspect_ratio": aspect_ratio,
            "bpm": analysis.bpm,
            "duration_sec": analysis.duration_sec,
            "energy_peaks": analysis.energy_peaks,
            "character_bible": character_bible.model_dump(),
            "scene_windows": [
                {
                    **w.model_dump(),
                    "has_energy_peak": _window_has_energy_peak(w, analysis.energy_peaks),
                }
                for w in windows
            ],
        }

        text_prompt = (
            "Generate the complete music video scene storyboard JSON for this track:\n"
            + json.dumps(payload, ensure_ascii=False, indent=2)
        )
        contents: str | list[object] = text_prompt
        if reference_images:
            parts: list[object] = [
                types.Part.from_bytes(data=img_bytes, mime_type=mime)
                for img_bytes, mime in reference_images
            ]
            parts.append(text_prompt)
            contents = parts

        client = self._get_client()
        response = client.models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SCRIPT_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=GeneratedScriptDraft,
                temperature=0.7,
            ),
        )
        if not response.text:
            raise RuntimeError("GeminiProvider returned an empty response.")
        return GeneratedScriptDraft.model_validate_json(response.text)

    def regenerate_scene_prompt(
        self,
        scene: Scene,
        lip_sync_enabled: bool,
        character_bible: CharacterBible,
        music_style: str = "",
        reference_images: list[tuple[bytes, str]] | None = None,
    ) -> RegeneratedPromptDraft:
        from google.genai import types

        payload = {
            "music_style": music_style,
            "target_lip_sync_enabled": lip_sync_enabled,
            "character_bible": character_bible.model_dump(),
            "scene": {
                "index": scene.index,
                "start_sec": scene.start_sec,
                "end_sec": scene.end_sec,
                "target_duration_sec": scene.target_duration_sec,
                "lyrics_segment": scene.lyrics_segment,
                "previous_scene_description": scene.scene_description,
                "previous_video_prompt": scene.video_prompt,
            },
        }

        text_prompt = (
            "Regenerate the scene description and video prompt for this updated toggle:\n"
            + json.dumps(payload, ensure_ascii=False, indent=2)
        )
        contents: str | list[object] = text_prompt
        if reference_images:
            parts: list[object] = [
                types.Part.from_bytes(data=img_bytes, mime_type=mime)
                for img_bytes, mime in reference_images
            ]
            parts.append(text_prompt)
            contents = parts

        client = self._get_client()
        response = client.models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=REGENERATE_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=RegeneratedPromptDraft,
                temperature=0.6,
            ),
        )
        if not response.text:
            raise RuntimeError("GeminiProvider returned an empty response.")
        return RegeneratedPromptDraft.model_validate_json(response.text)


class MockLLMProvider(LLMProvider):
    """Deterministic zero-cost LLM provider for unit tests and offline CLI workflows."""

    _CAMERA_MOVES = (
        "slow pushing dolly shot",
        "low-angle tracking shot",
        "orbiting handheld gimbal shot",
        "wide establishing crane sweep",
    )

    def _build_prompt(
        self,
        *,
        index: int,
        lyrics_segment: str,
        lip_sync_enabled: bool,
        character_bible: CharacterBible,
        music_style: str,
        aspect_ratio: str,
        has_peak: bool,
    ) -> tuple[str, str]:
        camera = self._CAMERA_MOVES[index % len(self._CAMERA_MOVES)]
        style_tag = f"{music_style} aesthetic, {character_bible.visual_style}, {aspect_ratio} framing"
        energy_note = "high-energy strobing rim lights and dynamic motion" if has_peak else "moody atmospheric haze"
        lyric_cue = lyrics_segment.splitlines()[0].strip() if lyrics_segment.strip() else "instrumental beat"

        if character_bible.use_reference_images:
            ref_count = character_bible.reference_image_count
            ref_label = (
                "the attached character reference images"
                if ref_count > 1
                else "the attached character reference image"
            )
            subject = (
                f"the exact character from {ref_label} "
                f"(preserving identical identity, outfit, and look from reference; {character_bible.description})"
            )
            ref_suffix = (
                " [Reference-to-Video: maintain exact character consistency with uploaded reference image(s)]"
            )
        else:
            subject = character_bible.description
            ref_suffix = ""

        if lip_sync_enabled:
            desc = f"Scene {index + 1}: Vocal performance close-up ({lyric_cue})"
            prompt = (
                f"Front three-quarter medium close-up of {subject}, "
                f"unobstructed well-lit face with clear key lighting and steady locked camera framing, "
                f"delivering an emotional vocal performance, {energy_note}, {style_tag}.{ref_suffix}"
            )
            return desc, prompt

        if character_bible.has_mask:
            mask_text = character_bible.mask_description or "signature performance mask"
            desc = f"Scene {index + 1}: Masked rhythmic performance ({lyric_cue})"
            prompt = (
                f"{camera.capitalize()} of {subject} wearing {mask_text}, "
                f"masked vocalist moving head and shoulders naturally to the rhythm, "
                f"expressive hand gestures and intense singing posture beneath the mask, "
                f"standing near a vintage microphone, {energy_note}, {style_tag}, no mouth visible.{ref_suffix}"
            )
            return desc, prompt

        desc = f"Scene {index + 1}: Atmospheric B-roll shot ({lyric_cue})"
        prompt = (
            f"{camera.capitalize()} featuring {subject} in dramatic silhouette "
            f"moving through the scene in rhythm with the beat, {energy_note}, {style_tag}.{ref_suffix}"
        )
        return desc, prompt

    def generate_script(
        self,
        analysis: AudioAnalysis,
        music_style: str,
        character_bible: CharacterBible,
        aspect_ratio: AspectRatio = "16:9",
        reference_images: list[tuple[bytes, str]] | None = None,
    ) -> GeneratedScriptDraft:
        windows = analysis.scene_windows or build_scene_windows(
            downbeats=analysis.downbeat_timestamps,
            duration=analysis.duration_sec,
            aligned_lyrics=analysis.aligned_lyrics,
        )

        drafts: list[GeneratedSceneDraft] = []
        for window in windows:
            has_peak = _window_has_energy_peak(window, analysis.energy_peaks)
            has_lyrics = bool(window.lyrics_segment.strip())

            # Auto recommendation: masked or instrumental B-roll -> False; unmasked vocal -> True
            if character_bible.has_mask:
                lip_sync = False
            else:
                lip_sync = has_lyrics and (window.index % 2 == 0)

            speed_mode: SpeedMode = "speed_ramp" if (has_peak and not lip_sync) else "auto_fit"
            transition_in: TransitionType = "flash" if (has_peak and window.index > 0) else "cut"

            desc, prompt = self._build_prompt(
                index=window.index,
                lyrics_segment=window.lyrics_segment,
                lip_sync_enabled=lip_sync,
                character_bible=character_bible,
                music_style=music_style,
                aspect_ratio=aspect_ratio,
                has_peak=has_peak,
            )
            drafts.append(
                GeneratedSceneDraft(
                    index=window.index,
                    scene_description=desc,
                    video_prompt=prompt,
                    lip_sync_enabled=lip_sync,
                    speed_mode=speed_mode,
                    transition_in=transition_in,
                )
            )

        return GeneratedScriptDraft(scenes=drafts)

    def regenerate_scene_prompt(
        self,
        scene: Scene,
        lip_sync_enabled: bool,
        character_bible: CharacterBible,
        music_style: str = "",
        reference_images: list[tuple[bytes, str]] | None = None,
    ) -> RegeneratedPromptDraft:
        desc, prompt = self._build_prompt(
            index=scene.index,
            lyrics_segment=scene.lyrics_segment,
            lip_sync_enabled=lip_sync_enabled,
            character_bible=character_bible,
            music_style=music_style or "Cinematic",
            aspect_ratio="16:9",
            has_peak=(scene.speed_mode == "speed_ramp"),
        )
        return RegeneratedPromptDraft(scene_description=desc, video_prompt=prompt)


def get_llm_provider(provider_name: str | None = None) -> LLMProvider:
    """Instantiate the configured LLMProvider ('gemini' or 'mock')."""
    selected = (provider_name or get_settings().llm_provider).strip().lower()
    if selected == "mock":
        return MockLLMProvider()
    if selected == "gemini":
        return GeminiProvider()
    raise ValueError(f"Unsupported LLM provider: '{selected}'. Expected 'gemini' or 'mock'.")


def generate_script(
    analysis: AudioAnalysis,
    music_style: str,
    character_bible: CharacterBible,
    provider: LLMProvider | None = None,
    aspect_ratio: AspectRatio = "16:9",
    project_id: str | None = None,
    reference_images: list[tuple[bytes, str]] | None = None,
) -> ScriptOutput:
    """Generate a full, Pydantic-validated storyboard from Stage 1 audio analysis."""
    llm = provider or get_llm_provider()
    proj_id = project_id or str(uuid4())

    windows = analysis.scene_windows or build_scene_windows(
        downbeats=analysis.downbeat_timestamps,
        duration=analysis.duration_sec,
        aligned_lyrics=analysis.aligned_lyrics,
    )

    draft = llm.generate_script(
        analysis=analysis,
        music_style=music_style,
        character_bible=character_bible,
        aspect_ratio=aspect_ratio,
        reference_images=reference_images,
    )
    draft_by_index = {item.index: item for item in draft.scenes}

    scenes: list[Scene] = []
    for window in windows:
        item = draft_by_index.get(window.index)
        if item is None:
            raise ValueError(
                f"LLM output missing scene draft for window index {window.index}."
            )

        # Enforce PRD invariants: masked characters default off; lip-sync scenes never speed_ramp.
        lip_sync = False if character_bible.has_mask else item.lip_sync_enabled
        speed_mode: SpeedMode = "auto_fit" if (lip_sync and item.speed_mode == "speed_ramp") else item.speed_mode

        scenes.append(
            Scene(
                project_id=proj_id,
                index=window.index,
                start_sec=window.start_sec,
                end_sec=window.end_sec,
                target_duration_sec=window.target_duration_sec,
                lyrics_segment=window.lyrics_segment,
                scene_description=item.scene_description,
                video_prompt=item.video_prompt,
                lip_sync_enabled=lip_sync,
                speed_mode=speed_mode,
                transition_in=item.transition_in,
            )
        )

    return ScriptOutput(
        project_id=proj_id,
        music_style=music_style,
        aspect_ratio=aspect_ratio,
        character_bible=character_bible,
        beat_timestamps=analysis.beat_timestamps,
        energy_peaks=analysis.energy_peaks,
        scenes=scenes,
    )


def regenerate_single_scene_prompt(
    scene: Scene,
    lip_sync_enabled: bool,
    character_bible: CharacterBible,
    provider: LLMProvider | None = None,
    music_style: str = "",
    reference_images: list[tuple[bytes, str]] | None = None,
) -> Scene:
    """Regenerate a single scene's prompt when the user toggles lip_sync_enabled."""
    llm = provider or get_llm_provider()
    regenerated = llm.regenerate_scene_prompt(
        scene=scene,
        lip_sync_enabled=lip_sync_enabled,
        character_bible=character_bible,
        music_style=music_style,
        reference_images=reference_images,
    )

    new_speed_mode: SpeedMode = (
        "auto_fit" if (lip_sync_enabled and scene.speed_mode == "speed_ramp") else scene.speed_mode
    )
    return scene.model_copy(
        update={
            "lip_sync_enabled": lip_sync_enabled,
            "scene_description": regenerated.scene_description,
            "video_prompt": regenerated.video_prompt,
            "speed_mode": new_speed_mode,
        }
    )
