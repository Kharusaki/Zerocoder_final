from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import MODEL_MAP, settings

ModelKey = Literal["deepseek", "gpt4"]
Priority = Literal["low", "medium", "high"]
Confidence = Literal["high", "medium", "low"]
ItemType = Literal["task", "note"]
AuditStatus = Literal["ok", "needs_review", "error"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StructuredResult(StrictModel):
    """Строгий JSON ИИ-операции: ровно 7 полей по ТЗ, без обёртки."""

    item_type: ItemType
    title: str
    due_date: str | None = None
    priority: Priority
    tags: list[str]
    confidence: Confidence
    needs_review: bool


class CaptureRequest(StrictModel):
    text: str = Field(min_length=1, max_length=settings.max_text_length)
    user_id: str = Field(min_length=1, max_length=64)
    model: ModelKey | None = None

    @field_validator("text", "user_id")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("поле не может быть пустым")
        return value.strip()


class CaptureResponse(StrictModel):
    status: Literal["ok"] = "ok"
    item_id: str
    item_type: ItemType
    needs_review: bool
    review_comment: str | None = None
    due_date: str | None = None


class StructureRequest(StrictModel):
    text: str = Field(min_length=1, max_length=settings.max_text_length)
    model: ModelKey | None = None

    @field_validator("text")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text не может быть пустым")
        return value.strip()


class DoneRequest(StrictModel):
    user_id: str = Field(min_length=1, max_length=64)


class TaskCreateRequest(StrictModel):
    user_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=500)
    due_date: str | None = None
    priority: Priority = "medium"
    tags: list[str] = Field(default_factory=list)
    needs_review: bool = False
    source_text: str | None = None
    review_comment: str | None = None

    @field_validator("title", "user_id")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("поле не может быть пустым")
        return value.strip()


class TaskUpdateRequest(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    priority: Priority | None = None
    due_date: str | None = None
    tags: list[str] | None = None
    status: Literal["open", "done"] | None = None
    needs_review: bool | None = None
    review_comment: str | None = None

    @field_validator("title")
    @classmethod
    def not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("title не может быть пустым")
        return value.strip() if value is not None else None


class NoteUpdateRequest(StrictModel):
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    tags: list[str] | None = None
    needs_review: bool | None = None
    review_comment: str | None = None

    @field_validator("text")
    @classmethod
    def not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("text не может быть пустым")
        return value.strip() if value is not None else None


class TaskOut(BaseModel):
    id: str
    created_at: str
    user_id: str
    title: str
    due_date: str | None
    priority: str
    status: str
    tags: list[str]
    needs_review: bool
    source_text: str
    confidence: str | None
    review_comment: str | None = None


class NoteOut(BaseModel):
    id: str
    created_at: str
    user_id: str
    text: str
    tags: list[str]
    needs_review: bool
    source_text: str
    confidence: str | None
    review_comment: str | None = None


class InboxItemOut(BaseModel):
    item_id: str
    item_type: ItemType
    created_at: str
    user_id: str
    title: str
    due_date: str | None = None
    priority: str | None = None
    status: str | None = None
    tags: list[str]
    needs_review: bool
    source_text: str
    confidence: str | None
    review_comment: str | None = None


class AuditRunOut(BaseModel):
    id: int
    created_at: str
    action: str
    input: str
    output: str
    status: str
    error: str | None
    duration_ms: int



class ConvertRequest(StrictModel):
    """Ручная категоризация элемента, требующего проверки."""
    title: str | None = Field(default=None, min_length=1, max_length=500)
    priority: Priority | None = None
    due_date: str | None = None
    tags: list[str] | None = None
    needs_review: bool = False
    review_comment: str | None = None

    @field_validator("title")
    @classmethod
    def not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("title не может быть пустым")
        return value.strip() if value is not None else None


class SplitTaskInput(StrictModel):
    title: str = Field(min_length=1, max_length=500)
    priority: Priority = "medium"
    due_date: str | None = None
    tags: list[str] = Field(default_factory=list)

    @field_validator("title")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("заголовок не может быть пустым")
        return value.strip()


class SplitNoteRequest(StrictModel):
    """Разбиение заметки на несколько задач (ручная категоризация)."""
    tasks: list[SplitTaskInput] = Field(min_length=1, max_length=10)


class ModelsOut(BaseModel):
    default: str
    available: list[str]
    mapping: dict[str, str] = MODEL_MAP
