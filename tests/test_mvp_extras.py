"""Тесты расширений МВП: заметки, ручная категоризация, разбиение, подсказка разбора."""

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_processor
from app.core import review
from app.core.processor import ProcessingOutcome
from app.db.database import Base, get_db
from app.main import app


class HintProcessor:
    """Фейк: для заметки с несколькими делами возвращает подсказку модели."""

    def process(self, text: str, model_key: str | None = None) -> ProcessingOutcome:
        if "купить и оплатить" in text.lower():
            result = review.safe_fallback(text).model_copy(
                update={"title": text, "needs_review": True, "confidence": "low"}
            )
            comment = "Похоже на несколько задач. Можно переписать и создать отдельно:\n- Купить продукты\n- Оплатить хостинг"
            return ProcessingOutcome(result, review.MULTIPLE_TASKS, "fake", comment)
        result = review.safe_fallback(text).model_copy(update={"title": text})
        return ProcessingOutcome(result, None, "fake")


def make_client(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'extras.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr("app.db.database.SessionLocal", session_factory)
    app.dependency_overrides[get_db] = lambda: session_factory()
    app.dependency_overrides[get_processor] = lambda: HintProcessor()
    client = TestClient(app)
    return client, engine


def test_capture_note_with_model_split_hint(tmp_path, monkeypatch):
    client, engine = make_client(tmp_path, monkeypatch)
    try:
        resp = client.post("/capture", json={"text": "Купить и оплатить", "user_id": "u_1"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["item_type"] == "note"
        assert body["needs_review"] is True
        assert "- Купить продукты" in body["review_comment"]
        note = client.get(f"/notes/{body['item_id']}").json()
        assert note["review_comment"] == body["review_comment"]

        in_review = client.get("/notes", params={"user_id": "u_1", "needs_review": "true"}).json()
        assert [n["id"] for n in in_review] == [body["item_id"]]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_convert_and_split_needs_review_item(tmp_path, monkeypatch):
    client, engine = make_client(tmp_path, monkeypatch)
    try:
        note_id = client.post("/capture", json={"text": "Купить и оплатить", "user_id": "u_1"}).json()["item_id"]

        # разбиение заметки на несколько задач
        split = client.post(
            f"/notes/{note_id}/split-to-tasks",
            json={"tasks": [{"title": "Купить продукты"}, {"title": "Оплатить хостинг", "due_date": "2026-12-30"}]},
        )
        assert split.status_code == 200
        assert len(split.json()) == 2
        assert client.get(f"/notes/{note_id}").status_code == 404
        assert len(client.get("/tasks", params={"user_id": "u_1"}).json()) == 2

        # обратная конвертация: задача -> заметка
        task_id = split.json()[0]["id"]
        back = client.post(f"/tasks/{task_id}/convert-to-note", json={"title": "Уточнённая заметка"})
        assert back.status_code == 200
        assert back.json()["text"] == "Уточнённая заметка"
        assert client.get(f"/tasks/{task_id}").status_code == 404

        # заметка -> одна задача с уточнённой формулировкой
        forward = client.post(
            f"/notes/{back.json()['id']}/convert-to-task",
            json={"title": "Купить продукты до утра", "priority": "high", "needs_review": False},
        )
        assert forward.status_code == 200
        assert forward.json()["title"] == "Купить продукты до утра"
        assert forward.json()["priority"] == "high"
        assert forward.json()["needs_review"] is False
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_manual_task_creation(tmp_path, monkeypatch):
    client, engine = make_client(tmp_path, monkeypatch)
    try:
        resp = client.post("/tasks", json={"user_id": "u_1", "title": "Позвонить врачу"})
        assert resp.status_code == 200
        assert resp.json()["status"] == "open"
        assert resp.json()["due_date"] is None
        assert client.get("/tasks", params={"user_id": "u_1"}).json()[0]["title"] == "Позвонить врачу"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_multi_distinct_tasks_detection_and_split_task(tmp_path, monkeypatch):
    noisy = (
        "тяжелый день. Надо много сделать: помыть плиту, "
        "постирать занавески и разобрать вещи в шкафу к новому году"
    )
    assert review.has_multiple_distinct_tasks(noisy) is True
    assert review.count_action_clauses(noisy) == 3
    bullets = [line.lstrip("- ") for line in (review.suggest_split(noisy) or "").splitlines() if line.startswith("- ")]
    assert bullets == [
        "Помыть плиту",
        "Постирать занавески",
        "Разобрать вещи в шкафу к новому году",
    ]
    # шаги одной цели не считаются несколькими независимыми делами
    assert review.has_multiple_distinct_tasks("Созвон с Сергеем: подготовить 3 вопроса и отправить ему повестку.") is False
    assert review.has_multiple_distinct_tasks("Купить кофе и бумагу для принтера.") is False

    client, engine = make_client(tmp_path, monkeypatch)
    try:
        task_id = client.post("/tasks", json={"user_id": "u_1", "title": noisy}).json()["id"]
        split = client.post(
            f"/tasks/{task_id}/split-to-tasks",
            json={"tasks": [{"title": title} for title in bullets]},
        )
        assert split.status_code == 200
        assert [t["title"] for t in split.json()] == bullets
        assert client.get(f"/tasks/{task_id}").status_code == 404
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
