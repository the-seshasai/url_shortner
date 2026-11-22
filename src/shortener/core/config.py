from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    redis_url: str = "redis://localhost:6379/0"
    base_url: str = "http://localhost:8001"
    code_key: str
    api_key: str


@lru_cache
def get_settings() -> Settings:
    return Settings()