from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import capture, demo, notes, tasks, views
from app.core.config import MODEL_MAP, settings
from app.core.schemas import ModelsOut
from app.db.database import init_db

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Текст → Задачи и заметки",
    description="Сервис структурирования входящего текста с ручной проверкой и аудитом запусков.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(capture.router)
app.include_router(tasks.router)
app.include_router(notes.router)
app.include_router(views.router)
app.include_router(demo.router)


@app.get("/health", tags=["service"], summary="Состояние сервиса")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/models", response_model=ModelsOut, tags=["service"], summary="Доступные модели")
def models() -> ModelsOut:
    return ModelsOut(default=settings.default_model, available=list(MODEL_MAP))


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
