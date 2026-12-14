import asyncio
import uuid

import main


def make_job(test_db, status="pending"):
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


def test_run_job_completes(test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "SessionLocal", test_db)
    monkeypatch.setattr(main, "WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setattr(main, "start_sandbox", lambda workspace: "test-container")
    monkeypatch.setattr(main, "stop_sandbox", lambda container_name: None)

    def fake_run_agent(task, workspace, container_name="", should_cancel=None):
        return {"result": "all done", "iterations": 2}

    monkeypatch.setattr(main, "run_agent", fake_run_agent)

    job_id = make_job(test_db)
    main.run_job(job_id)

    db = test_db()
    job = db.query(main.Job).filter(main.Job.id == job_id).first()
    assert job.status == "completed"
    assert job.result == "all done"
    assert job.started_at is not None
    assert job.completed_at is not None

    event_types = [log.event_type for log in db.query(main.ExecutionLog).all()]
    assert "job_started" in event_types
    assert "job_finished" in event_types
    db.close()


def test_run_job_fails_when_sandbox_fails(test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "SessionLocal", test_db)
    monkeypatch.setattr(main, "WORKSPACE_ROOT", str(tmp_path))

    def fake_start_sandbox(workspace):
        raise RuntimeError("docker is down")

    monkeypatch.setattr(main, "start_sandbox", fake_start_sandbox)
    monkeypatch.setattr(main, "stop_sandbox", lambda container_name: None)

    job_id = make_job(test_db)
    main.run_job(job_id)

    db = test_db()
    job = db.query(main.Job).filter(main.Job.id == job_id).first()
    assert job.status == "failed"
    assert job.error == "docker is down"

    event_types = [log.event_type for log in db.query(main.ExecutionLog).all()]
    assert "job_failed" in event_types
    db.close()


def test_run_job_times_out(test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "SessionLocal", test_db)
    monkeypatch.setattr(main, "WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setattr(main, "start_sandbox", lambda workspace: "test-container")
    monkeypatch.setattr(main, "stop_sandbox", lambda container_name: None)

    def fake_run_agent(task, workspace, container_name="", should_cancel=None):
        return {"result": "Agent timed out", "iterations": 3}

    monkeypatch.setattr(main, "run_agent", fake_run_agent)

    job_id = make_job(test_db)
    main.run_job(job_id)

    db = test_db()
    job = db.query(main.Job).filter(main.Job.id == job_id).first()
    assert job.status == "timed_out"
    db.close()


def test_run_job_cancelled_during_execution(test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "SessionLocal", test_db)
    monkeypatch.setattr(main, "WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setattr(main, "start_sandbox", lambda workspace: "test-container")
    monkeypatch.setattr(main, "stop_sandbox", lambda container_name: None)

    job_id = make_job(test_db)

    def fake_run_agent(task, workspace, container_name="", should_cancel=None):
        db2 = test_db()
        job = db2.query(main.Job).filter(main.Job.id == job_id).first()
        job.status = "cancelled"
        db2.commit()
        db2.close()
        return {"result": "Agent cancelled", "iterations": 1}

    monkeypatch.setattr(main, "run_agent", fake_run_agent)
    main.cancelled_job_ids.add(job_id)

    main.run_job(job_id)

    db = test_db()
    job = db.query(main.Job).filter(main.Job.id == job_id).first()
    assert job.status == "cancelled"

    event_types = [log.event_type for log in db.query(main.ExecutionLog).all()]
    assert "job_cancelled" in event_types
    assert job_id not in main.cancelled_job_ids
    db.close()


def test_execute_job_calls_run_job(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "run_job", lambda job_id: calls.append(job_id))

    asyncio.run(main.execute_job("job-1"))

    assert calls == ["job-1"]
