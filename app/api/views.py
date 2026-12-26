from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.audit import audit_call
from app.core.schemas import AuditRunOut, InboxItemOut
from app.db.database import get_db
from app.db.repository import ItemRepository

router = APIRouter(tags=["views"])


@router.get(
    "/inbox",
    response_model=list[InboxItemOut],
    summary="Входящие: последние 50 элементов (задачи + заметки)",
)
def inbox(
    user_id: str | None = None,
    needs_review: bool | None = None,
    limit: int = 50,
    db: Session = Depends(get_db),
) -> list[InboxItemOut]:
    limit = max(1, min(limit, 50))
    with audit_call("get_inbox", {"user_id": user_id, "needs_review": needs_review, "limit": limit}, db) as rec:
        items = ItemRepository(db).list_inbox(user_id, needs_review, limit)
        rec.finish(db, [item.model_dump() for item in items])
        return items


@router.get(
    "/audit_runs",
    response_model=list[AuditRunOut],
    summary="Журнал: последние 100 запусков",
)
def audit_runs(
    status: str | None = None,
    limit: int = 100,
    db: Session = Depends(get_db),
) -> list[AuditRunOut]:
    limit = max(1, min(limit, 100))
    return ItemRepository(db).list_audit_runs(status, limit)
