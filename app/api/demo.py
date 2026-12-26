import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_processor
from app.core.audit import audit_call
from app.core.processor import TextProcessor
from app.core.schemas import CaptureResponse
from app.db.database import get_db
from app.db.repository import ItemRepository

router = APIRouter(tags=["demo"])

DEMO_FILE = Path(__file__).resolve().parents[2] / "tests_data" / "auditor_day.jsonl"


class DemoRunRequest(BaseModel):
    model: str | None = Field(default=None, description="deepseek | gpt4 | пусто = по умолчанию")
    user_id: str = Field(default="user_test", min_length=1, max_length=100)


class DemoRunItem(BaseModel):
    index: int
    text: str
    result: CaptureResponse


class DemoRunResponse(BaseModel):
    user_id: str
    total: int
    needs_review: int
    items: list[DemoRunItem]


@router.post(
    "/demo/auditor-day",
    response_model=DemoRunResponse,
    summary="Тестовый прогон: 10 входов 'день финансового аудитора'",
)
def run_auditor_day_demo(
    payload: DemoRunRequest,
    db: Session = Depends(get_db),
    processor: TextProcessor = Depends(get_processor),
) -> DemoRunResponse:
    if not DEMO_FILE.exists():
        raise HTTPException(status_code=404, detail=f"Файл не найден: {DEMO_FILE.name}")

    inputs: list[str] = []
    for line in DEMO_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        inputs.append(obj["text"])

    with audit_call("demo_auditor_day", {"count": len(inputs), "user_id": payload.user_id, "model": payload.model}, db) as rec:
        items: list[DemoRunItem] = []
        for i, text in enumerate(inputs, start=1):
            with audit_call("capture", {"text": text, "user_id": payload.user_id, "model": payload.model, "source": "demo_auditor_day"}, db) as item_rec:
                outcome = processor.process(text, payload.model)
                repo = ItemRepository(db)
                if outcome.result.item_type == "task":
                    entity = repo.create_task(outcome.result, payload.user_id, text)
                else:
                    entity = repo.create_note(outcome.result, payload.user_id, text)
                if outcome.review_comment:
                    repo.update(entity, {"review_comment": outcome.review_comment})
                response = CaptureResponse(
                    item_id=entity.id,
                    item_type=outcome.result.item_type,
                    needs_review=outcome.result.needs_review,
                    review_comment=outcome.review_comment,
                    due_date=outcome.result.due_date,
                )
                item_rec.finish(
                    db,
                    response,
                    status="needs_review" if response.needs_review else "ok",
                    error=outcome.reason,
                )
            items.append(DemoRunItem(index=i, text=text, result=response))

        needs_review = sum(1 for it in items if it.result.needs_review)
        out = DemoRunResponse(user_id=payload.user_id, total=len(items), needs_review=needs_review, items=items)
        rec.finish(db, out.model_dump(), status="ok")
        return out
