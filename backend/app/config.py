from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables or .env."""

    db_backend: str = "pglite"  # "pglite" (embedded zero-setup) | "postgres" (Docker/external)
    pglite_bridge_url: str = "http://127.0.0.1:5435"

    admin_database_url: str = (
        "postgresql://postgres:postgres_dev_password@localhost:5432/query_sandbox"
    )
    sandbox_database_url: str = (
        "postgresql://sandbox_reader:sandbox_reader_password@localhost:5432/query_sandbox"
    )
    max_rows: int = 250_000
    default_rows: int = 100_000
    statement_timeout_ms: int = 3000
    lock_timeout_ms: int = 500
    temp_file_limit: str = "50MB"
    sandbox_ttl_minutes: int = 30
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
