"""Shared pytest fixtures for ORION tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.config import Settings
from core.db import Database
from core.events import EventBus


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    return Settings(
        base_dir=tmp_path,
        workspace_dir=workspace,
        db_path=tmp_path / "test_orion.db",
        gemini_api_key="test-key",
        model_name="gemini-2.5-flash",
        port=8099,
        log_level="WARNING",
        max_llm_calls=25,
        max_replans=3,
        max_runtime_seconds=120,
    )


@pytest.fixture()
def test_db(test_settings: Settings) -> Database:
    db = Database(test_settings.db_path)
    yield db
    db.close()


@pytest.fixture()
def event_bus(test_db: Database) -> EventBus:
    return EventBus(test_db)
