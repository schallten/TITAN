import json
import os
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel
from sqlalchemy import Column, DateTime, String, Text, create_engine, text
from sqlalchemy.orm import Session, declarative_base, sessionmaker

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://titan:titan@db:5432/titan",
)

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")

AGENT_MAX_ITERATIONS = int(os.getenv("AGENT_MAX_ITERATIONS", "20"))
AGENT_MAX_SECONDS = int(os.getenv("AGENT_MAX_SECONDS", "300"))
TOOL_OUTPUT_MAX_CHARS = int(os.getenv("TOOL_OUTPUT_MAX_CHARS", "10000"))
COMMAND_TIMEOUT_SECONDS = int(os.getenv("COMMAND_TIMEOUT_SECONDS", "60"))

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()

app = FastAPI(title="Titan")


class Job(Base):
    __tablename__ = "jobs"

    id = Column(String(36), primary_key=True)
    task = Column(Text, nullable=False)
    status = Column(String, nullable=False, default="pending")
    result = Column(Text, nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class CreateJobRequest(BaseModel):
    task: str


class JobResponse(BaseModel):
    id: str
    task: str
    status: str
    result: str | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

    model_config = {"from_attributes": True}


JOB_STATUS_PENDING = "pending"
JOB_STATUS_QUEUED = "queued"
JOB_STATUS_RUNNING = "running"
JOB_STATUS_COMPLETED = "completed"
JOB_STATUS_FAILED = "failed"
JOB_STATUS_CANCELLED = "cancelled"
JOB_STATUS_TIMED_OUT = "timed_out"

ALLOWED_STATUS_CHANGES = {
    JOB_STATUS_PENDING: [JOB_STATUS_QUEUED, JOB_STATUS_CANCELLED],
    JOB_STATUS_QUEUED: [JOB_STATUS_RUNNING, JOB_STATUS_CANCELLED],
    JOB_STATUS_RUNNING: [
        JOB_STATUS_COMPLETED,
        JOB_STATUS_FAILED,
        JOB_STATUS_CANCELLED,
        JOB_STATUS_TIMED_OUT,
    ],
    JOB_STATUS_COMPLETED: [],
    JOB_STATUS_FAILED: [],
    JOB_STATUS_CANCELLED: [],
    JOB_STATUS_TIMED_OUT: [],
}


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def now_utc():
    return datetime.now(timezone.utc)


def check_database():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def can_change_status(old_status, new_status):
    allowed = ALLOWED_STATUS_CHANGES.get(old_status, [])
    return new_status in allowed


def change_job_status(job, new_status):
    if not can_change_status(job.status, new_status):
        raise HTTPException(status_code=400, detail="Invalid status change")

    job.status = new_status

    if new_status == JOB_STATUS_RUNNING:
        job.started_at = now_utc()

    if new_status in [
        JOB_STATUS_COMPLETED,
        JOB_STATUS_FAILED,
        JOB_STATUS_CANCELLED,
        JOB_STATUS_TIMED_OUT,
    ]:
        job.completed_at = now_utc()

    return job


@app.on_event("startup")
def startup():
    if check_database():
        Base.metadata.create_all(bind=engine)


@app.get("/health")
def health():
    database_ok = check_database()

    if database_ok:
        return {"status": "ok", "database": "connected"}

    return {"status": "error", "database": "not_connected"}


@app.post("/jobs", response_model=JobResponse)
def create_job(request: CreateJobRequest, db: Session = Depends(get_db)):
    task = request.task.strip()
    if task == "":
        raise HTTPException(status_code=400, detail="Task is required")

    job = Job(
        id=str(uuid.uuid4()),
        task=task,
        status=JOB_STATUS_PENDING,
        created_at=now_utc(),
    )

    db.add(job)
    db.commit()
    db.refresh(job)

    return job


@app.get("/jobs", response_model=list[JobResponse])
def list_jobs(db: Session = Depends(get_db)):
    jobs = db.query(Job).order_by(Job.created_at.desc()).all()
    return jobs


@app.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(job_id: str, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()

    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    return job


@app.post("/jobs/{job_id}/cancel", response_model=JobResponse)
def cancel_job(job_id: str, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()

    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    if job.status == JOB_STATUS_CANCELLED:
        return job

    if not can_change_status(job.status, JOB_STATUS_CANCELLED):
        raise HTTPException(status_code=400, detail="Job cannot be cancelled")

    change_job_status(job, JOB_STATUS_CANCELLED)
    db.commit()
    db.refresh(job)

    return job


SYSTEM_PROMPT = """You are a coding agent working inside an isolated workspace.
Use the available tools to complete the task.
When the task is done, reply with a short summary and no tool calls."""

TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files and folders inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a shell command inside the workspace.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
]


def call_llm(messages):
    url = OPENROUTER_BASE_URL + "/chat/completions"
    headers = {"Authorization": "Bearer " + OPENROUTER_API_KEY}
    payload = {
        "model": OPENROUTER_MODEL,
        "messages": messages,
        "tools": TOOL_DEFINITIONS,
    }

    response = httpx.post(url, json=payload, headers=headers, timeout=60)
    response.raise_for_status()

    data = response.json()
    return data["choices"][0]["message"]


def workspace_path(workspace, path):
    workspace_root = Path(workspace).resolve()
    full_path = (workspace_root / path).resolve()

    if not full_path.is_relative_to(workspace_root):
        raise ValueError("Path is outside the workspace")

    return full_path


def tool_read_file(args, workspace):
    path = workspace_path(workspace, args["path"])
    return path.read_text()


def tool_write_file(args, workspace):
    path = workspace_path(workspace, args["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(args["content"])
    return "File written: " + args["path"]


def tool_list_files(args, workspace):
    path = workspace_path(workspace, args.get("path", "."))

    entries = []
    for item in sorted(path.iterdir()):
        if item.is_dir():
            entries.append(item.name + "/")
        else:
            entries.append(item.name)

    if not entries:
        return "(empty)"

    return "\n".join(entries)


def tool_run_command(args, workspace):
    command = args["command"]

    try:
        result = subprocess.run(
            command,
            shell=True,
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return "Command timed out after " + str(COMMAND_TIMEOUT_SECONDS) + " seconds"

    output = "exit code: " + str(result.returncode) + "\n"
    output += "stdout:\n" + result.stdout + "\n"
    output += "stderr:\n" + result.stderr
    return output


def limit_output(text):
    if len(text) <= TOOL_OUTPUT_MAX_CHARS:
        return text
    return text[:TOOL_OUTPUT_MAX_CHARS] + "\n... [output truncated]"


def execute_tool(name, args, workspace):
    try:
        if name == "read_file":
            output = tool_read_file(args, workspace)
        elif name == "write_file":
            output = tool_write_file(args, workspace)
        elif name == "list_files":
            output = tool_list_files(args, workspace)
        elif name == "run_command":
            output = tool_run_command(args, workspace)
        else:
            return "Error: unknown tool " + name
    except Exception as error:
        return "Error: " + str(error)

    return limit_output(output)


def run_agent(task, workspace):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task},
    ]
    start_time = time.time()

    for iteration in range(AGENT_MAX_ITERATIONS):
        if time.time() - start_time > AGENT_MAX_SECONDS:
            return {"result": "Agent timed out", "iterations": iteration}

        message = call_llm(messages)

        tool_calls = message.get("tool_calls") or []
        clean_message = {"role": "assistant", "content": message.get("content")}
        if tool_calls:
            clean_message["tool_calls"] = tool_calls
        messages.append(clean_message)

        if not tool_calls:
            return {
                "result": message.get("content") or "",
                "iterations": iteration + 1,
            }

        for call in tool_calls:
            function = call["function"]
            try:
                args = json.loads(function.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            output = execute_tool(function["name"], args, workspace)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": output,
                }
            )

    return {
        "result": "Agent reached the maximum number of iterations",
        "iterations": AGENT_MAX_ITERATIONS,
    }


class AgentRunRequest(BaseModel):
    task: str


@app.post("/agent/run")
def run_agent_endpoint(request: AgentRunRequest):
    task = request.task.strip()
    if task == "":
        raise HTTPException(status_code=400, detail="Task is required")

    workspace = tempfile.mkdtemp(prefix="titan-")

    try:
        outcome = run_agent(task, workspace)
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail="LLM request failed: " + str(error))

    outcome["workspace"] = workspace
    return outcome
