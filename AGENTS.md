# Switchboard — Claude Code Context

## Purpose
A visual sandbox for building and orchestrating AI agents. Single-user, local-first.

## Tech Stack
- **Backend:** Python 3.12+, FastAPI, aiosqlite (SQLite WAL), Alembic, LiteLLM, structlog
- **Frontend:** React, TypeScript (strict), Vite, React Flow, Zustand
- **Package Mgmt:** uv (pyproject.toml)
- **Linting:** Ruff (Python), pyright (basic), ESLint + Prettier (TS)
- **Testing:** pytest + pytest-asyncio, Playwright (E2E)
- **Deployment:** Docker Compose, Fly.io

## Commands
```bash
make dev            # Run backend + frontend
make dev-backend    # Backend only (uvicorn --reload :9000)
make dev-frontend   # Frontend only (Vite)
make test           # pytest
make lint           # ruff + pyright
make migrate        # alembic upgrade head
make reset-db       # Delete DB + re-migrate
make backup-db      # Copy DB to backups/
```

## Architecture Decisions
- LLM access goes through `LLMProvider` protocol — never import LiteLLM directly in business logic
- SQL behind repository pattern (`backend/repository.py`)
- Feature flags in `config.py` — frontend reads `GET /api/v1/features`
- Fernet encryption for API keys, auto-generated on first run
- structlog JSON to stdout with `request_id` binding

## Implementation Progress
- [x] Step 1: Project Skeleton & Config
- [ ] Step 2: Endpoint CRUD + Test Connection
- [ ] Step 3: Agent CRUD + Test in Isolation
- [ ] Step 4: Agent Runtime
- [ ] Step 5: Sandbox Session + Prompt Flow
- [ ] Step 6: WebSocket Event Stream
- [ ] Step 7: React Frontend: Core
- [ ] Step 8: React Frontend: Canvas
- [ ] Step 9: Presets
- [ ] Step 10: Demo Mode
- [ ] Step 11: Docker, Deployment & README
- [ ] Step 12: E2E + Final Polish
