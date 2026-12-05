from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{(REPO_ROOT / 'data' / 'trade_assistant.db').as_posix()}"
    data_cache_dir: Path = REPO_ROOT / "data" / "cache"
    track_a_max_ratio: float = Field(0.75, ge=0, le=1)
    track_b_max_ratio: float = Field(0.25, ge=0, le=1)
    intraday_poll_interval_seconds: int = Field(120, gt=0)
    deepseek_api_key: SecretStr = SecretStr("")
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model_chat: str = "deepseek-chat"
    deepseek_model_reasoner: str = "deepseek-reasoner"


settings = Settings()
