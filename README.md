# TITAN

**TITAN** stands for **Total Intelligence Task Automation Network**.

Titan is a platform for running AI coding agents in isolated environments. You give Titan a coding task, and it runs an agent to complete the work and return the result.

## Quick start

```bash
cd titan
cp .env.example .env
docker compose up --build
```

Health check:

```bash
curl http://localhost:8000/health
```