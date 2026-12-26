from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]

MODEL_MAP: dict[str, str] = {
    "deepseek": "deepseek/deepseek-chat",
    "gpt4": "openai/gpt-4o",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    openai_base_url: str = "https://api.proxyapi.ru/v1"
    proxy_api_key: str = ""
    default_model: str = "deepseek"
    db_path: str = "storage/app.db"
    max_text_length: int = 2000

    @property
    def db_file(self) -> Path:
        path = Path(self.db_path)
        return path if path.is_absolute() else PROJECT_ROOT / path

    def model_id(self, key: str | None) -> str:
        name = key or self.default_model
        if name not in MODEL_MAP:
            raise ValueError(f"Неизвестная модель '{name}'. Доступны: {', '.join(MODEL_MAP)}")
        return MODEL_MAP[name]


settings = Settings()
