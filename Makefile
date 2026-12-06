.PHONY: install dev run test cov lint fmt migrate revision docker-build up down clean

install:
	uv sync --all-groups

dev:
	uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8080

run:
	uv run uvicorn app.main:app --host 0.0.0.0 --port 8080

test:
	uv run pytest -q

cov:
	uv run pytest --cov=app --cov-report=term-missing -q

lint:
	uv run ruff check .
	uv run ruff format --check .

fmt:
	uv run ruff format .
	uv run ruff check . --fix

migrate:
	uv run alembic upgrade head

revision:
	uv run alembic revision --autogenerate -m "$(m)"

docker-build:
	docker build -t docforge-be:local .

up:
	docker compose up -d --build

down:
	docker compose down

clean:
	rm -f smoke.db docforge.db
	rm -rf var .pytest_cache .ruff_cache htmlcov .coverage
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
