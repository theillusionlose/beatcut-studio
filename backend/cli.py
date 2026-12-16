"""BeatCut Studio local CLI for testing pipeline stages 1-4."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.models.schemas import AudioAnalysis, CharacterBible, ScriptOutput
from app.services.audio_analyzer import analyze_audio
from app.services.lipsync_service import (
    get_lipsync_provider,
    render_with_conditional_lipsync,
)
from app.services.script_generator import (
    MockLLMProvider,
    generate_script,
    get_llm_provider,
)
from app.services.video_assembler import assemble_from_script, probe_video


def _cmd_analyze(args: argparse.Namespace) -> int:
    audio_path = Path(args.audio_path)
    if not audio_path.is_file():
        print(f"Error: audio file not found: {audio_path}", file=sys.stderr)
        return 1

    lyrics_raw = ""
    if args.lyrics:
        lyrics_path = Path(args.lyrics)
        if not lyrics_path.is_file():
            print(f"Error: lyrics file not found: {lyrics_path}", file=sys.stderr)
            return 1
        lyrics_raw = lyrics_path.read_text(encoding="utf-8")

    try:
        analysis = analyze_audio(
            audio_path=audio_path,
            lyrics_raw=lyrics_raw,
            target_clip_duration=args.target_duration,
            skip_demucs=args.skip_demucs,
            vocals_output_dir=args.vocals_dir,
            use_whisperx=not args.no_whisperx,
        )
    except RuntimeError as exc:
        if not args.skip_demucs and "Demucs is not installed" in str(exc):
            print(
                f"Warning: {exc} Continuing without vocal separation.",
                file=sys.stderr,
            )
            analysis = analyze_audio(
                audio_path=audio_path,
                lyrics_raw=lyrics_raw,
                target_clip_duration=args.target_duration,
                skip_demucs=True,
                vocals_output_dir=args.vocals_dir,
                use_whisperx=not args.no_whisperx,
            )
        else:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        analysis.model_dump_json(indent=2),
        encoding="utf-8",
    )

    print(
        f"Saved analysis to {out_path} "
        f"(duration={analysis.duration_sec}s, bpm={analysis.bpm}, "
        f"beats={len(analysis.beat_timestamps)}, "
        f"downbeats={len(analysis.downbeat_timestamps)}, "
        f"scenes={len(analysis.scene_windows)})"
    )
    return 0


def _cmd_script(args: argparse.Namespace) -> int:
    analysis_path = Path(args.analysis_path)
    if not analysis_path.is_file():
        print(f"Error: analysis file not found: {analysis_path}", file=sys.stderr)
        return 1

    analysis = AudioAnalysis.model_validate_json(analysis_path.read_text(encoding="utf-8"))

    has_mask = bool(args.mask)
    character_bible = CharacterBible(
        description=args.character,
        has_mask=has_mask,
        mask_description=args.mask if has_mask else None,
        visual_style=args.visual_style,
    )

    try:
        provider = get_llm_provider(args.provider)
    except ValueError as exc:
        if args.provider is None and "GEMINI_API_KEY" in str(exc):
            print(
                f"Warning: {exc} Falling back to MockLLMProvider.",
                file=sys.stderr,
            )
            provider = MockLLMProvider()
        else:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    script = generate_script(
        analysis=analysis,
        music_style=args.style,
        character_bible=character_bible,
        provider=provider,
        aspect_ratio=args.aspect_ratio,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(script.model_dump_json(indent=2), encoding="utf-8")

    lipsync_count = sum(1 for s in script.scenes if s.lip_sync_enabled)
    print(
        f"Saved script to {out_path} "
        f"(scenes={len(script.scenes)}, lip_sync_enabled={lipsync_count}, "
        f"has_mask={character_bible.has_mask})"
    )
    return 0


def _cmd_assemble(args: argparse.Namespace) -> int:
    script_path = Path(args.script_path)
    if not script_path.is_file():
        print(f"Error: script file not found: {script_path}", file=sys.stderr)
        return 1

    script = ScriptOutput.model_validate_json(script_path.read_text(encoding="utf-8"))
    has_lipsync_scenes = any(s.lip_sync_enabled for s in script.scenes)

    if has_lipsync_scenes or args.lipsync_provider is not None:
        provider = get_lipsync_provider(args.lipsync_provider)
        result = render_with_conditional_lipsync(
            scenes=script.scenes,
            clips_dir=args.clips,
            original_audio_path=args.audio,
            vocals_path=args.vocals,
            beat_timestamps=script.beat_timestamps,
            aspect_ratio=args.aspect_ratio or script.aspect_ratio,
            output_path=args.out,
            provider=provider,
            cache_dir=args.lipsync_cache_dir,
            fps=args.fps,
        )
        out_path = Path(result.output_path)
        info = probe_video(out_path)
        print(
            f"Saved final video to {out_path} "
            f"(duration={info.duration_sec}s, resolution={info.width}x{info.height}, "
            f"fps={info.fps}, has_audio={info.has_audio}, "
            f"lipsync_calls={result.lipsync_calls_made}, "
            f"cache_hits={result.lipsync_cache_hits}, skipped={result.lipsync_skipped})"
        )
        return 0

    out_path = assemble_from_script(
        scenes=script.scenes,
        clips_dir=args.clips,
        original_audio_path=args.audio,
        beat_timestamps=script.beat_timestamps,
        aspect_ratio=args.aspect_ratio or script.aspect_ratio,
        output_path=args.out,
        fps=args.fps,
    )
    info = probe_video(out_path)
    print(
        f"Saved final video to {out_path} "
        f"(duration={info.duration_sec}s, resolution={info.width}x{info.height}, "
        f"fps={info.fps}, has_audio={info.has_audio})"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="BeatCut Studio CLI for local audio analysis, scripting, and video assembly.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze_parser = subparsers.add_parser(
        "analyze",
        help="Analyze an audio track (BPM, beats, downbeats, energy peaks, lyrics, scene windows).",
    )
    analyze_parser.add_argument("audio_path", help="Path to input audio file (MP3, WAV, M4A).")
    analyze_parser.add_argument(
        "--lyrics",
        default=None,
        help="Optional path to a UTF-8 text file containing song lyrics.",
    )
    analyze_parser.add_argument(
        "--out",
        default="analysis.json",
        help="Output JSON file path (default: analysis.json).",
    )
    analyze_parser.add_argument(
        "--target-duration",
        type=float,
        default=8.0,
        help="Target scene window duration in seconds (default: 8.0).",
    )
    analyze_parser.add_argument(
        "--skip-demucs",
        action="store_true",
        help="Skip Demucs vocal separation for faster local testing.",
    )
    analyze_parser.add_argument(
        "--vocals-dir",
        default=None,
        help="Directory where Demucs vocal stems are saved.",
    )
    analyze_parser.add_argument(
        "--no-whisperx",
        action="store_true",
        help="Disable WhisperX and use proportional lyric alignment directly.",
    )
    analyze_parser.set_defaults(func=_cmd_analyze)

    script_parser = subparsers.add_parser(
        "script",
        help="Generate ~8s beat-aligned storyboard scenes and video prompts from analysis.json.",
    )
    script_parser.add_argument("analysis_path", help="Path to Stage 1 analysis.json file.")
    script_parser.add_argument(
        "--style",
        required=True,
        help='Music style / mood (e.g. "Dark Synthwave").',
    )
    script_parser.add_argument(
        "--mask",
        default=None,
        help='Optional mask description (enables has_mask=true, e.g. "chrome cyberpunk mask").',
    )
    script_parser.add_argument(
        "--character",
        default="enigmatic artist in dark tailored streetwear",
        help="Character appearance description for CharacterBible.",
    )
    script_parser.add_argument(
        "--visual-style",
        default="anamorphic 35mm night cinematography, neon reflections",
        help="Visual cinematography style for CharacterBible.",
    )
    script_parser.add_argument(
        "--aspect-ratio",
        choices=["16:9", "9:16"],
        default="16:9",
        help="Target aspect ratio (default: 16:9).",
    )
    script_parser.add_argument(
        "--provider",
        choices=["gemini", "mock"],
        default=None,
        help="LLM provider override (default: configured LLM_PROVIDER).",
    )
    script_parser.add_argument(
        "--out",
        default="script.json",
        help="Output JSON file path (default: script.json).",
    )
    script_parser.set_defaults(func=_cmd_script)

    assemble_parser = subparsers.add_parser(
        "assemble",
        help="Prepare beat-fitted scene clips and assemble the final music video MP4 with master audio.",
    )
    assemble_parser.add_argument("script_path", help="Path to Stage 2 script.json file.")
    assemble_parser.add_argument(
        "--clips",
        required=True,
        help="Directory containing input video clips (one per scene).",
    )
    assemble_parser.add_argument(
        "--audio",
        required=True,
        help="Path to the original master audio track (MP3, WAV, M4A).",
    )
    assemble_parser.add_argument(
        "--out",
        default="final.mp4",
        help="Output MP4 file path (default: final.mp4).",
    )
    assemble_parser.add_argument(
        "--aspect-ratio",
        choices=["16:9", "9:16"],
        default=None,
        help="Override target aspect ratio (default: uses script.json aspect_ratio).",
    )
    assemble_parser.add_argument(
        "--fps",
        type=int,
        default=30,
        help="Target output FPS (default: 30).",
    )
    assemble_parser.add_argument(
        "--vocals",
        default=None,
        help="Optional path to separated vocals.wav for lip_sync_enabled scenes.",
    )
    assemble_parser.add_argument(
        "--lipsync-provider",
        choices=["mock", "musetalk", "latentsync"],
        default=None,
        help="Lip-sync provider override (default: configured LIPSYNC_PROVIDER).",
    )
    assemble_parser.add_argument(
        "--lipsync-cache-dir",
        default=None,
        help="Directory for caching lip-synced scene clips by SHA-256 hash.",
    )
    assemble_parser.set_defaults(func=_cmd_assemble)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
