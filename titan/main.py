import asyncio
import json
import os
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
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

WORKSPACE_ROOT = os.getenv("WORKSPACE_ROOT", "/workspaces")
WORKSPACE_VOLUME = os.getenv("WORKSPACE_VOLUME", "titan_workspaces")
SANDBOX_IMAGE = os.getenv("SANDBOX_IMAGE", "titan-sandbox:latest")
SANDBOX_MEMORY = os.getenv("SANDBOX_MEMORY", "256m")
SANDBOX_CPUS = os.getenv("SANDBOX_CPUS", "0.5")
SANDBOX_NETWORK = os.getenv("SANDBOX_NETWORK", "none")

MAX_CONCURRENT_JOBS = int(os.getenv("MAX_CONCURRENT_JOBS", "5"))
job_semaphore = asyncio.Semaphore(MAX_CONCURRENT_JOBS)
cancelled_job_ids = set()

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


class ExecutionLog(Base):
    __tablename__ = "execution_logs"

    id = Column(String(36), primary_key=True)
    job_id = Column(String(36), nullable=False)
    event_type = Column(String, nullable=False)
    content = Column(Text, nullable=True)
    timestamp = Column(DateTime(timezone=True), nullable=False)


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


class LogResponse(BaseModel):
    id: str
    job_id: str
    event_type: str
    content: str | None
    timestamp: datetime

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


def add_log(db, job_id, event_type, content):
    log = ExecutionLog(
        id=str(uuid.uuid4()),
        job_id=job_id,
        event_type=event_type,
        content=content,
        timestamp=now_utc(),
    )
    db.add(log)
    db.commit()
    return log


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
def create_job(
    request: CreateJobRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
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

    change_job_status(job, JOB_STATUS_QUEUED)
    db.commit()
    db.refresh(job)

    add_log(db, job.id, "job_queued", task)
    background_tasks.add_task(execute_job, job.id)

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

    if job.status == JOB_STATUS_RUNNING:
        cancelled_job_ids.add(job_id)

    if not can_change_status(job.status, JOB_STATUS_CANCELLED):
        raise HTTPException(status_code=400, detail="Job cannot be cancelled")

    change_job_status(job, JOB_STATUS_CANCELLED)
    db.commit()
    db.refresh(job)

    add_log(db, job.id, "job_cancelled", "Job cancelled by user")

    return job


@app.get("/jobs/{job_id}/logs", response_model=list[LogResponse])
def get_job_logs(job_id: str, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()

    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    logs = (
        db.query(ExecutionLog)
        .filter(ExecutionLog.job_id == job_id)
        .order_by(ExecutionLog.timestamp.asc())
        .all()
    )
    return logs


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
    os.chmod(path, 0o666)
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


def make_workspace():
    os.makedirs(WORKSPACE_ROOT, exist_ok=True)
    workspace_name = "job-" + str(uuid.uuid4())
    workspace = os.path.join(WORKSPACE_ROOT, workspace_name)
    os.makedirs(workspace, exist_ok=True)
    os.chmod(workspace, 0o777)
    return workspace


def start_sandbox(workspace):
    container_name = "titan-sandbox-" + str(uuid.uuid4())

    command = [
        "docker",
        "run",
        "-d",
        "--name",
        container_name,
        "--memory",
        SANDBOX_MEMORY,
        "--cpus",
        SANDBOX_CPUS,
        "--network",
        SANDBOX_NETWORK,
        "--pids-limit",
        "128",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=64m",
        "-v",
        WORKSPACE_VOLUME + ":/workspaces",
        "-w",
        workspace,
        SANDBOX_IMAGE,
        "sleep",
        "infinity",
    ]

    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError("Could not start sandbox: " + result.stderr)

    return container_name


def run_in_sandbox(container_name, command):
    docker_command = [
        "docker",
        "exec",
        container_name,
        "sh",
        "-c",
        command,
    ]

    try:
        result = subprocess.run(
            docker_command,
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


def stop_sandbox(container_name):
    if container_name == "":
        return

    subprocess.run(
        ["docker", "rm", "-f", container_name],
        capture_output=True,
        text=True,
    )


def run_command_local(command, workspace):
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


def tool_run_command(args, workspace, container_name):
    command = args["command"]

    if container_name == "":
        return run_command_local(command, workspace)

    return run_in_sandbox(container_name, command)


def limit_output(text):
    if len(text) <= TOOL_OUTPUT_MAX_CHARS:
        return text
    return text[:TOOL_OUTPUT_MAX_CHARS] + "\n... [output truncated]"


def execute_tool(name, args, workspace, container_name=""):
    try:
        if name == "read_file":
            output = tool_read_file(args, workspace)
        elif name == "write_file":
            output = tool_write_file(args, workspace)
        elif name == "list_files":
            output = tool_list_files(args, workspace)
        elif name == "run_command":
            output = tool_run_command(args, workspace, container_name)
        else:
            return "Error: unknown tool " + name
    except Exception as error:
        return "Error: " + str(error)

    return limit_output(output)


def run_agent(task, workspace, container_name="", should_cancel=None):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": task},
    ]
    start_time = time.time()

    for iteration in range(AGENT_MAX_ITERATIONS):
        if should_cancel is not None and should_cancel():
            return {"result": "Agent cancelled", "iterations": iteration}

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
            output = execute_tool(function["name"], args, workspace, container_name)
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


def is_job_cancelled(job_id):
    return job_id in cancelled_job_ids


async def execute_job(job_id):
    async with job_semaphore:
        await asyncio.to_thread(run_job, job_id)


def run_job(job_id):
    db = SessionLocal()

    try:
        job = db.query(Job).filter(Job.id == job_id).first()

        if job is None:
            return

        if job.status not in (JOB_STATUS_PENDING, JOB_STATUS_QUEUED):
            return

        if job.status == JOB_STATUS_PENDING:
            change_job_status(job, JOB_STATUS_QUEUED)

        change_job_status(job, JOB_STATUS_RUNNING)
        db.commit()
        db.refresh(job)

        add_log(db, job_id, "job_started", job.task)

        workspace = make_workspace()
        container_name = ""

        try:
            container_name = start_sandbox(workspace)
            outcome = run_agent(
                job.task,
                workspace,
                container_name,
                should_cancel=lambda: is_job_cancelled(job_id),
            )
        except Exception as error:
            db.refresh(job)

            if job.status != JOB_STATUS_CANCELLED:
                change_job_status(job, JOB_STATUS_FAILED)
                job.error = str(error)
                db.commit()

            add_log(db, job_id, "job_failed", str(error))
            return
        finally:
            stop_sandbox(container_name)

        db.refresh(job)

        if job.status == JOB_STATUS_CANCELLED:
            cancelled_job_ids.discard(job_id)
            add_log(db, job_id, "job_cancelled", "Job cancelled during execution")
            return

        if outcome["result"] == "Agent timed out":
            change_job_status(job, JOB_STATUS_TIMED_OUT)
            job.error = outcome["result"]
            db.commit()
            add_log(db, job_id, "job_timed_out", outcome["result"])
            return

        change_job_status(job, JOB_STATUS_COMPLETED)
        job.result = outcome["result"]
        db.commit()

        add_log(db, job_id, "job_finished", outcome["result"])
    finally:
        db.close()


class AgentRunRequest(BaseModel):
    task: str


@app.post("/agent/run")
def run_agent_endpoint(request: AgentRunRequest):
    task = request.task.strip()
    if task == "":
        raise HTTPException(status_code=400, detail="Task is required")

    workspace = make_workspace()
    container_name = ""

    try:
        container_name = start_sandbox(workspace)
        outcome = run_agent(task, workspace, container_name)
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail="LLM request failed: " + str(error))
    except RuntimeError as error:
        raise HTTPException(status_code=500, detail=str(error))
    finally:
        stop_sandbox(container_name)

    outcome["workspace"] = workspace
    return outcome
