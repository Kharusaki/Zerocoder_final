from app.core.processor import TextProcessor

_processor: TextProcessor | None = None


def get_processor() -> TextProcessor:
    global _processor
    if _processor is None:
        _processor = TextProcessor()
    return _processor
