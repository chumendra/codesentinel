"""Configuration and logging setup for ORION."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    """Runtime configuration for ORION."""

    base_dir: Path
    workspace_dir: Path
    db_path: Path
    gemini_api_key: str
    model_name: str
    port: int
    log_level: str
    max_llm_calls: int = 25
    max_replans: int = 3
    max_runtime_seconds: int = 300
    critic_pass_threshold: float = 0.6
    concise_mode_remaining_calls: int = 4
    concise_mode_runtime_ratio: float = 0.8


def get_settings() -> Settings:
    """Load settings from environment variables with safe defaults."""
    load_dotenv(BASE_DIR / ".env", override=False)
    workspace_dir = Path(
        os.getenv("ORION_WORKSPACE_DIR", str(BASE_DIR / "workspace"))
    ).resolve()
    workspace_dir.mkdir(parents=True, exist_ok=True)
    db_path = Path(os.getenv("ORION_DB_PATH", str(BASE_DIR / "orion.db"))).resolve()
    return Settings(
        base_dir=BASE_DIR,
        workspace_dir=workspace_dir,
        db_path=db_path,
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        model_name=os.getenv("ORION_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite",
        port=int(os.getenv("ORION_PORT", "8000")),
        log_level=os.getenv("ORION_LOG_LEVEL", "INFO").upper(),
        max_llm_calls=int(os.getenv("ORION_MAX_LLM_CALLS", "25")),
        max_replans=int(os.getenv("ORION_MAX_REPLANS", "3")),
        max_runtime_seconds=int(os.getenv("ORION_MAX_RUNTIME_SECONDS", "300")),
    )


def configure_logging(level: str = "INFO") -> None:
    """Configure structured console logging."""
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
