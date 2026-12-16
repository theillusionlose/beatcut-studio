# BeatCut Studio

AI music video creator monorepo (see [PRD.md](./PRD.md) for the full product specification and phased plan).

## Structure

- `backend/` — Python 3.12+ FastAPI API, audio analysis, AI script generator, FFmpeg beat-sync engine, conditional lip-sync, and Celery workers.
- `mobile/` — React Native (Expo, TypeScript) mobile client (initialized in Stage 6).
- `docker-compose.yml` — Local PostgreSQL 16, Redis 7, and MinIO (S3-compatible storage).

## Quick Start (Stage 0)

1. Start local infrastructure:
   ```bash
   docker compose up -d
   ```
2. Copy environment template:
   ```bash
   cp backend/.env.example backend/.env
   ```
3. Run backend tests:
   ```bash
   cd backend
   uv run pytest
   ```
