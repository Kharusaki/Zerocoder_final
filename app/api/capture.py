from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_processor
from app.core.audit import audit_call
from app.core.processor import TextProcessor
from app.core.schemas import CaptureRequest, CaptureResponse, StructureRequest, StructuredResult
from app.db.database import get_db
from app.db.repository import ItemRepository

router = APIRouter(tags=["capture & AI"])


@router.post(
    "/capture",
    response_model=CaptureResponse,
    summary="Создать задачу или заметку из текста",
)
def capture(
    payload: CaptureRequest,
    db: Session = Depends(get_db),
    processor: TextProcessor = Depends(get_processor),
) -> CaptureResponse:
    with audit_call("capture", payload, db) as rec:
        outcome = processor.process(payload.text, payload.model)
        repo = ItemRepository(db)
        if outcome.result.item_type == "task":
            entity = repo.create_task(outcome.result, payload.user_id, payload.text)
        else:
            entity = repo.create_note(outcome.result, payload.user_id, payload.text)
        if outcome.review_comment:
            repo.update(entity, {"review_comment": outcome.review_comment})
        response = CaptureResponse(
            item_id=entity.id,
            item_type=outcome.result.item_type,
            needs_review=outcome.result.needs_review,
            review_comment=outcome.review_comment,
            due_date=outcome.result.due_date,
        )
        rec.finish(
            db,
            response,
            status="needs_review" if response.needs_review else "ok",
            error=outcome.reason,
        )
        return response


@router.post(
    "/ai/structure",
    response_model=StructuredResult,
    summary="ИИ-структурирование: строгий JSON из 7 полей",
)
def structure(
    payload: StructureRequest,
    db: Session = Depends(get_db),
    processor: TextProcessor = Depends(get_processor),
) -> StructuredResult:
    with audit_call("ai_structure", payload, db) as rec:
        outcome = processor.process(payload.text, payload.model)
        rec.finish(
            db,
            outcome.result,
            status="needs_review" if outcome.result.needs_review else "ok",
            error=outcome.reason,
        )
        return outcome.result
