from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read from environment variables or backend/.env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Supabase: Project settings -> Database -> Connection string (Session pooler, URI).
    # Without it the backend uses a local SQLite file for development.
    database_url: str = "sqlite:///./dev.db"
    jwt_secret: str = "dev-only-secret-change-me"
    session_hours: int = 12
    # Phones stay signed in longer; an admin can still remove a phone or sign the user out.
    device_session_days: int = 30
    cookie_secure: bool = False

    # Values pasted into a hosting dashboard often carry spaces or line breaks at the ends.
    @field_validator("database_url", "jwt_secret", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v


settings = Settings()

if not settings.database_url.startswith("sqlite") and (
    len(settings.jwt_secret) < 32 or settings.jwt_secret.startswith("dev-only")
):
    raise RuntimeError("Set JWT_SECRET in .env to a random value of at least 32 characters.")
