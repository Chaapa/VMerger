import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    edit_mode: Literal["local_edit", "on_device", "local_ai", "cloud_ai", "cloud_drafts"] = "local_edit"
    local_models_dir: Path = Path(".local/offline-ai")
    ai_correction: bool = False
    music_search_online: bool = False
    database_url: str
    database_schema: str = "public"
    s3_endpoint: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str = "vmerger"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    embedding_model: str = "gemini-embedding-001"
    ai_config_file: Path | None = Path("config/ai.toml")
    app_token: str
    app_origin: str = "http://127.0.0.1:8000"
    cookie_secure: bool = False
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    scratch_dir: Path = Path(".local/scratch")
    soundtrack_dir: Path | None = None
    max_upload_mb: int = 1024
    max_asset_seconds: int = 600
    max_project_assets: int = 128
    max_output_seconds: int = 900
    lease_seconds: int = 120

    @property
    def desktop_run(self) -> Path | None:
        """Only the native Windows supervisor provides a private run directory for mode changes."""
        folder = os.getenv("VMERGER_RUN_DIR")
        if (
            os.name == "nt"
            and self.edit_mode == "local_edit"
            and os.getenv("VMERGER_DESKTOP_MODELS") == "1"
            and folder
        ):
            return Path(folder)
        return None

    @property
    def on_device(self) -> bool:
        run = self.desktop_run
        return self.edit_mode == "on_device" or (run is not None and (run / "on-device").is_file())

    @property
    def uses_providers(self) -> bool:
        return self.edit_mode in {"local_ai", "cloud_ai"}


@lru_cache
def settings() -> Settings:
    # CLI entry points can set their private configuration after importing the media helpers.
    return Settings(_env_file=os.getenv("VMERGER_ENV_FILE", ".env"))
