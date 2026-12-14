import main


def test_create_job(client):
    response = client.post("/jobs", json={"task": "write a hello world script"})

    assert response.status_code == 200
    data = response.json()
    assert data["task"] == "write a hello world script"
    assert data["status"] == "queued"
    assert data["id"] != ""
    assert data["result"] is None
    assert data["error"] is None


def test_create_job_requires_task(client):
    response = client.post("/jobs", json={"task": "   "})

    assert response.status_code == 400
    assert response.json()["detail"] == "Task is required"


def test_list_jobs(client):
    client.post("/jobs", json={"task": "first task"})
    client.post("/jobs", json={"task": "second task"})

    response = client.get("/jobs")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2


def test_get_job(client):
    create_response = client.post("/jobs", json={"task": "my task"})
    job_id = create_response.json()["id"]

    response = client.get(f"/jobs/{job_id}")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == job_id
    assert data["task"] == "my task"


def test_get_job_not_found(client):
    response = client.get("/jobs/does-not-exist")

    assert response.status_code == 404
    assert response.json()["detail"] == "Job not found"


def test_cancel_job(client):
    create_response = client.post("/jobs", json={"task": "cancel me"})
    job_id = create_response.json()["id"]

    response = client.post(f"/jobs/{job_id}/cancel")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "cancelled"
    assert data["completed_at"] is not None


def test_cancel_missing_job(client):
    response = client.post("/jobs/does-not-exist/cancel")

    assert response.status_code == 404
    assert response.json()["detail"] == "Job not found"


def test_cancel_job_twice(client):
    create_response = client.post("/jobs", json={"task": "cancel me"})
    job_id = create_response.json()["id"]

    client.post(f"/jobs/{job_id}/cancel")
    response = client.post(f"/jobs/{job_id}/cancel")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "cancelled"


def test_get_job_logs(client):
    create_response = client.post("/jobs", json={"task": "log my job"})
    job_id = create_response.json()["id"]

    response = client.get(f"/jobs/{job_id}/logs")

    assert response.status_code == 200
    logs = response.json()
    assert len(logs) >= 1
    assert logs[0]["event_type"] == "job_queued"


def test_get_job_logs_not_found(client):
    response = client.get("/jobs/does-not-exist/logs")

    assert response.status_code == 404
    assert response.json()["detail"] == "Job not found"


def test_delete_job(client):
    create_response = client.post("/jobs", json={"task": "delete me"})
    job_id = create_response.json()["id"]
    client.post(f"/jobs/{job_id}/cancel")

    response = client.delete(f"/jobs/{job_id}")

    assert response.status_code == 200
    assert response.json()["status"] == "deleted"

    get_response = client.get(f"/jobs/{job_id}")
    assert get_response.status_code == 404


def test_delete_running_job_is_rejected(client):
    create_response = client.post("/jobs", json={"task": "running job"})
    job_id = create_response.json()["id"]

    response = client.delete(f"/jobs/{job_id}")

    assert response.status_code == 400
    assert response.json()["detail"] == "Cancel the job before deleting it"


def test_list_job_files(client, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "WORKSPACE_ROOT", str(tmp_path))
    create_response = client.post("/jobs", json={"task": "files"})
    job_id = create_response.json()["id"]

    workspace = tmp_path / job_id
    workspace.mkdir()
    (workspace / "hello.py").write_text("print('hi')")

    response = client.get(f"/jobs/{job_id}/files")

    assert response.status_code == 200
    assert response.json()["files"] == ["hello.py"]


def test_download_job_workspace(client, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "WORKSPACE_ROOT", str(tmp_path))
    create_response = client.post("/jobs", json={"task": "download"})
    job_id = create_response.json()["id"]

    workspace = tmp_path / job_id
    workspace.mkdir()
    (workspace / "hello.py").write_text("print('hi')")

    response = client.get(f"/jobs/{job_id}/download")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
