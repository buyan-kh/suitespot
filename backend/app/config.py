from pydantic_settings import BaseSettings
from pydantic import AliasChoices, Field


class Settings(BaseSettings):
    DATABASE_URL: str = Field(
        default="sqlite:///./suitespot.db",
        validation_alias=AliasChoices("DATABASE_URL", "POSTGRES_URL"),
    )
    SECRET_KEY: str = "change-me-to-a-random-secret"
    ENVIRONMENT: str = "development"
    APP_VERSION: str = "0.1.0"

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
