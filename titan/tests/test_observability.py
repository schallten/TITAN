import uuid

import main


def make_job(test_db, status):
    db = test_db()
    job = main.Job(
        id=str(uuid.uuid4()),
        task="build something",
        status=status,
        created_at=main.now_utc(),
    )
    job_id = job.id
    db.add(job)
    db.commit()
    db.close()
    return job_id


def test_job_response_includes_duration():
    now = main.now_utc()
    job = main.Job(
        id="job-1",
        task="task",
        status="completed",
        created_at=now,
        started_at=now,
        completed_at=now,
    )

    response = main.JobResponse.model_validate(job)

    assert response.duration_seconds == 0.0


def test_job_response_duration_is_none_when_unfinished():
    job = main.Job(
        id="job-1",
        task="task",
        status="running",
        created_at=main.now_utc(),
        started_at=main.now_utc(),
    )

    response = main.JobResponse.model_validate(job)

    assert response.duration_seconds is None


def test_run_agent_accumulates_usage(tmp_path, monkeypatch):
    def fake_call_llm(messages):
        return {
            "content": "done",
            "tool_calls": None,
            "_usage": {"total_tokens": 42},
        }

    monkeypatch.setattr(main, "call_llm", fake_call_llm)

    outcome = main.run_agent("task", str(tmp_path))

    assert outcome["total_tokens"] == 42
    assert outcome["llm_seconds"] >= 0


def test_run_agent_handles_missing_usage(tmp_path, monkeypatch):
    def fake_call_llm(messages):
        return {"content": "done", "tool_calls": None}

    monkeypatch.setattr(main, "call_llm", fake_call_llm)

    outcome = main.run_agent("task", str(tmp_path))

    assert outcome["total_tokens"] == 0


def test_run_job_saves_usage_stats(test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "SessionLocal", test_db)
    monkeypatch.setattr(main, "WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setattr(main, "start_sandbox", lambda workspace: "test-container")
    monkeypatch.setattr(main, "stop_sandbox", lambda container_name: None)
    monkeypatch.setattr(main, "get_sandbox_memory", lambda container_name: "1MiB / 256MiB")

    def fake_run_agent(task, workspace, container_name="", should_cancel=None):
        return {
            "result": "all done",
            "iterations": 2,
            "total_tokens": 120,
            "llm_seconds": 1.5,
        }

    monkeypatch.setattr(main, "run_agent", fake_run_agent)

    job_id = make_job(test_db, "queued")
    main.run_job(job_id)

    db = test_db()
    job = db.query(main.Job).filter(main.Job.id == job_id).first()
    assert job.status == "completed"
    assert job.total_tokens == 120
    assert job.llm_seconds == 1.5
    assert job.sandbox_memory == "1MiB / 256MiB"
    db.close()


def test_get_sandbox_memory(monkeypatch):
    def fake_run(command, capture_output=True, text=True, timeout=None):
        class Result:
            returncode = 0
            stdout = "1MiB / 256MiB\n"
            stderr = ""

        return Result()

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    assert main.get_sandbox_memory("box") == "1MiB / 256MiB"


def test_get_sandbox_memory_without_container():
    assert main.get_sandbox_memory("") is None


def test_get_sandbox_memory_handles_failure(monkeypatch):
    def fake_run(command, capture_output=True, text=True, timeout=None):
        raise FileNotFoundError("docker not found")

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    assert main.get_sandbox_memory("box") is None


def test_metrics_endpoint(client):
    client.post("/jobs", json={"task": "first"})
    client.post("/jobs", json={"task": "second"})

    response = client.get("/metrics")

    assert response.status_code == 200
    data = response.json()
    assert data["jobs"]["queued"] == 2
    assert data["jobs"]["completed"] == 0
    assert data["average_duration_seconds"] is None
    assert data["total_tokens"] == 0


def test_dashboard_returns_html(client):
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "TITAN" in response.text
