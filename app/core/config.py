from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


class Settings(BaseSettings):
    """Application settings loaded from environment variables and YAML config files."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development")
    app_host: str = Field(default="127.0.0.1")
    app_port: int = Field(default=8000)
    log_level: str = Field(default="INFO")

    sqlite_db_path: str = Field(default="data/processed/market_lab.db")
    parquet_dir: str = Field(default="data/processed/parquet")
    paper_ledger_dir: str = Field(default="data/paper")
    model_dir: str = Field(default="models")

    active_data_provider: str = Field(default="sample_replay")
    live_trading_enabled: bool = Field(default=False)
    paper_initial_capital_inr: float = Field(default=500000.0)

    # Broker credentials (never logged or returned in API responses)
    dhan_client_id: str = Field(default="")
    dhan_access_token: str = Field(default="")
    kite_api_key: str = Field(default="")
    kite_api_secret: str = Field(default="")
    kite_access_token: str = Field(default="")
    upstox_api_key: str = Field(default="")
    upstox_api_secret: str = Field(default="")
    upstox_access_token: str = Field(default="")
    fyers_app_id: str = Field(default="")
    fyers_secret_key: str = Field(default="")
    fyers_access_token: str = Field(default="")
    token_encryption_key: str = Field(default="")

    @property
    def root_dir(self) -> Path:
        return BASE_DIR

    @property
    def is_vercel(self) -> bool:
        return os.environ.get("VERCEL") == "1"

    @property
    def db_path(self) -> Path:
        if self.is_vercel:
            return Path("/tmp/market_lab.db")
        p = Path(self.sqlite_db_path)
        return p if p.is_absolute() else BASE_DIR / p

    @property
    def parquet_path(self) -> Path:
        if self.is_vercel:
            return Path("/tmp/parquet")
        p = Path(self.parquet_dir)
        return p if p.is_absolute() else BASE_DIR / p

    @property
    def paper_path(self) -> Path:
        if self.is_vercel:
            return Path("/tmp/paper")
        p = Path(self.paper_ledger_dir)
        return p if p.is_absolute() else BASE_DIR / p

    @property
    def models_path(self) -> Path:
        if self.is_vercel:
            return Path("/tmp/models")
        p = Path(self.model_dir)
        return p if p.is_absolute() else BASE_DIR / p

    @property
    def reference_path(self) -> Path:
        return BASE_DIR / "data" / "reference"

    def app_config(self) -> dict[str, Any]:
        return _load_yaml(BASE_DIR / "configs" / "app.yaml")

    def market_sessions_config(self) -> dict[str, Any]:
        return _load_yaml(BASE_DIR / "configs" / "market_sessions.yaml")

    def risk_limits_config(self) -> dict[str, Any]:
        cfg = _load_yaml(BASE_DIR / "configs" / "risk_limits.yaml")
        return cfg.get("risk_limits", cfg)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
