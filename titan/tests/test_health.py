from fastapi.testclient import TestClient

import main


def test_health_when_database_is_connected(monkeypatch):
    monkeypatch.setattr(main, "check_database", lambda: True)
    monkeypatch.setattr(main.Base.metadata, "create_all", lambda bind=None: None)
    monkeypatch.setattr(main, "recover_jobs", lambda: None)
    monkeypatch.setattr(main, "cleanup_orphan_containers", lambda: None)

    with TestClient(main.app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}


def test_health_when_database_is_not_connected(monkeypatch):
    monkeypatch.setattr(main, "check_database", lambda: False)
    monkeypatch.setattr(main.Base.metadata, "create_all", lambda bind=None: None)
    monkeypatch.setattr(main, "recover_jobs", lambda: None)
    monkeypatch.setattr(main, "cleanup_orphan_containers", lambda: None)

    with TestClient(main.app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "error", "database": "not_connected"}
