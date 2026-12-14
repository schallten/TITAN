import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main


@pytest.fixture
def test_db():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_session_local = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    main.Base.metadata.create_all(bind=test_engine)

    yield test_session_local

    main.Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def client(test_db, monkeypatch):
    monkeypatch.setattr(main, "check_database", lambda: False)

    async def fake_execute_job(job_id):
        return None

    monkeypatch.setattr(main, "execute_job", fake_execute_job)

    def override_get_db():
        db = test_db()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[main.get_db] = override_get_db

    with TestClient(main.app) as test_client:
        yield test_client

    main.app.dependency_overrides.clear()
