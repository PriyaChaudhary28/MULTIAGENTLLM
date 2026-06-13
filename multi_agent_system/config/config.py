"""
config/config.py
Loads all configuration from environment variables.
All credentials come exclusively from credentials.env — never hardcoded here.
"""

import os
from functools import lru_cache
from typing import Optional

from pydantic import field_validator, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Central configuration class.
    Every field maps 1-to-1 to a variable in credentials.env.
    Missing required variables raise a descriptive error.
    """

    model_config = SettingsConfigDict(
        env_file="credentials.env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---------- OpenAI ----------
    openai_api_key: str
    openai_model: str = "gpt-4o"

    # ---------- Redis ----------
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_password: str = ""
    redis_db: int = 0

    # ---------- FAISS ----------
    faiss_index_path: str = "./faiss_index"
    faiss_dimension: int = 1536

    # ---------- FastAPI ----------
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_secret_key: str = "your-secret-key-change-in-production"

    # ---------- Prometheus ----------
    prometheus_port: int = 9090
    metrics_port: int = 8001

    # ---------- LangChain ----------
    langchain_tracing_v2: bool = False
    langchain_api_key: Optional[str] = None
    langchain_project: str = "multi-agent-system"

    # ---------- Agent Config ----------
    max_iterations: int = 10
    max_tokens_per_agent: int = 4000
    temperature: float = 0.1
    self_correction_loops: int = 3

    # ---------- Validators ----------
    @field_validator("openai_api_key")
    @classmethod
    def validate_openai_key(cls, v: str) -> str:
        if not v or v == "YOUR_OPENAI_API_KEY_HERE":
            raise ValueError(
                "Missing env var: OPENAI_API_KEY — check credentials.env\n"
                "Get your key at: platform.openai.com → API Keys → Create new secret key"
            )
        return v

    @field_validator("api_secret_key")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        if v == "your-secret-key-change-in-production":
            # Allow in development but warn; production should override this
            pass
        return v

    # ---------- Computed Properties ----------
    @computed_field  # type: ignore[misc]
    @property
    def redis_url(self) -> str:
        """Full Redis connection URL, assembled from individual fields."""
        if self.redis_password:
            return (
                f"redis://:{self.redis_password}@{self.redis_host}:{self.redis_port}"
                f"/{self.redis_db}"
            )
        return f"redis://{self.redis_host}:{self.redis_port}/{self.redis_db}"

    @computed_field  # type: ignore[misc]
    @property
    def langchain_tracing_enabled(self) -> bool:
        """True only when tracing is enabled AND a valid key is provided."""
        return self.langchain_tracing_v2 and bool(
            self.langchain_api_key
            and self.langchain_api_key != "YOUR_LANGSMITH_KEY_HERE_OPTIONAL"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """
    Return a cached Settings instance.
    Call this everywhere instead of instantiating Settings directly
    so that the .env file is only parsed once.
    """
    try:
        return Settings()
    except Exception as exc:
        raise RuntimeError(
            f"Configuration error — check credentials.env:\n{exc}"
        ) from exc
