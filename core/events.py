"""Structured event logging and SSE broadcast bus for ORION."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from core.db import Database
from core.schemas import EventRecord

logger = logging.getLogger("orion.events")


class EventBus:
    """Persists decision trace events to SQLite and streams them to SSE subscribers."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._subscribers: dict[str, set[asyncio.Queue[EventRecord | None]]] = {}
        self._lock = asyncio.Lock()

    async def emit(
        self,
        run_id: str,
        agent: str,
        event_type: str,
        reasoning: str,
        payload: dict[str, Any] | None = None,
    ) -> EventRecord:
        """Persist event and notify all live subscribers for this run."""
        event = self.db.add_event(
            run_id=run_id,
            agent=agent,
            event_type=event_type,
            reasoning=reasoning,
            payload=payload or {},
        )
        logger.info(
            "run=%s agent=%s type=%s | %s",
            run_id,
            agent,
            event_type,
            reasoning,
        )
        async with self._lock:
            queues = list(self._subscribers.get(run_id, set()))
        for queue in queues:
            await queue.put(event)
        return event

    async def close_stream(self, run_id: str) -> None:
        """Signal end-of-stream to subscribers of a completed or failed run."""
        async with self._lock:
            queues = list(self._subscribers.get(run_id, set()))
        for queue in queues:
            await queue.put(None)

    @asynccontextmanager
    async def subscribe(self, run_id: str) -> AsyncIterator[asyncio.Queue[EventRecord | None]]:
        """Subscribe to live events for a run_id."""
        queue: asyncio.Queue[EventRecord | None] = asyncio.Queue()
        async with self._lock:
            self._subscribers.setdefault(run_id, set()).add(queue)
        try:
            yield queue
        finally:
            async with self._lock:
                subs = self._subscribers.get(run_id)
                if subs is not None:
                    subs.discard(queue)
                    if not subs:
                        self._subscribers.pop(run_id, None)
