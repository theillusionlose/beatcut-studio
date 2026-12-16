"""Stage 2 unit and CLI tests for AI script generation & masked/unmasked prompts."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.models.schemas import (
    AlignedLyricLine,
    AudioAnalysis,
    CharacterBible,
    Scene,
    SceneWindow,
    ScriptOutput,
)
from app.services.script_generator import (
    GeminiProvider,
    GeneratedSceneDraft,
    GeneratedScriptDraft,
    MockLLMProvider,
    RegeneratedPromptDraft,
    generate_script,
    regenerate_single_scene_prompt,
)

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _sample_analysis() -> AudioAnalysis:
    return AudioAnalysis(
        duration_sec=24.0,
        bpm=120.0,
        beat_timestamps=[round(i * 0.5, 3) for i in range(48)],
        downbeat_timestamps=[round(i * 2.0, 3) for i in range(12)],
        energy_peaks=[16.5],
        aligned_lyrics=[
            AlignedLyricLine(text="Neon streets under midnight rain", start_sec=0.0, end_sec=8.0),
            AlignedLyricLine(text="Shadows moving through the chrome light", start_sec=8.0, end_sec=16.0),
            AlignedLyricLine(text="Feel the pulse drop on the floor", start_sec=16.0, end_sec=24.0),
        ],
        vocals_path=None,
        scene_windows=[
            SceneWindow(
                index=0,
                start_sec=0.0,
                end_sec=8.0,
                target_duration_sec=8.0,
                lyrics_segment="Neon streets under midnight rain",
            ),
            SceneWindow(
                index=1,
                start_sec=8.0,
                end_sec=16.0,
                target_duration_sec=8.0,
                lyrics_segment="Shadows moving through the chrome light",
            ),
            SceneWindow(
                index=2,
                start_sec=16.0,
                end_sec=24.0,
                target_duration_sec=8.0,
                lyrics_segment="Feel the pulse drop on the floor",
            ),
        ],
    )


def test_generate_script_masked_character_prompts():
    analysis = _sample_analysis()
    character = CharacterBible(
        description="tall cyber-noir vocalist in a matte black trench coat",
        has_mask=True,
        mask_description="chrome cyberpunk mask",
        visual_style="anamorphic 35mm night cinematography",
    )

    script = generate_script(
        analysis=analysis,
        music_style="Dark Synthwave",
        character_bible=character,
        provider=MockLLMProvider(),
        aspect_ratio="16:9",
    )

    assert len(script.scenes) == 3
    for idx, scene in enumerate(script.scenes):
        validated = Scene.model_validate(scene.model_dump())
        assert validated.index == idx
        assert validated.lip_sync_enabled is False

        prompt_lower = validated.video_prompt.lower()
        # Must preserve character & mask consistency + masked performance choreography
        assert "chrome cyberpunk mask" in prompt_lower
        assert "head and shoulders" in prompt_lower
        assert "hand gestures" in prompt_lower
        assert "no mouth visible" in prompt_lower
        # Must NOT request unobstructed face or lip-sync framing
        assert "unobstructed well-lit face" not in prompt_lower
        assert "lip-sync" not in prompt_lower

    # Energy peak at 16.5s falls in scene 2 -> speed_ramp + flash transition
    assert script.scenes[2].speed_mode == "speed_ramp"
    assert script.scenes[2].transition_in == "flash"


def test_generate_script_unmasked_character_enables_lipsync_and_safe_speed_mode():
    analysis = _sample_analysis()
    character = CharacterBible(
        description="expressive indie singer in a leather jacket",
        has_mask=False,
        visual_style="warm 35mm film grain, moody tungsten lighting",
    )

    script = generate_script(
        analysis=analysis,
        music_style="Cinematic Rock",
        character_bible=character,
        provider=MockLLMProvider(),
    )

    lipsync_scenes = [s for s in script.scenes if s.lip_sync_enabled]
    assert len(lipsync_scenes) >= 1

    for scene in lipsync_scenes:
        prompt_lower = scene.video_prompt.lower()
        assert "medium close-up" in prompt_lower
        assert "steady" in prompt_lower
        # Golden rule: lip-sync scenes must never use speed_ramp
        assert scene.speed_mode != "speed_ramp"


def test_regenerate_single_scene_prompt_toggles_lipsync():
    analysis = _sample_analysis()
    masked_char = CharacterBible(
        description="synthwave vocalist in dark armor",
        has_mask=True,
        mask_description="reflective obsidian visor mask",
        visual_style="neon rain anamorphic 35mm",
    )
    script = generate_script(
        analysis=analysis,
        music_style="Dark Synthwave",
        character_bible=masked_char,
        provider=MockLLMProvider(),
    )

    # Scene 2 starts as lip_sync_enabled=False, speed_mode="speed_ramp"
    scene = script.scenes[2]
    assert scene.lip_sync_enabled is False
    assert scene.speed_mode == "speed_ramp"

    # Toggle ON -> steady close-up prompt and speed_mode downgraded to auto_fit
    unmasked_char = masked_char.model_copy(update={"has_mask": False, "mask_description": None})
    toggled_on = regenerate_single_scene_prompt(
        scene=scene,
        lip_sync_enabled=True,
        character_bible=unmasked_char,
        provider=MockLLMProvider(),
        music_style="Dark Synthwave",
    )
    assert toggled_on.lip_sync_enabled is True
    assert toggled_on.speed_mode == "auto_fit"
    assert "medium close-up" in toggled_on.video_prompt.lower()

    # Toggle back OFF for masked character -> masked performance choreography restored
    toggled_off = regenerate_single_scene_prompt(
        scene=toggled_on,
        lip_sync_enabled=False,
        character_bible=masked_char,
        provider=MockLLMProvider(),
        music_style="Dark Synthwave",
    )
    assert toggled_off.lip_sync_enabled is False
    assert "reflective obsidian visor mask" in toggled_off.video_prompt.lower()
    assert "no mouth visible" in toggled_off.video_prompt.lower()


def test_gemini_provider_rejects_missing_api_key():
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiProvider(api_key="")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiProvider(api_key="your-gemini-api-key-here")


def test_gemini_provider_structured_output_with_mocked_sdk():
    analysis = _sample_analysis()
    character = CharacterBible(
        description="masked producer",
        has_mask=True,
        mask_description="chrome cyberpunk mask",
        visual_style="neon noir",
    )

    fake_script_draft = GeneratedScriptDraft(
        scenes=[
            GeneratedSceneDraft(
                index=i,
                scene_description=f"Masked shot {i}",
                video_prompt=(
                    "Masked vocalist moving head and shoulders to the rhythm, "
                    "expressive hand gestures, chrome cyberpunk mask, no mouth visible."
                ),
                lip_sync_enabled=False,
                speed_mode="auto_fit",
                transition_in="cut",
            )
            for i in range(3)
        ]
    )
    fake_regen = RegeneratedPromptDraft(
        scene_description="Updated vocal close-up",
        video_prompt="Front medium close-up, clear lighting, steady camera.",
    )

    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        SimpleNamespace(text=fake_script_draft.model_dump_json()),
        SimpleNamespace(text=fake_regen.model_dump_json()),
    ]

    provider = GeminiProvider(api_key="test-fake-key", model="gemini-2.5-flash")
    with patch.object(provider, "_get_client", return_value=mock_client):
        script = generate_script(
            analysis=analysis,
            music_style="Dark Synthwave",
            character_bible=character,
            provider=provider,
        )
        updated = regenerate_single_scene_prompt(
            scene=script.scenes[0],
            lip_sync_enabled=True,
            character_bible=character.model_copy(update={"has_mask": False}),
            provider=provider,
        )

    assert len(script.scenes) == 3
    assert updated.lip_sync_enabled is True
    assert "medium close-up" in updated.video_prompt.lower()

    first_call = mock_client.models.generate_content.call_args_list[0]
    assert first_call.kwargs["model"] == "gemini-2.5-flash"
    assert first_call.kwargs["config"].response_mime_type == "application/json"
    assert first_call.kwargs["config"].response_schema is GeneratedScriptDraft


def test_cli_script_generates_valid_script_json(tmp_path: Path):
    analysis_path = tmp_path / "analysis.json"
    analysis_path.write_text(_sample_analysis().model_dump_json(indent=2), encoding="utf-8")
    out_path = tmp_path / "script.json"

    proc = subprocess.run(
        [
            sys.executable,
            str(BACKEND_DIR / "cli.py"),
            "script",
            str(analysis_path),
            "--style",
            "Dark Synthwave",
            "--mask",
            "chrome cyberpunk mask",
            "--provider",
            "mock",
            "--out",
            str(out_path),
        ],
        cwd=str(BACKEND_DIR),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, f"CLI script failed: {proc.stderr}"
    assert out_path.is_file()

    parsed = ScriptOutput.model_validate_json(out_path.read_text(encoding="utf-8"))
    assert parsed.music_style == "Dark Synthwave"
    assert parsed.character_bible.has_mask is True
    assert parsed.character_bible.mask_description == "chrome cyberpunk mask"
    assert len(parsed.scenes) == 3
    for scene in parsed.scenes:
        assert scene.lip_sync_enabled is False
        assert "chrome cyberpunk mask" in scene.video_prompt.lower()
        assert "no mouth visible" in scene.video_prompt.lower()


def test_generate_script_with_reference_images_mode():
    analysis = _sample_analysis()
    character = CharacterBible(
        description="cyber vocalist in matte coat",
        has_mask=True,
        mask_description="chrome cyberpunk mask",
        visual_style="anamorphic 35mm neon",
        use_reference_images=True,
        reference_image_count=2,
    )

    script = generate_script(
        analysis=analysis,
        music_style="Dark Synthwave",
        character_bible=character,
        provider=MockLLMProvider(),
    )

    assert len(script.scenes) == 3
    for scene in script.scenes:
        prompt_lower = scene.video_prompt.lower()
        assert "attached character reference images" in prompt_lower
        assert "reference-to-video" in prompt_lower
        assert "no mouth visible" in prompt_lower

