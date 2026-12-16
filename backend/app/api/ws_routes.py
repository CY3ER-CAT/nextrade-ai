from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.services.events import events

router = APIRouter(tags=["websocket"])

CHANNELS = {"market", "agents", "signals", "paper", "notifications", "health", "binary", "alerts", "*"}


@router.websocket("/ws/{channel}")
async def websocket_endpoint(websocket: WebSocket, channel: str) -> None:
    channel = channel if channel in CHANNELS else "notifications"
    await events.connect(channel, websocket)
    try:
        await websocket.send_json(
            {
                "type": "connected",
                "channel": channel,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )
        while True:
            message = await websocket.receive_text()
            if message == "ping":
                await websocket.send_json(
                    {"type": "pong", "timestamp": datetime.now(timezone.utc).isoformat()}
                )
    except WebSocketDisconnect:
        await events.disconnect(channel, websocket)
    except Exception:
        await events.disconnect(channel, websocket)
