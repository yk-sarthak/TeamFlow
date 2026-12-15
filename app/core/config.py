from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SECRET = "change-me-in-production-please-use-a-long-random-string"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "TeamFlow"
    environment: str = "development"
    database_url: str = "postgresql+asyncpg://teamflow:teamflow@localhost:5432/teamflow"

    secret_key: str = DEFAULT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 7

    # Argon2id cost; tests lower these to keep the suite fast.
    argon2_time_cost: int = 3
    argon2_memory_cost: int = 65536

    cors_origins: list[str] = ["http://localhost:3000"]
    log_level: str = "INFO"

    @model_validator(mode="after")
    def require_real_secret_in_production(self):
        if self.environment == "production" and (
            self.secret_key == DEFAULT_SECRET or len(self.secret_key) < 32
        ):
            raise ValueError("Set a SECRET_KEY of at least 32 characters in production")
        return self

    @property
    def async_database_url(self) -> str:
        """Railway and Heroku hand out postgres:// URLs; force the asyncpg driver."""
        url = self.database_url
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+asyncpg://" + url[len(prefix) :]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
