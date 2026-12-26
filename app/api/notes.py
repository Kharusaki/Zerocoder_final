from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.audit import audit_call
from app.core.schemas import ConvertRequest, NoteOut, NoteUpdateRequest, SplitNoteRequest, TaskOut
from app.db.database import get_db
from app.db.repository import ItemRepository, dump_tags, load_tags, note_to_dto, task_to_dto

router = APIRouter(tags=["notes"])


@router.get("/notes", response_model=list[NoteOut], summary="Витрина заметок")
def list_notes(
    user_id: str | None = None,
    needs_review: bool | None = None,
    db: Session = Depends(get_db),
) -> list[NoteOut]:
    with audit_call("get_notes", {"user_id": user_id, "needs_review": needs_review}, db) as rec:
        items = ItemRepository(db).list_notes(user_id)
        if needs_review is not None:
            items = [n for n in items if n.needs_review is needs_review]
        result = [note_to_dto(n) for n in items]
        rec.finish(db, [item.model_dump() for item in result])
        return result


@router.get("/notes/{note_id}", response_model=NoteOut, summary="Карточка заметки")
def get_note(note_id: str, db: Session = Depends(get_db)) -> NoteOut:
    with audit_call("get_note", {"note_id": note_id}, db) as rec:
        note = ItemRepository(db).get_note(note_id)
        if note is None:
            raise HTTPException(status_code=404, detail="Заметка не найдена")
        response = note_to_dto(note)
        rec.finish(db, response)
        return response


@router.patch("/notes/{note_id}", response_model=NoteOut, summary="Ручная правка/подтверждение заметки")
def update_note(
    note_id: str,
    payload: NoteUpdateRequest,
    db: Session = Depends(get_db),
) -> NoteOut:
    changes = payload.model_dump(exclude_unset=True)
    with audit_call("update_note", {"note_id": note_id, **changes}, db) as rec:
        if not changes:
            raise HTTPException(status_code=422, detail="Не передано ни одного поля для обновления")
        repo = ItemRepository(db)
        note = repo.get_note(note_id)
        if note is None:
            raise HTTPException(status_code=404, detail="Заметка не найдена")
        if "tags" in changes:
            changes["tags_json"] = dump_tags(changes.pop("tags"))
        repo.update(note, changes)
        response = note_to_dto(note)
        rec.finish(db, response)
        return response


@router.delete("/notes/{note_id}", summary="Удалить заметку")
def delete_note(note_id: str, db: Session = Depends(get_db)) -> dict[str, str]:
    with audit_call("delete_note", {"note_id": note_id}, db) as rec:
        repo = ItemRepository(db)
        note = repo.get_note(note_id)
        if note is None:
            raise HTTPException(status_code=404, detail="Заметка не найдена")
        repo.delete(note)
        response = {"status": "ok"}
        rec.finish(db, response)
        return response


@router.post("/notes/{note_id}/convert-to-task", response_model=TaskOut, summary="Ручная категоризация: заметка -> задача")
def convert_note_to_task(
    note_id: str,
    payload: ConvertRequest,
    db: Session = Depends(get_db),
) -> TaskOut:
    import json
    import uuid

    with audit_call("convert_note_to_task", {"note_id": note_id, **payload.model_dump()}, db) as rec:
        repo = ItemRepository(db)
        note = repo.get_note(note_id)
        if note is None:
            raise HTTPException(status_code=404, detail="Заметка не найдена")
        title = (payload.title or note.text).strip()
        if not title:
            raise HTTPException(status_code=422, detail="Нужен заголовок задачи")
        from app.db.models import Task
        task = Task(
            id=str(uuid.uuid4()),
            user_id=note.user_id,
            title=title,
            due_date=payload.due_date,
            priority=payload.priority or "medium",
            status="open",
            tags_json=dump_tags(payload.tags if payload.tags is not None else load_tags(note.tags_json)),
            needs_review=payload.needs_review,
            source_text=note.source_text or note.text,
            confidence=note.confidence,
            review_comment=payload.review_comment if payload.review_comment is not None else note.review_comment,
        )
        db.add(task)
        db.delete(note)
        db.flush()
        response = task_to_dto(task)
        rec.finish(db, response)
        return response


@router.post("/notes/{note_id}/split-to-tasks", response_model=list[TaskOut], summary="Разбить заметку на несколько задач")
def split_note_to_tasks(
    note_id: str,
    payload: SplitNoteRequest,
    db: Session = Depends(get_db),
) -> list[TaskOut]:
    import uuid
    from app.db.models import Task

    with audit_call("split_note_to_tasks", {"note_id": note_id, **payload.model_dump()}, db) as rec:
        repo = ItemRepository(db)
        note = repo.get_note(note_id)
        if note is None:
            raise HTTPException(status_code=404, detail="Заметка не найдена")
        created: list[TaskOut] = []
        for entry in payload.tasks:
            task = Task(
                id=str(uuid.uuid4()),
                user_id=note.user_id,
                title=entry.title,
                due_date=entry.due_date,
                priority=entry.priority,
                status="open",
                tags_json=dump_tags(entry.tags if entry.tags is not None else load_tags(note.tags_json)),
                needs_review=False,
                source_text=note.source_text or note.text,
                confidence=note.confidence,
                review_comment=None,
            )
            db.add(task)
            db.flush()
            created.append(task_to_dto(task))
        db.delete(note)
        db.flush()
        rec.finish(db, [item.model_dump() for item in created])
        return created
