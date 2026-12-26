"""Клиент OpenAI-совместимого прокси с переключателем моделей deepseek | gpt4."""

import json
import re
from dataclasses import dataclass

from openai import OpenAI, OpenAIError
from pydantic import ValidationError

from app.core import review
from app.core.config import settings
from app.core.schemas import StructuredResult

SYSTEM_PROMPT = """Ты — сервис структурирования входящего текста в задачи и заметки.
Верни ТОЛЬКО один JSON-объект ровно со следующими 7 полями, без обёрток, комментариев и лишних ключей:
{"item_type": "task"|"note", "title": string, "due_date": string|null, "priority": "low"|"medium"|"high",
 "tags": string[], "confidence": "high"|"medium"|"low", "needs_review": boolean}

Правила:
- task — в тексте есть конкретное действие (сделать, позвонить, купить, отправить, оплатить, создать, прочитать, выписать, изучить и т.п.) и понятная суть;
  title — короткая формулировка действия, без выдуманных деталей. Если есть ссылка И при этом есть действие с ней (прочитать/выписать/изучить/открыть) — это task, а не note.
- note — информация, идея, наблюдение, ссылка или мысль без конкретного действия.
- due_date — ISO-дата «ГГГГ-ММ-ДД», только если в тексте есть явная календарная дата; для относительных слов
  («сегодня», «завтра», «послезавтра») ставь null — сервис вычислит дату сам. При любой неопределённости ставь null,
  не выдумывай дату.
- priority — "high" только при явной срочности/критичности («срочно», «иначе сайт ляжет»), иначе "medium";
  "low" для заметок без срока. Не завышай приоритет без оснований.
- tags — до 5 коротких тег-слов на русском.
- confidence — "high" при ясной одной задаче/заметке, "medium" при лёгкой неоднозначности, "low" если смысл
  слишком общий, противоречивый или в тексте несколько независимых намерений.
- needs_review — true, если confidence="low", текст слишком общий/противоречивый, в нём несколько намерений
  или ты не смог уверенно структурировать. В остальных случаях false.
- Никогда не выдумывай факты, даты, имена и приоритеты. Если не уверен — понижай confidence и ставь needs_review=true.
"""


SPLIT_PROMPT = """Ты помогаешь разобрать текст на отдельные задачи для ручной проверки.
Если в тексте перечислены ДВА ИЛИ БОЛЕЕ независимых дела (например, several бытовых/рабочих поручений: помыть плиту, постирать занавески, разобрать шкаф),
перепиши каждое одной короткой формулировкой задачи с заглавной буквы, по одной на строку, начинающейся с "- ".
НЕ разбивай шаги одной цели: «Созвон: подготовить вопросы и отправить повестку» или «Прочитать статью и выписать тезисы» — это ОДНА задача.
Если в тексте одно дело, идея/наблюдение/ссылка без нескольких независимых задач или нет действий — верни ровно пустую строку.
Не выдумывай действия, которых нет в тексте, не добавляй пояснений и вводных фраз."""


@dataclass
class AIReply:
    result: StructuredResult | None
    parse_error: str | None
    model_id: str


class ProxyAIClient:
    def __init__(self, base_url: str | None = None, api_key: str | None = None):
        self.base_url = base_url or settings.openai_base_url
        self.api_key = api_key or settings.proxy_api_key
        self._client = OpenAI(base_url=self.base_url, api_key=self.api_key, timeout=30.0)

    def structure(self, text: str, model_key: str | None = None) -> AIReply:
        model_id = settings.model_id(model_key)
        response = self._client.chat.completions.create(
            model=model_id,
            temperature=0.2,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
        )
        raw = response.choices[0].message.content or ""
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return AIReply(None, review.INVALID_JSON, model_id)
        if not isinstance(payload, dict):
            return AIReply(None, review.SCHEMA_MISMATCH, model_id)
        try:
            return AIReply(StructuredResult.model_validate(payload), None, model_id)
        except ValidationError:
            return AIReply(None, review.SCHEMA_MISMATCH, model_id)

    def suggest_split(self, text: str, model_key: str | None = None) -> str | None:
        """Подсказка модели: как примерно переписать заметку в несколько задач."""
        model_id = settings.model_id(model_key)
        response = self._client.chat.completions.create(
            model=model_id,
            temperature=0.2,
            max_tokens=300,
            messages=[
                {"role": "system", "content": SPLIT_PROMPT},
                {"role": "user", "content": text},
            ],
        )
        raw = (response.choices[0].message.content or "").strip()
        lines = []
        for line in raw.splitlines():
            item = line.strip().lstrip("-*• ").strip()
            item = re.sub(r"^\d+[.)]\s*", "", item).strip()
            if item:
                lines.append(item)
        if len(lines) < 2:
            return None
        return "Похоже на несколько задач. Можно переписать и создать отдельно:\n" + "\n".join(
            f"- {item}" for item in lines[:6]
        )

    @staticmethod
    def is_transport_error(exc: Exception) -> bool:
        return isinstance(exc, OpenAIError)
