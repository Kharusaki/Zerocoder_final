"""Детерминированные проверки: страховка от «уверенной чепухи» и невалидного JSON."""

import re
from datetime import date, timedelta

from app.core.schemas import StructuredResult

LOW_CONFIDENCE = "LOW_CONFIDENCE"
INVALID_JSON = "INVALID_JSON"
SCHEMA_MISMATCH = "SCHEMA_MISMATCH"
TOO_VAGUE = "TOO_VAGUE"
MULTIPLE_INTENTS = "MULTIPLE_INTENTS"
MULTIPLE_TASKS = "MULTIPLE_TASKS"
UNCERTAIN_DATE = "UNCERTAIN_DATE"

_RELATIVE_DATES = (
    (re.compile(r"послезавтра", re.IGNORECASE), 2),
    (re.compile(r"завтра", re.IGNORECASE), 1),
    (re.compile(r"сегодня", re.IGNORECASE), 0),
)

_VAGUE_PATTERNS = (
    r"сделай\s+важное",
    r"разберись",
    r"потом\s+разберусь",
    r"что[- ]нибудь",
    r"надо\s+что[- ]то",
)
_MULTIPLE_INTENT_MARKERS = (
    r"ещё\s+придумал",
    r"и\s+ещё",
    r"а\s+также",
    r"ещё\s+один",
)
_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")


def preserve_source_urls(source_text: str, title: str) -> str:
    """Сохраняет URL из исходного текста, если модель убрала их из заголовка/текста."""
    urls = []
    for u in _URL_RE.findall(source_text or ""):
        clean = u.rstrip("),.;:!?]")
        if clean and clean not in urls:
            urls.append(clean)
    missing = [u for u in urls if u.lower() not in (title or "").lower()]
    if not missing:
        return title
    suffix = " ".join(missing)
    base = (title or "").rstrip()
    sep = " " if base.endswith(("-", "—", ":")) else " — "
    return f"{base}{sep}{suffix}"


_ACTION_RE = re.compile(
    r"надо|нужно|сделать|отправить|позвонить|купить|оплатить|подготовить|"
    r"написать|создать|выписать|прочитать|разобраться|"
    r"помыть|постирать|перестирать|погладить|разобрать|убрать|приготовить|сварить|вынести|"
    r"забрать|записаться|проверить|починить|снять|повесить|заменить|"
    r"переслать|согласовать|подписать|уточнить|установить|скачать|"
    r"сравнить|записать|выбрать|посмотреть|изучить|собрать|почитать|"
    r"пропылесосить|протереть|вымыть|полить|покормить|заказать|опубликовать",
    re.IGNORECASE,
)
_MULTI_TASK_MARKER_RE = re.compile(
    r"много\s+(?:сделать|дел)|список\s+дел|надо\s+сделать",
    re.IGNORECASE,
)
_IDEA_RE = re.compile(r"идея|идею|придумал", re.IGNORECASE)
_REFERENCE_RE = re.compile(r"ссылка|ссылку|https?://", re.IGNORECASE)


def detect_review_reason(
    text: str,
    result: StructuredResult | None,
    parse_error: str | None,
) -> str | None:
    """Возвращает код причины ручной проверки или None, если проверка не нужна."""
    if parse_error in (INVALID_JSON, SCHEMA_MISMATCH):
        return parse_error
    if is_too_vague(text):
        return TOO_VAGUE
    if has_multiple_intents(text):
        return MULTIPLE_INTENTS
    if result is not None and (result.confidence == "low" or result.needs_review):
        return LOW_CONFIDENCE
    return None


def is_too_vague(text: str) -> bool:
    normalized = text.strip()
    if len(normalized) < 12:
        return True
    return any(re.search(pattern, normalized, re.IGNORECASE) for pattern in _VAGUE_PATTERNS)


def has_multiple_intents(text: str) -> bool:
    """Стратегия B: несколько независимых намерений в одном тексте → одна эскалация."""
    if not any(re.search(marker, text, re.IGNORECASE) for marker in _MULTIPLE_INTENT_MARKERS):
        return False
    categories = sum(
        bool(pattern.search(text))
        for pattern in (_ACTION_RE, _IDEA_RE, _REFERENCE_RE)
    )
    return categories >= 2


def has_multiple_distinct_tasks(text: str) -> bool:
    """Несколько независимых дел в одном тексте (не шаги одной цели)."""
    clauses = count_action_clauses(text)
    if clauses >= 3:
        return True
    return clauses >= 2 and bool(_MULTI_TASK_MARKER_RE.search(text))


def count_action_clauses(text: str) -> int:
    """Грубая эвристика: сколько отдельных действий похоже в одном тексте."""
    parts = re.split(r"[\n;]+|,\s*(?:и|а|ещё|еще|также|потом)?\s*|\s+и\s+|\s+а\s+", text.strip(), flags=re.IGNORECASE)
    actions = 0
    for part in parts:
        chunk = part.strip(" .,!?:-")
        if not chunk:
            continue
        if _ACTION_RE.search(chunk):
            actions += 1
    return actions


def suggest_split(text: str) -> str | None:
    """Подсказка для ручной проверки: как разбить текст на несколько задач."""
    parts = re.split(r"[\n;]+|,\s*(?:и|а|ещё|еще|также|потом)?\s*|\s+и\s+|\s+а\s+", text.strip(), flags=re.IGNORECASE)
    suggestions: list[str] = []
    for part in parts:
        chunk = part.strip(" .,!?:-")
        if len(chunk) < 8:
            continue
        if _ACTION_RE.search(chunk):
            # убираем вводные вроде "тяжёлый день. Надо много сделать: ", "нужно", "надо"
            cleaned = re.sub(r"^.*?(?:\bнадо\b|\bнужно\b|много\s+сделать|список\s+дел)[^:]*?:\s*", "", chunk, flags=re.IGNORECASE).strip()
            cleaned = re.sub(r"^(?:идея|наблюдение|ссылка|черновик)\s*:\s*", "", cleaned, flags=re.IGNORECASE).strip()
            cleaned = re.sub(r"^(?:и|а|нужно|надо|ещё|еще|также|потом)\s+", "", cleaned, flags=re.IGNORECASE).strip()
            cleaned = re.sub(r"\s+", " ", cleaned)
            cleaned = cleaned[:1].upper() + cleaned[1:] if cleaned else cleaned
            if len(cleaned) >= 5:
                suggestions.append(cleaned)
    # дедуп
    uniq: list[str] = []
    for s in suggestions:
        if s.lower() not in {u.lower() for u in uniq}:
            uniq.append(s)
    if len(uniq) < 2:
        return None
    lines = "\n".join(f"- {s}" for s in uniq[:6])
    return "Похоже на несколько задач. Можно разбить и создать отдельно:\n" + lines


def resolve_due_date(text: str, model_date: str | None) -> tuple[str | None, str | None]:
    """Вычисляет относительные даты сам и отбрасывает неправдоподобные даты модели."""
    today = date.today()
    for pattern, offset in _RELATIVE_DATES:
        if pattern.search(text):
            return (today + timedelta(days=offset)).isoformat(), None
    if model_date is None:
        return None, None
    try:
        parsed = date.fromisoformat(model_date)
    except ValueError:
        return None, UNCERTAIN_DATE
    if parsed < today - timedelta(days=1) or parsed > today + timedelta(days=3650):
        return None, UNCERTAIN_DATE
    return parsed.isoformat(), None


def safe_fallback(text: str) -> StructuredResult:
    """Безопасный результат без выдумывания полей при эскалации."""
    return StructuredResult(
        item_type="note",
        title=text.strip()[:120],
        due_date=None,
        priority="medium",
        tags=[],
        confidence="low",
        needs_review=True,
    )
