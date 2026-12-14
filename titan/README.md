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

## Run an agent

```bash
curl -X POST http://localhost:8000/agent/run \
  -H "Content-Type: application/json" \
  -d '{"task":"create a hello.py that prints hello"}'
```

## Run tests

```bash
docker compose run --rm api uv run pytest
```
