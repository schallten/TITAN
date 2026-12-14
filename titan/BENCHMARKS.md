# Benchmarks

This is a simple benchmark harness for Titan.

## What it measures

- total jobs
- completed / failed / timed out
- failure rate
- total elapsed time
- throughput (jobs per second)
- average / p50 / p95 job duration
- total tokens used

## Before running

1. Start Titan:
   ```bash
   cd titan
   cp .env.example .env
   docker compose up --build
   ```
2. Put a real `OPENROUTER_API_KEY` in `.env`.
3. Make sure Docker is running (sandbox uses Docker).

## Run

From `titan/`:

```bash
uv run python bench.py --base-url http://localhost:8000 --counts 1,5,20
```

Options:

- `--base-url` Titan API URL (default: `http://localhost:8000`)
- `--counts` comma-separated job counts to run (default: `1,5`)
- `--task` task to submit for each job
- `--poll-seconds` how often to poll job status (default: `2`)

Example:

```bash
uv run python bench.py --counts 1,5,20,50 --task "Create a file called hello.py that prints hello and then run it."
```

## Suggested test plan

Run these levels:

- 1 job
- 5 jobs
- 20 jobs
- 50 jobs

For each run, record:

- machine CPU / RAM
- OS
- Docker version
- `MAX_CONCURRENT_JOBS`
- model (`OPENROUTER_MODEL`)
- sandbox limits (`SANDBOX_MEMORY`, `SANDBOX_CPUS`)
- output from `bench.py`

## Results template

| Date | Machine | Model | Max concurrent jobs | Jobs | Completed | Failed | Timed out | Failure rate | Avg duration (s) | p95 duration (s) | Elapsed (s) | Throughput (jobs/s) | Total tokens |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
|  |  |  |  |  |  |  |  |  |  |  |  |  |  |

## Notes

- Real results depend on the LLM model, API rate limits, machine size, and Docker limits.
- `MAX_CONCURRENT_JOBS` controls how many jobs Titan runs at once.
- Use `/metrics` and the dashboard (`/`) while a benchmark is running to watch progress.
