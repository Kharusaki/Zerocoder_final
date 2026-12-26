"""Аудит каждого запуска: action, input, output, status, error, duration_ms."""

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.database import session_scope
from app.db.models import AuditRun


def to_json(value: Any) -> str:
    if isinstance(value, BaseModel):
        value = value.model_dump()
    return json.dumps(value, ensure_ascii=False, default=str)


class AuditRecorder:
    def __init__(self, action: str, input_data: Any):
        self.action = action
        self.input_data = to_json(input_data)
        self._started = time.perf_counter()

    @property
    def duration_ms(self) -> int:
        return int((time.perf_counter() - self._started) * 1000)

    def finish(
        self,
        session: Session,
        output_data: Any,
        status: str = "ok",
        error: str | None = None,
    ) -> AuditRun:
        run = AuditRun(
            action=self.action,
            input=self.input_data,
            output=to_json(output_data),
            status=status,
            error=error,
            duration_ms=self.duration_ms,
        )
        session.add(run)
        session.commit()
        return run

    def fail(self, error_text: str) -> None:
        """Отдельная сессия: сохраняем аудит даже при сбое основной транзакции."""
        with session_scope() as session:
            session.add(
                AuditRun(
                    action=self.action,
                    input=self.input_data,
                    output="{}",
                    status="error",
                    error=error_text[:2000],
                    duration_ms=self.duration_ms,
                )
            )


@contextmanager
def audit_call(action: str, input_data: Any, session: Session) -> Iterator[AuditRecorder]:
    recorder = AuditRecorder(action, input_data)
    try:
        yield recorder
    except Exception as exc:
        session.rollback()
        if isinstance(exc, HTTPException):
            error_text = f"HTTP_{exc.status_code}: {exc.detail}"
        else:
            error_text = f"{type(exc).__name__}: {exc}"
        recorder.fail(error_text)
        raise
