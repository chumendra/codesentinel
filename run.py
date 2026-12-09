"""Single-command entrypoint for ORION."""

from __future__ import annotations

import uvicorn

from core.config import get_settings


def main() -> None:
    """Start the ORION FastAPI server."""
    settings = get_settings()
    uvicorn.run(
        "api.app:app",
        host="127.0.0.1",
        port=settings.port,
        reload=False,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
