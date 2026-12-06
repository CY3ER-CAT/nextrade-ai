from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

from fastapi import WebSocket


class EventBus:
    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()
        self.total_connections = 0

    async def connect(self, channel: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[channel].add(websocket)
            self.total_connections += 1

    async def disconnect(self, channel: str, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections[channel].discard(websocket)
            self.total_connections = max(0, self.total_connections - 1)

    async def publish(self, channel: str, payload: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        targets = set(self._connections.get(channel, set())) | set(self._connections.get("*", set()))
        for websocket in targets:
            try:
                await websocket.send_json(payload)
            except Exception:
                dead.append(websocket)
        for websocket in dead:
            await self.disconnect(channel, websocket)

    def channels(self) -> dict[str, int]:
        return {channel: len(items) for channel, items in self._connections.items() if items}


events = EventBus()
