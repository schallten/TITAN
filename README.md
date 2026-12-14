# TITAN

**TITAN** stands for **Total Intelligence Task Automation Network**.

Titan is a self-hosted platform for running AI coding tasks. You describe a task, Titan runs an agent in an isolated workspace, and you get the result, logs, and run details.

## Why Titan

- **Web dashboard:** submit tasks and watch progress from your browser.
- **Isolated runs:** agent commands run in a sandboxed workspace.
- **Job tracking:** see status, logs, duration, token usage, and results.
- **API access:** submit and manage tasks programmatically.
- **Self-hosted:** run it on your own machine with your own model key.

## Quick start

```bash
cd titan
cp .env.example .env
```

Add your `OPENROUTER_API_KEY` to `.env`, then run:

```bash
docker compose up --build
```

Open the dashboard:

```text
http://localhost:8000/
```

## Example task

```text
Create a Python script called calc.py with add(a,b) and subtract(a,b). Create test_calc.py using unittest. Run the tests.
```

## API

- `POST /jobs` — submit a task
- `GET /jobs` — list jobs
- `GET /jobs/{id}` — get job details
- `GET /jobs/{id}/logs` — get job logs
- `POST /jobs/{id}/cancel` — cancel a job
- `GET /metrics` — view run metrics

## AI disclosure

Some parts of this project were created with AI assistance. All AI-assisted changes were reviewed and integrated by the project author.
