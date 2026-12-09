"""API and SSE integration tests using FastAPI TestClient."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from api.app import create_app
from core.config import Settings
from core.schemas import CreateRunRequest
from tests.test_orchestrator import _smart_demo_llm


def test_api_lifecycle_and_report_download(test_settings: Settings) -> None:
    app = create_app(
        settings=test_settings,
        llm_factory=lambda req: _smart_demo_llm("risky" if req.options.simulate_risky_write else "normal"),
    )

    with (
        patch("tools.registry.web_search", new=AsyncMock(return_value={"query": "q", "results": [{"title": "Docs", "url": "https://flask.palletsprojects.com/", "snippet": "Flask"}], "warnings": []})),
        patch("tools.registry.page_fetch", new=AsyncMock(return_value={"url": "https://flask.palletsprojects.com/", "content": "Flask docs", "warnings": []})),
        TestClient(app) as client,
    ):
        # Dashboard & health
        assert client.get("/").status_code == 200
        health = client.get("/health").json()
        assert health["status"] == "ok"
        assert health["llm_configured"] is True

        # Start normal run
        resp = client.post("/runs", json={"goal": "Compare Flask, Django and FastAPI"})
        assert resp.status_code == 201
        run_id = resp.json()["run_id"]

        # Poll until DONE
        detail = None
        for _ in range(50):
            detail = client.get(f"/runs/{run_id}").json()
            if detail["status"] in ("DONE", "FAILED"):
                break
            time.sleep(0.05)

        assert detail is not None
        assert detail["status"] == "DONE"
        assert len(detail["tasks"]) == 3

        # Run history
        runs = client.get("/runs").json()
        assert any(r["id"] == run_id for r in runs)

        # SSE stream replays and closes cleanly on completed run
        with client.stream("GET", f"/runs/{run_id}/stream") as sse:
            body = "".join(sse.iter_text())
        assert "event: trace" in body
        assert "event: run_end" in body

        # Report download
        dl = client.get(f"/runs/{run_id}/report")
        assert dl.status_code == 200
        assert "attachment;" in dl.headers["content-disposition"]
        assert "Python Web Frameworks" in dl.text

        # HITL approval endpoint round-trip
        risky_resp = client.post(
            "/runs",
            json={"goal": "Write outside", "options": {"simulate_risky_write": True}},
        )
        risky_id = risky_resp.json()["run_id"]
        approval_id = None
        for _ in range(50):
            d2 = client.get(f"/runs/{risky_id}").json()
            if d2["status"] == "PAUSED_FOR_APPROVAL" and d2["pending_approvals"]:
                approval_id = d2["pending_approvals"][0]["id"]
                break
            time.sleep(0.05)
        assert approval_id is not None

        ap_res = client.post(
            f"/runs/{risky_id}/approve",
            json={"approval_id": approval_id, "approved": True},
        )
        assert ap_res.status_code == 200

        for _ in range(50):
            d3 = client.get(f"/runs/{risky_id}").json()
            if d3["status"] == "DONE":
                break
            time.sleep(0.05)
        assert d3["status"] == "DONE"
