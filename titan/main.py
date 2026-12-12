import os
import uuid
from datetime import datetime, timezone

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
