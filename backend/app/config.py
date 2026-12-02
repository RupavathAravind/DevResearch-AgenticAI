from functools import lru_cache

from dotenv import find_dotenv, load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# Agent settings are read straight from the environment, so load .env into it.
load_dotenv(find_dotenv(usecwd=True))


class Settings(BaseSettings):
    app_name: str = "DevResearch"

    database_url: str = (
        "postgresql+psycopg://devresearch:devresearch@localhost:5432/devresearch"
    )

    # Optional shared secret required in the X-API-Key header.
    devresearch_api_key: str | None = None
    allowed_hosts: str = "localhost,127.0.0.1,testserver"
    github_token: str | None = None

    model_config = SettingsConfigDict(extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
