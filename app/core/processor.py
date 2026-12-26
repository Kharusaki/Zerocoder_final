import re
"""Оркестрация ИИ-обработки: модель → валидация → ручная проверка → безопасный результат."""

from dataclasses import dataclass

from app.core import review
from app.core.ai_client import AIReply, ProxyAIClient
from app.core.schemas import StructuredResult


@dataclass
class ProcessingOutcome:
    result: StructuredResult
    reason: str | None
    model_id: str
    review_comment: str | None = None


class TextProcessor:
    def __init__(self, client: ProxyAIClient | None = None):
        self.client = client or ProxyAIClient()

    def _split_comment(self, text: str, model_key: str | None) -> str | None:
        """Комментарий-расшифровка от модели, как переписать заметку в задачи."""
        try:
            return self.client.suggest_split(text, model_key)
        except Exception:
            # технический сбой подсказки не должен ломать основной разбор
            return review.suggest_split(text) if review.count_action_clauses(text) >= 2 else None

    def _with_source_urls(self, result: StructuredResult, source_text: str) -> StructuredResult:
        fixed = review.preserve_source_urls(source_text, result.title)
        if fixed == result.title:
            return result
        return result.model_copy(update={"title": fixed})

    def process(self, text: str, model_key: str | None = None) -> ProcessingOutcome:
        reply = self.client.structure(text, model_key)
        reason = review.detect_review_reason(text, reply.result, reply.parse_error)
        review_comment: str | None = None

        # Детерминированная страховка: ссылка + явное действие = задача, а не заметка.
        if (
            reply.result is not None
            and reason is None
            and reply.result.item_type == "note"
            and review.count_action_clauses(text) >= 1
            and re.search(r"https?://", text)
        ):
            reply = AIReply(
                result=reply.result.model_copy(update={"item_type": "task"}),
                parse_error=reply.parse_error,
                model_id=reply.model_id,
            )

        # Заметки с несколькими независимыми делами уводим на ручную проверку
        # и предлагаем готовую расшифровку от модели, как разбить текст.
        multi_signal = review.has_multiple_distinct_tasks(text)
        note_multi_signal = (
            reply.result is not None
            and reply.result.item_type == "note"
            and review.count_action_clauses(text) >= 2
        )
        wants_split_hint = (
            reply.result is not None
            and (multi_signal or note_multi_signal or reason == review.MULTIPLE_INTENTS)
            and len(text.strip()) >= 18
        )
        if wants_split_hint:
            review_comment = self._split_comment(text, model_key)
            if review_comment is None and multi_signal:
                review_comment = review.suggest_split(text)
            if reason is None and (multi_signal or (note_multi_signal and review_comment)):
                reason = review.MULTIPLE_TASKS
                result = reply.result.model_copy(
                    update={"needs_review": True, "confidence": "low"}
                )
                return ProcessingOutcome(self._with_source_urls(result, text), reason, reply.model_id, review_comment)

        if reason is None and reply.result is not None:
            due_date, date_error = review.resolve_due_date(text, reply.result.due_date)
            if date_error:
                result = reply.result.model_copy(
                    update={"due_date": None, "needs_review": True, "confidence": "low"}
                )
                return ProcessingOutcome(self._with_source_urls(result, text), date_error, reply.model_id)
            result = reply.result.model_copy(update={"due_date": due_date})
            return ProcessingOutcome(self._with_source_urls(result, text), None, reply.model_id, review_comment)

        if reply.result is None or reason in (
            review.INVALID_JSON,
            review.SCHEMA_MISMATCH,
            review.TOO_VAGUE,
            review.MULTIPLE_INTENTS,
        ):
            result = review.safe_fallback(text)
        else:
            # Низкая уверенность: сохраняем извлечённую суть, но убираем возможные домыслы.
            result = reply.result.model_copy(
                update={
                    "needs_review": True,
                    "confidence": "low",
                    "due_date": None,
                    "priority": "medium",
                }
            )
        return ProcessingOutcome(self._with_source_urls(result, text), reason, reply.model_id, review_comment)
