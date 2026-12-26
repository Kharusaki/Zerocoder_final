"""Ключевой сценарий и критичные граничные случаи (модель подменяется заглушкой)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_processor
from app.core import review
from app.core.processor import ProcessingOutcome
from app.core.schemas import StructuredResult
from app.db.database import Base, get_db
from app.main import app


class FakeProcessor:
    def __init__(self):
        self.calls: list[str | None] = []
        self.error: Exception | None = None

    def process(self, text: str, model_key: str | None = None) -> ProcessingOutcome:
        self.calls.append(model_key)
        if self.error is not None:
            raise self.error
        if "непонятно" in text.lower():
            return ProcessingOutcome(review.safe_fallback(text), review.TOO_VAGUE, "fake")
        result = StructuredResult(
            item_type="task" if "купить" in text.lower() else "note",
            title=text[:60],
            due_date=None,
            priority="medium",
            tags=["тест"],
            confidence="high",
            needs_review=False,
        )
        return ProcessingOutcome(result, None, "fake")


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr("app.db.database.SessionLocal", session_factory)
    fake = FakeProcessor()
    app.dependency_overrides[get_db] = lambda: session_factory()
    app.dependency_overrides[get_processor] = lambda: fake
    with TestClient(app, raise_server_exceptions=False) as test_client:
        test_client.fake = fake
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


def test_capture_task_and_audit(client):
    resp = client.post("/capture", json={"text": "Купить кофе", "user_id": "u_1"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["item_type"] == "task"
    assert body["needs_review"] is False

    tasks = client.get("/tasks", params={"user_id": "u_1", "status": "open"}).json()
    assert [t["id"] for t in tasks] == [body["item_id"]]

    runs = client.get("/audit_runs").json()
    capture_run = next(r for r in runs if r["action"] == "capture")
    assert capture_run["status"] == "ok"
    assert capture_run["error"] is None
    assert capture_run["duration_ms"] >= 0


def test_capture_needs_review_and_inbox(client):
    resp = client.post("/capture", json={"text": "Сделай непонятно", "user_id": "u_1"})
    assert resp.status_code == 200
    assert resp.json()["needs_review"] is True

    inbox = client.get("/inbox", params={"needs_review": "true"}).json()
    assert len(inbox) == 1
    assert inbox[0]["item_id"] == resp.json()["item_id"]

    runs = client.get("/audit_runs").json()
    assert any(r["status"] == "needs_review" and r["error"] == review.TOO_VAGUE for r in runs)


def test_done_is_idempotent_and_checks_user(client):
    item = client.post("/capture", json={"text": "Купить бумагу", "user_id": "u_1"}).json()
    task_id = item["item_id"]

    assert client.post(f"/tasks/{task_id}/done", json={"user_id": "u_2"}).status_code == 404
    for _ in range(2):
        resp = client.post(f"/tasks/{task_id}/done", json={"user_id": "u_1"})
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    assert client.get(f"/tasks/{task_id}").json()["status"] == "done"
    assert client.get("/tasks", params={"status": "done"}).json()[0]["id"] == task_id
    assert any(r["action"] == "task_done" and r["status"] == "error" for r in client.get("/audit_runs").json())


def test_ai_structure_strict_schema(client):
    resp = client.post("/ai/structure", json={"text": "Купить кофе", "model": "gpt4"})
    assert resp.status_code == 200
    assert set(resp.json()) == {
        "item_type", "title", "due_date", "priority", "tags", "confidence", "needs_review"
    }
    assert client.fake.calls[-1] == "gpt4"


def test_crud_for_task_and_note(client):
    task_id = client.post("/capture", json={"text": "Купить кофе", "user_id": "u_1"}).json()["item_id"]
    patched = client.patch(
        f"/tasks/{task_id}",
        json={"title": "Купить зерновой кофе", "priority": "high", "needs_review": False},
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Купить зерновой кофе"
    assert patched.json()["priority"] == "high"
    assert client.delete(f"/tasks/{task_id}").status_code == 200
    assert client.get(f"/tasks/{task_id}").status_code == 404

    note_id = client.post("/capture", json={"text": "Идея для поста", "user_id": "u_1"}).json()["item_id"]
    patched_note = client.patch(f"/notes/{note_id}", json={"text": "Идея: сравнить промпты", "tags": ["идея"]})
    assert patched_note.status_code == 200
    assert patched_note.json()["text"] == "Идея: сравнить промпты"
    assert patched_note.json()["tags"] == ["идея"]
    assert client.get("/notes").json()[0]["id"] == note_id
    assert client.delete(f"/notes/{note_id}").status_code == 200
    assert client.get(f"/notes/{note_id}").status_code == 404


def test_validation_and_internal_error_audit(client):
    assert client.post("/capture", json={"text": "", "user_id": "u_1"}).status_code == 422
    assert client.post("/capture", json={"text": "Купить кофе"}).status_code == 422
    assert client.post("/capture", json={"text": "x" * 3000, "user_id": "u_1"}).status_code == 422
    assert client.post("/capture", json={"text": "Купить кофе", "user_id": "u_1", "model": "unknown"}).status_code == 422

    client.fake.error = RuntimeError("DB down")
    assert client.post("/capture", json={"text": "Купить кофе", "user_id": "u_1"}).status_code == 500
    runs = client.get("/audit_runs", params={"status": "error"}).json()
    assert len(runs) == 1
    assert "DB down" in runs[0]["error"]
