import asyncio
import uuid

import httpx
import pytest

import main


class FakeResponse:
    def __init__(self, status_code, data=None):
        self.status_code = status_code
        self.data = data or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPError("request failed")

    def json(self):
        return self.data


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


def test_call_llm_retries_after_500(monkeypatch):
    calls = []
    responses = [
        FakeResponse(500),
        FakeResponse(200, {"choices": [{"message": {"content": "hi"}}]}),
    ]

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append(url)
        return responses.pop(0)

    monkeypatch.setattr(main.httpx, "post", fake_post)
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)

    message = main.call_llm([{"role": "user", "content": "hi"}])

    assert message["content"] == "hi"
    assert len(calls) == 2


def test_call_llm_retries_after_429(monkeypatch):
    calls = []
    responses = [
        FakeResponse(429),
        FakeResponse(200, {"choices": [{"message": {"content": "ok"}}]}),
    ]

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append(url)
        return responses.pop(0)

    monkeypatch.setattr(main.httpx, "post", fake_post)
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)

    message = main.call_llm([])

    assert message["content"] == "ok"
    assert len(calls) == 2


def test_call_llm_retries_after_network_error(monkeypatch):
    calls = []
    responses = [
        httpx.HTTPError("connection reset"),
        FakeResponse(200, {"choices": [{"message": {"content": "ok"}}]}),
    ]

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append(url)
        result = responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(main.httpx, "post", fake_post)
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)

    message = main.call_llm([])

    assert message["content"] == "ok"
    assert len(calls) == 2


def test_call_llm_gives_up_after_max_attempts(monkeypatch):
    calls = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append(url)
        return FakeResponse(503)

    monkeypatch.setattr(main.httpx, "post", fake_post)
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(main, "LLM_MAX_ATTEMPTS", 3)

    with pytest.raises(httpx.HTTPError):
        main.call_llm([])

    assert len(calls) == 3


def test_call_llm_does_not_retry_on_400(monkeypatch):
    calls = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append(url)
        return FakeResponse(400)

    monkeypatch.setattr(main.httpx, "post", fake_post)
    monkeypatch.setattr(main.time, "sleep", lambda seconds: None)

    with pytest.raises(httpx.HTTPError):
        main.call_llm([])

    assert len(calls) == 1


def test_recover_jobs_marks_stale_jobs_failed(test_db, monkeypatch):
    monkeypatch.setattr(main, "SessionLocal", test_db)

    running_id = make_job(test_db, "running")
    queued_id = make_job(test_db, "queued")

    main.recover_jobs()

    db = test_db()

    running_job = db.query(main.Job).filter(main.Job.id == running_id).first()
    queued_job = db.query(main.Job).filter(main.Job.id == queued_id).first()

    assert running_job.status == "failed"
    assert queued_job.status == "failed"
    assert running_job.error == "Application restarted before the job finished"

    event_types = [log.event_type for log in db.query(main.ExecutionLog).all()]
    assert event_types.count("job_failed") == 2
    db.close()


def test_cleanup_orphan_containers(monkeypatch):
    calls = []

    def fake_run(command, capture_output=True, text=True, timeout=None):
        calls.append(command)

        class Result:
            returncode = 0
            stderr = ""

        result = Result()
        if command[1] == "ps":
            result.stdout = "abc123\ndef456\n"
        else:
            result.stdout = ""
        return result

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    main.cleanup_orphan_containers()

    assert calls[0] == ["docker", "ps", "-q", "--filter", "name=titan-sandbox-"]
    assert calls[1] == ["docker", "rm", "-f", "abc123"]
    assert calls[2] == ["docker", "rm", "-f", "def456"]


def test_cleanup_orphan_containers_handles_docker_failure(monkeypatch):
    def fake_run(command, capture_output=True, text=True, timeout=None):
        raise FileNotFoundError("docker not found")

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    main.cleanup_orphan_containers()


def test_run_agent_stops_when_cancelled(tmp_path, monkeypatch):
    def fake_call_llm(messages):
        pytest.fail("LLM should not be called for a cancelled job")

    monkeypatch.setattr(main, "call_llm", fake_call_llm)

    outcome = main.run_agent("task", str(tmp_path), should_cancel=lambda: True)

    assert outcome["result"] == "Agent cancelled"
    assert outcome["iterations"] == 0


def test_check_database_returns_false_when_connection_fails(monkeypatch):
    def fake_connect():
        raise RuntimeError("db down")

    monkeypatch.setattr(main.engine, "connect", fake_connect)

    assert main.check_database() is False


def test_run_in_sandbox_handles_timeout(monkeypatch):
    def fake_run(command, capture_output, text, timeout=None):
        raise main.subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    output = main.run_in_sandbox("box", "sleep 100")

    assert "timed out" in output


def test_start_sandbox_raises_when_docker_fails(monkeypatch):
    def fake_run(command, capture_output, text, timeout=None):
        class Result:
            returncode = 1
            stdout = ""
            stderr = "no such image"

        return Result()

    monkeypatch.setattr(main.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError):
        main.start_sandbox("/workspaces/job-1")


def test_execute_job_does_not_crash_on_unexpected_error(monkeypatch):
    def fake_run_job(job_id):
        raise RuntimeError("boom")

    monkeypatch.setattr(main, "run_job", fake_run_job)

    asyncio.run(main.execute_job("job-1"))
