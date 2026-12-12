# Titan

AI coding agent runtime.

## Run

```bash
cp .env.example .env
docker compose up --build
```

## Health check

```bash
curl http://localhost:8000/health
```

## Run tests

```bash
docker compose run --rm api uv run pytest
```
