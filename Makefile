.PHONY: dev-backend dev-frontend dev test lint lint-backend lint-frontend migrate reset-db backup-db record-trace

dev-backend:
	uv run uvicorn backend.main:app --reload --port 9000

dev-frontend:
	cd frontend && npm run dev

dev:
	npx concurrently "make dev-backend" "make dev-frontend"

test:
	uv run pytest -x -q

lint: lint-backend lint-frontend

lint-backend:
	uv run ruff check backend tests
	uv run ruff format --check backend tests
	uv run pyright

lint-frontend:
	cd frontend && npm run lint

migrate:
	uv run alembic upgrade head

reset-db:
	rm -f data/switchboard.db data/switchboard.db-wal data/switchboard.db-shm
	uv run alembic upgrade head

backup-db:
	@mkdir -p backups
	cp data/switchboard.db "backups/switchboard-$$(date +%Y%m%d-%H%M%S).db"

record-trace:
	@echo "Usage: make record-trace preset=debate_club"
	uv run python -m backend.record_trace --preset $(preset)
