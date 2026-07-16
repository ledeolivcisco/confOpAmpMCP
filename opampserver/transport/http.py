"""Plain-HTTP OpAMP transport: one AgentToServer per POST body, one ServerToAgent
per response body, per the spec's synchronous/half-duplex HTTP transport."""
import gzip

from fastapi import HTTPException, Request, Response
from opamp.v1 import opamp_pb2 as pb

MAX_BODY_SIZE = 64 * 1024 * 1024  # 64 MiB, matching the spec's recommended default.


async def handle_http_opamp(request: Request) -> Response:
    ctx = request.app.state.ctx

    content_type = request.headers.get("content-type", "")
    if "application/x-protobuf" not in content_type:
        raise HTTPException(status_code=400, detail="Content-Type must be application/x-protobuf")

    body = await request.body()
    if len(body) > MAX_BODY_SIZE:
        raise HTTPException(status_code=413, detail="Request body exceeds max size")

    if request.headers.get("content-encoding", "").lower() == "gzip":
        try:
            body = gzip.decompress(body)
        except OSError:
            raise HTTPException(status_code=400, detail="Invalid gzip payload")

    msg = pb.AgentToServer()
    try:
        msg.ParseFromString(body)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid AgentToServer payload")

    response = await ctx.pipeline.process(msg)
    response_bytes = response.SerializeToString()

    headers = {"Content-Type": "application/x-protobuf"}
    if "gzip" in request.headers.get("accept-encoding", "").lower():
        response_bytes = gzip.compress(response_bytes)
        headers["Content-Encoding"] = "gzip"

    return Response(content=response_bytes, headers=headers)
