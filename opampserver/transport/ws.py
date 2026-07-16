"""WebSocket OpAMP transport: long-lived full-duplex connection, one binary frame
per AgentToServer/ServerToAgent message (WebSocket's own framing is sufficient — no
extra length-prefixing is needed on top of it)."""
import logging

from fastapi import WebSocket, WebSocketDisconnect
from opamp.v1 import opamp_pb2 as pb

from opampserver.connection import WebSocketConnection

logger = logging.getLogger(__name__)


async def handle_ws_opamp(websocket: WebSocket) -> None:
    ctx = websocket.app.state.ctx
    await websocket.accept()
    conn = WebSocketConnection(websocket)

    try:
        while True:
            data = await websocket.receive_bytes()

            msg = pb.AgentToServer()
            try:
                msg.ParseFromString(data)
            except Exception:
                logger.warning("dropping unparseable AgentToServer frame")
                continue

            response = await ctx.pipeline.process(msg)

            if conn.instance_uid is None and response.instance_uid:
                conn.instance_uid = response.instance_uid.hex()
                await ctx.connection_manager.register(conn.instance_uid, conn)

            await conn.send(response)
    except WebSocketDisconnect:
        pass
    finally:
        if conn.instance_uid:
            await ctx.connection_manager.unregister(conn.instance_uid)
