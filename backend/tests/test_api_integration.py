"""Stage 5 End-to-End Integration Test against live PostgreSQL + MinIO.

Covers the complete PRD DoD lifecycle:
OpenAPI /docs -> Create Project -> Audio Upload to MinIO -> Analyze ->
Generate Script -> Toggle Lip-Sync & Regenerate Prompt -> Clip Uploads & ffprobe ->
Render Estimate -> Render (Conditional Lip-Sync + Beat-Sync) -> Download Final MP4.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import httpx
import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.services.video_assembler import probe_video
from app.workers.celery_app import celery_app


def _make_120bpm_mp3(tmp_path: Path, duration_sec: float = 16.0) -> Path:
    sr = 22050
    n = round(duration_sec * sr)
    y = np.zeros(n, dtype=np.float32)
    click_len = int(0.03 * sr)
    t = np.linspace(0.0, 0.03, click_len, endpoint=False)
    env = np.exp(-t * 110.0)
    beat_idx = 0
    while beat_idx * 0.5 < duration_sec - 0.05:
        start = round(beat_idx * 0.5 * sr)
        end = min(start + click_len, n)
        freq = 1200.0 if beat_idx % 4 == 0 else 750.0
        amp = 0.6 if beat_idx % 4 == 0 else 0.3
        y[start:end] += (amp * np.sin(2.0 * np.pi * freq * t[: end - start]) * env[: end - start]).astype(
            np.float32
        )
        beat_idx += 1

    wav = tmp_path / "track.wav"
    mp3 = tmp_path / "track.mp3"
    sf.write(str(wav), np.clip(y, -0.98, 0.98), sr)
    subprocess.run(
        [get_settings().ffmpeg_bin, "-y", "-i", str(wav), "-b:a", "192k", str(mp3)],
        capture_output=True,
        text=True,
        check=True,
    )
    return mp3


def _make_clip_mp4(path: Path, duration_sec: float, color: str, tag: str = "") -> Path:
    cmd = [
        get_settings().ffmpeg_bin,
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
    ]
    if tag:
        cmd.extend(["-metadata", f"comment={tag}"])
    cmd.append(str(path))
    subprocess.run(cmd, capture_output=True, text=True, check=True)
    return path


def test_openapi_docs_and_health():
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 200
    schema = client.get("/openapi.json").json()
    assert "/api/v1/projects" in schema["paths"]
    assert "/api/v1/projects/{project_id}/render-estimate" in schema["paths"]


def test_full_api_lifecycle_postgres_and_minio(tmp_path: Path):
    prev_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    try:
        client = TestClient(app)

        # 1. Create Project
        create_resp = client.post(
            "/api/v1/projects",
            json={
                "title": "Midnight Chrome",
                "music_style": "Dark Synthwave",
                "aspect_ratio": "16:9",
                "target_clip_duration": 8.0,
                "lyrics_raw": "[Verse 1]\nNeon rain falls on the street\n[Chorus]\nMoving to the midnight beat",
                "character_bible": {
                    "description": "cyber vocalist in black trench coat",
                    "has_mask": True,
                    "mask_description": "chrome cyberpunk mask",
                    "visual_style": "anamorphic 35mm neon cinematography",
                },
            },
        )
        assert create_resp.status_code == 201, create_resp.text
        project = create_resp.json()
        project_id = project["id"]

        # Verify project appears in GET /api/v1/projects
        list_resp = client.get("/api/v1/projects")
        assert list_resp.status_code == 200
        assert any(p["id"] == project_id for p in list_resp.json())

        # 2. Request Presigned URL & upload real MP3 directly to MinIO
        audio_file = _make_120bpm_mp3(tmp_path, duration_sec=16.0)
        up_url_resp = client.post(
            f"/api/v1/projects/{project_id}/audio-upload-url",
            json={"filename": "track.mp3", "content_type": "audio/mpeg"},
        )
        assert up_url_resp.status_code == 200, up_url_resp.text
        audio_upload_url = up_url_resp.json()["upload_url"]

        put_audio = httpx.put(
            audio_upload_url,
            content=audio_file.read_bytes(),
            headers={"Content-Type": "audio/mpeg"},
            timeout=30.0,
        )
        assert put_audio.status_code in {200, 204}, put_audio.text

        # 3. Trigger Audio Analysis (Celery eager task) & check Job status
        analyze_resp = client.post(
            f"/api/v1/projects/{project_id}/analyze",
            json={"skip_demucs": True},
        )
        assert analyze_resp.status_code == 202, analyze_resp.text
        analyze_job_id = analyze_resp.json()["job_id"]

        job_resp = client.get(f"/api/v1/jobs/{analyze_job_id}")
        assert job_resp.status_code == 200
        job_data = job_resp.json()
        assert job_data["status"] == "completed", job_data
        assert job_data["progress"] == 100

        # 4. Generate Script with MockLLMProvider
        script_resp = client.post(
            f"/api/v1/projects/{project_id}/generate-script",
            json={"provider": "mock"},
        )
        assert script_resp.status_code == 200, script_resp.text
        project_with_scenes = script_resp.json()
        scenes = project_with_scenes["scenes"]
        assert len(scenes) >= 2
        assert project_with_scenes["status"] == "script_ready"

        # 5. Toggle Lip-Sync ON on scene 0 & regenerate its prompt
        scene0_id = scenes[0]["id"]
        patch_resp = client.patch(
            f"/api/v1/scenes/{scene0_id}",
            json={"lip_sync_enabled": True, "transition_in": "cut"},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["lip_sync_enabled"] is True

        regen_resp = client.post(
            f"/api/v1/scenes/{scene0_id}/regenerate-prompt",
            json={"lip_sync_enabled": True, "provider": "mock"},
        )
        assert regen_resp.status_code == 200
        assert "medium close-up" in regen_resp.json()["video_prompt"].lower()

        # 6. Upload synthetic clips to MinIO for every scene & confirm with ffprobe
        colors = ("red", "blue", "green", "purple")
        for idx, scene in enumerate(scenes):
            clip_path = _make_clip_mp4(
                tmp_path / f"clip_{idx}.mp4",
                duration_sec=8.0,
                color=colors[idx % 4],
                tag=f"{project_id}-{idx}",
            )
            clip_url_resp = client.post(
                f"/api/v1/scenes/{scene['id']}/clip-upload-url",
                json={"filename": f"scene_{idx}.mp4", "content_type": "video/mp4"},
            )
            assert clip_url_resp.status_code == 200
            put_clip = httpx.put(
                clip_url_resp.json()["upload_url"],
                content=clip_path.read_bytes(),
                headers={"Content-Type": "video/mp4"},
                timeout=30.0,
            )
            assert put_clip.status_code in {200, 204}, put_clip.text

            confirm_resp = client.post(f"/api/v1/scenes/{scene['id']}/confirm-upload")
            assert confirm_resp.status_code == 200, confirm_resp.text
            confirmed = confirm_resp.json()
            assert confirmed["scene"]["status"] == "uploaded"
            assert abs(confirmed["probe"]["duration_sec"] - 8.0) <= 0.1

        # 7. Check Render Estimate before render (1 lip-sync scene, 0 cached)
        est_before = client.get(
            f"/api/v1/projects/{project_id}/render-estimate",
            params={"lipsync_provider": "mock"},
        )
        assert est_before.status_code == 200
        est_data = est_before.json()
        assert est_data["total_scenes"] == len(scenes)
        assert est_data["lipsync_enabled_scenes"] == 1
        assert est_data["lipsync_to_process"] == 1

        # 8. Trigger Full Render & verify job completion
        render_resp = client.post(
            f"/api/v1/projects/{project_id}/render",
            json={"lipsync_provider": "mock"},
        )
        assert render_resp.status_code == 202, render_resp.text
        render_job_id = render_resp.json()["job_id"]

        render_job = client.get(f"/api/v1/jobs/{render_job_id}").json()
        assert render_job["status"] == "completed", render_job
        assert render_job["progress"] == 100
        assert render_job["result"]["lipsync_calls_made"] == 1

        # 9. Fetch completed project & download final MP4 from MinIO presigned URL
        final_proj = client.get(f"/api/v1/projects/{project_id}").json()
        assert final_proj["status"] == "completed"
        assert final_proj["final_video_url"]

        dl_resp = httpx.get(final_proj["final_video_url"], timeout=30.0)
        assert dl_resp.status_code == 200
        downloaded_mp4 = tmp_path / "downloaded_final.mp4"
        downloaded_mp4.write_bytes(dl_resp.content)

        info = probe_video(downloaded_mp4)
        expected_duration = sum(s["target_duration_sec"] for s in scenes)
        assert info.width == 1920
        assert info.height == 1080
        assert info.has_audio is True
        assert abs(info.duration_sec - expected_duration) <= 0.08

        # 10. Verify render-estimate now detects the cached lip-sync scene (0 to process!)
        est_after = client.get(
            f"/api/v1/projects/{project_id}/render-estimate",
            params={"lipsync_provider": "mock"},
        ).json()
        assert est_after["lipsync_cached_scenes"] == 1
        assert est_after["lipsync_to_process"] == 0
    finally:
        celery_app.conf.task_always_eager = prev_eager
