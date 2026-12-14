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

## Submit a job

Jobs run automatically in the background after you submit them.

```bash
curl -X POST http://localhost:8000/jobs \
  -H "Content-Type: application/json" \
  -d '{"task":"create a hello.py that prints hello"}'

curl http://localhost:8000/jobs
curl http://localhost:8000/jobs/<job-id>
curl http://localhost:8000/jobs/<job-id>/logs
```

## Run an agent

```bash
curl -X POST http://localhost:8000/agent/run \
  -H "Content-Type: application/json" \
  -d '{"task":"create a hello.py that prints hello"}'
```

## Dashboard

Open http://localhost:8000/ to see job status, logs, durations, and token usage.

## Benchmarks

See `BENCHMARKS.md` for the benchmark harness and results template.

## Run tests

```bash
docker compose run --rm api uv run pytest
```
