from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.audit import audit_call
from app.core.schemas import ConvertRequest, DoneRequest, NoteOut, SplitNoteRequest, TaskCreateRequest, TaskOut, TaskUpdateRequest
from app.db.database import get_db
from app.db.repository import ItemRepository, dump_tags, load_tags, note_to_dto, task_to_dto

router = APIRouter(tags=["tasks"])




@router.post("/tasks", response_model=TaskOut, summary="Создать задачу вручную (без ИИ)")
def create_task(payload: TaskCreateRequest, db: Session = Depends(get_db)) -> TaskOut:
    import json, uuid
    from app.db.models import Task
    with audit_call("create_task_manual", payload, db) as rec:
        task = Task(
            id=str(uuid.uuid4()),
            user_id=payload.user_id,
            title=payload.title,
            due_date=payload.due_date,
            priority=payload.priority,
            status="open",
            tags_json=dump_tags(payload.tags),
            needs_review=payload.needs_review,
            source_text=payload.source_text or payload.title,
            confidence=None,
            review_comment=payload.review_comment,
        )
        db.add(task)
        db.flush()
        response = task_to_dto(task)
        rec.finish(db, response)
        return response
@router.get("/tasks", response_model=list[TaskOut], summary="Витрина задач")
def list_tasks(
    user_id: str | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
) -> list[TaskOut]:
    params = {"user_id": user_id, "status": status}
    with audit_call("get_tasks", params, db) as rec:
        items = [task_to_dto(t) for t in ItemRepository(db).list_tasks(user_id, status)]
        rec.finish(db, [item.model_dump() for item in items])
        return items


@router.get("/tasks/{task_id}", response_model=TaskOut, summary="Карточка задачи")
def get_task(task_id: str, db: Session = Depends(get_db)) -> TaskOut:
    with audit_call("get_task", {"task_id": task_id}, db) as rec:
        task = ItemRepository(db).get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Задача не найдена")
        response = task_to_dto(task)
        rec.finish(db, response)
        return response


@router.post("/tasks/{task_id}/done", summary="Отметить задачу выполненной (идемпотентно)")
def mark_done(
    task_id: str,
    payload: DoneRequest,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    with audit_call("task_done", {"task_id": task_id, **payload.model_dump()}, db) as rec:
        task = ItemRepository(db).get_task(task_id)
        if task is None or task.user_id != payload.user_id:
            raise HTTPException(status_code=404, detail="Задача не найдена для этого пользователя")
        if task.status != "done":
            ItemRepository(db).update(task, {"status": "done"})
        response = {"status": "ok"}
        rec.finish(db, response)
        return response


@router.patch("/tasks/{task_id}", response_model=TaskOut, summary="Ручная правка/подтверждение задачи")
def update_task(
    task_id: str,
    payload: TaskUpdateRequest,
    db: Session = Depends(get_db),
) -> TaskOut:
    changes = payload.model_dump(exclude_unset=True)
    with audit_call("update_task", {"task_id": task_id, **changes}, db) as rec:
        if not changes:
            raise HTTPException(status_code=422, detail="Не передано ни одного поля для обновления")
        repo = ItemRepository(db)
        task = repo.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Задача не найдена")
        if "tags" in changes:
            changes["tags_json"] = dump_tags(changes.pop("tags"))
        repo.update(task, changes)
        response = task_to_dto(task)
        rec.finish(db, response)
        return response


@router.delete("/tasks/{task_id}", summary="Удалить задачу")
def delete_task(task_id: str, db: Session = Depends(get_db)) -> dict[str, str]:
    with audit_call("delete_task", {"task_id": task_id}, db) as rec:
        repo = ItemRepository(db)
        task = repo.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Задача не найдена")
        repo.delete(task)
        response = {"status": "ok"}
        rec.finish(db, response)
        return response


@router.post("/tasks/{task_id}/convert-to-note", response_model=NoteOut, summary="Ручная категоризация: задача -> заметка")
def convert_task_to_note(
    task_id: str,
    payload: ConvertRequest,
    db: Session = Depends(get_db),
) -> NoteOut:
    import json
    import uuid

    with audit_call("convert_task_to_note", {"task_id": task_id, **payload.model_dump()}, db) as rec:
        repo = ItemRepository(db)
        task = repo.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Задача не найдена")
        text = (payload.title or task.title).strip()
        if not text:
            raise HTTPException(status_code=422, detail="Нужен текст заметки")
        from app.db.models import Note
        note = Note(
            id=str(uuid.uuid4()),
            user_id=task.user_id,
            text=text,
            tags_json=dump_tags(payload.tags if payload.tags is not None else json.loads(task.tags_json)),
            needs_review=payload.needs_review,
            source_text=task.source_text or task.title,
            confidence=task.confidence,
            review_comment=payload.review_comment if payload.review_comment is not None else task.review_comment,
        )
        db.add(note)
        db.delete(task)
        db.flush()
        response = note_to_dto(note)
        rec.finish(db, response)
        return response


@router.post("/tasks/{task_id}/split-to-tasks", response_model=list[TaskOut], summary="Разбить задачу на несколько задач")
def split_task_to_tasks(
    task_id: str,
    payload: SplitNoteRequest,
    db: Session = Depends(get_db),
) -> list[TaskOut]:
    import uuid
    from app.db.models import Task

    with audit_call("split_task_to_tasks", {"task_id": task_id, **payload.model_dump()}, db) as rec:
        repo = ItemRepository(db)
        task = repo.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Задача не найдена")
        created: list[TaskOut] = []
        for entry in payload.tasks:
            new_task = Task(
                id=str(uuid.uuid4()),
                user_id=task.user_id,
                title=entry.title,
                due_date=entry.due_date,
                priority=entry.priority,
                status="open",
                tags_json=dump_tags(entry.tags if entry.tags is not None else load_tags(task.tags_json)),
                needs_review=False,
                source_text=task.source_text or task.title,
                confidence=task.confidence,
                review_comment=None,
            )
            db.add(new_task)
            db.flush()
            created.append(task_to_dto(new_task))
        db.delete(task)
        db.flush()
        rec.finish(db, [item.model_dump() for item in created])
        return created
