"""Uniform Connection abstraction over the two OpAMP transports.

WebSocket connections are long-lived and can be pushed to at any time (e.g. when an
operator sets a config override via the admin API). Plain HTTP is a single
request/response cycle per the spec's polling model — the server can only deliver a
new ServerToAgent on the agent's next poll, never proactively. Callers that need to
push updates should go through ConnectionManager, which only tracks WebSocket
connections for that reason.
"""
import asyncio
from typing import Optional

from opamp.v1 import opamp_pb2 as pb


class Connection:
    def __init__(self) -> None:
        self.instance_uid: Optional[str] = None

    async def send(self, message: pb.ServerToAgent) -> None:
        raise NotImplementedError


class WebSocketConnection(Connection):
    def __init__(self, websocket) -> None:
        super().__init__()
        self._ws = websocket

    async def send(self, message: pb.ServerToAgent) -> None:
        await self._ws.send_bytes(message.SerializeToString())


class HttpConnection(Connection):
    """Represents a single HTTP POST/response cycle. `send()` just records the
    outgoing message; the route handler reads `.response` back out and returns it
    as the response body once the shared processing pipeline finishes."""

    def __init__(self) -> None:
        super().__init__()
        self.response: Optional[pb.ServerToAgent] = None

    async def send(self, message: pb.ServerToAgent) -> None:
        self.response = message


class ConnectionManager:
    """Tracks live WebSocket connections by instance_uid for server-initiated pushes."""

    def __init__(self) -> None:
        self._connections: dict[str, WebSocketConnection] = {}
        self._lock = asyncio.Lock()

    async def register(self, instance_uid: str, conn: WebSocketConnection) -> None:
        async with self._lock:
            self._connections[instance_uid] = conn

    async def unregister(self, instance_uid: str) -> None:
        async with self._lock:
            self._connections.pop(instance_uid, None)

    async def push(self, instance_uid: str, message: pb.ServerToAgent) -> bool:
        """Send an unsolicited message to a connected agent. Returns False if the
        agent isn't currently connected over WebSocket (e.g. it's HTTP-polling, or
        offline) — callers should treat that as "will be delivered on next poll",
        not an error."""
        conn = self._connections.get(instance_uid)
        if conn is None:
            return False
        await conn.send(message)
        return True
