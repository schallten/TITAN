from fastapi.testclient import TestClient

import main


def test_health_when_database_is_connected(monkeypatch):
    def fake_check_database():
        return True

    monkeypatch.setattr(main, "check_database", fake_check_database)

    client = TestClient(main.app)
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}


def test_health_when_database_is_not_connected(monkeypatch):
    def fake_check_database():
        return False

    monkeypatch.setattr(main, "check_database", fake_check_database)

    client = TestClient(main.app)
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "error", "database": "not_connected"}
