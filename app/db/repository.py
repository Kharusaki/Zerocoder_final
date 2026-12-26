import json
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.schemas import (
    AuditRunOut,
    InboxItemOut,
    NoteOut,
    StructuredResult,
    TaskOut,
)
from app.db.models import AuditRun, Note, Task


def dump_tags(tags: list[str]) -> str:
    return json.dumps(tags, ensure_ascii=False)


def load_tags(raw: str) -> list[str]:
    try:
        value = json.loads(raw)
        return value if isinstance(value, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def task_to_dto(task: Task) -> TaskOut:
    return TaskOut(
        id=task.id,
        created_at=task.created_at,
        user_id=task.user_id,
        title=task.title,
        due_date=task.due_date,
        priority=task.priority,
        status=task.status,
        tags=load_tags(task.tags_json),
        needs_review=task.needs_review,
        source_text=task.source_text,
        confidence=task.confidence,
        review_comment=task.review_comment,
    )


def note_to_dto(note: Note) -> NoteOut:
    return NoteOut(
        id=note.id,
        created_at=note.created_at,
        user_id=note.user_id,
        text=note.text,
        tags=load_tags(note.tags_json),
        needs_review=note.needs_review,
        source_text=note.source_text,
        confidence=note.confidence,
        review_comment=note.review_comment,
    )


def audit_to_dto(run: AuditRun) -> AuditRunOut:
    return AuditRunOut(
        id=run.id,
        created_at=run.created_at,
        action=run.action,
        input=run.input,
        output=run.output,
        status=run.status,
        error=run.error,
        duration_ms=run.duration_ms,
    )


class ItemRepository:
    """Работа с доменными таблицами tasks, notes и журналом audit_runs."""

    def __init__(self, session: Session):
        self.session = session

    def create_task(self, result: StructuredResult, user_id: str, source_text: str) -> Task:
        task = Task(
            id=str(uuid4()),
            user_id=user_id,
            title=result.title,
            due_date=result.due_date,
            priority=result.priority,
            status="open",
            tags_json=dump_tags(result.tags),
            needs_review=result.needs_review,
            source_text=source_text,
            confidence=result.confidence,
            review_comment=getattr(result, "review_comment", None),
        )
        self.session.add(task)
        self.session.flush()
        return task

    def create_note(self, result: StructuredResult, user_id: str, source_text: str) -> Note:
        note = Note(
            id=str(uuid4()),
            user_id=user_id,
            text=result.title,
            tags_json=dump_tags(result.tags),
            needs_review=result.needs_review,
            source_text=source_text,
            confidence=result.confidence,
            review_comment=getattr(result, "review_comment", None),
        )
        self.session.add(note)
        self.session.flush()
        return note

    def get_task(self, task_id: str) -> Task | None:
        return self.session.get(Task, task_id)

    def get_note(self, note_id: str) -> Note | None:
        return self.session.get(Note, note_id)

    def list_tasks(self, user_id: str | None = None, status: str | None = None) -> list[Task]:
        stmt = select(Task).order_by(Task.created_at.desc())
        if user_id:
            stmt = stmt.where(Task.user_id == user_id)
        if status:
            stmt = stmt.where(Task.status == status)
        return list(self.session.scalars(stmt))

    def list_notes(self, user_id: str | None = None) -> list[Note]:
        stmt = select(Note).order_by(Note.created_at.desc())
        if user_id:
            stmt = stmt.where(Note.user_id == user_id)
        return list(self.session.scalars(stmt))

    def update(self, entity: Task | Note, changes: dict[str, object]) -> None:
        for key, value in changes.items():
            setattr(entity, key, value)
        self.session.flush()

    def delete(self, entity: Task | Note) -> None:
        self.session.delete(entity)
        self.session.flush()

    def list_inbox(
        self,
        user_id: str | None = None,
        needs_review: bool | None = None,
        limit: int = 50,
    ) -> list[InboxItemOut]:
        task_stmt = select(Task).order_by(Task.created_at.desc())
        note_stmt = select(Note).order_by(Note.created_at.desc())
        if user_id:
            task_stmt = task_stmt.where(Task.user_id == user_id)
            note_stmt = note_stmt.where(Note.user_id == user_id)
        if needs_review is not None:
            task_stmt = task_stmt.where(Task.needs_review.is_(needs_review))
            note_stmt = note_stmt.where(Note.needs_review.is_(needs_review))

        items: list[InboxItemOut] = []
        for task in self.session.scalars(task_stmt):
            items.append(
                InboxItemOut(
                    item_id=task.id,
                    item_type="task",
                    created_at=task.created_at,
                    user_id=task.user_id,
                    title=task.title,
                    due_date=task.due_date,
                    priority=task.priority,
                    status=task.status,
                    tags=load_tags(task.tags_json),
                    needs_review=task.needs_review,
                    source_text=task.source_text,
                    confidence=task.confidence,
                    review_comment=task.review_comment,
                )
            )
        for note in self.session.scalars(note_stmt):
            items.append(
                InboxItemOut(
                    item_id=note.id,
                    item_type="note",
                    created_at=note.created_at,
                    user_id=note.user_id,
                    title=note.text,
                    tags=load_tags(note.tags_json),
                    needs_review=note.needs_review,
                    source_text=note.source_text,
                    confidence=note.confidence,
                    review_comment=note.review_comment,
                )
            )
        items.sort(key=lambda item: item.created_at, reverse=True)
        return items[:limit]

    def list_audit_runs(self, status: str | None = None, limit: int = 100) -> list[AuditRunOut]:
        stmt = select(AuditRun).order_by(AuditRun.id.desc()).limit(limit)
        if status:
            stmt = stmt.where(AuditRun.status == status)
        return [audit_to_dto(run) for run in self.session.scalars(stmt)]
