"""Minimal operator-facing REST API — the API-only equivalent of opamp-go's example
`uisrv/`. Lets you see connected agents and push a per-instance config override
without a UI."""
import base64

from fastapi import APIRouter, HTTPException, Query, Request
from opamp.v1 import opamp_pb2 as pb
from pydantic import BaseModel

from opampserver import models

router = APIRouter()


class ConfigFileIn(BaseModel):
    body: str
    content_type: str = "text/plain"


class SetConfigRequest(BaseModel):
    files: dict[str, ConfigFileIn]


def _agent_to_json(agent, *, decode: bool = False) -> dict:
    effective_config = (
        models.config_map_to_decoded_dict(agent.effective_config)
        if decode
        else agent.effective_config
    )
    return {
        "instance_uid": agent.instance_uid,
        "agent_description": agent.agent_description,
        "capabilities": agent.capabilities,
        "last_sequence_num": agent.last_sequence_num,
        "health": agent.health,
        "effective_config": effective_config,
        "remote_config_status": agent.remote_config_status,
        "first_seen_at": agent.first_seen_at,
        "last_seen_at": agent.last_seen_at,
    }


@router.get("/agents")
async def list_agents(request: Request, decode: bool = Query(default=False)):
    ctx = request.app.state.ctx
    agents = await ctx.repo.list_agents()
    return [_agent_to_json(a, decode=decode) for a in agents]


@router.get("/agents/{instance_uid}")
async def get_agent(
    instance_uid: str, request: Request, decode: bool = Query(default=False)
):
    ctx = request.app.state.ctx
    agent = await ctx.repo.get_agent(instance_uid)
    if agent is None:
        raise HTTPException(status_code=404, detail="agent not found")
    return _agent_to_json(agent, decode=decode)


@router.put("/agents/{instance_uid}/config")
async def set_agent_config(instance_uid: str, body: SetConfigRequest, request: Request):
    ctx = request.app.state.ctx

    config_map = {
        name: {
            "body_b64": base64.b64encode(file.body.encode("utf-8")).decode(),
            "content_type": file.content_type,
        }
        for name, file in body.files.items()
    }
    await ctx.repo.set_config_override(instance_uid, config_map)

    # If the agent is connected over WebSocket, push the new config immediately;
    # otherwise (HTTP-polling, or offline) it'll be delivered on its next message.
    pushed = False
    agent = await ctx.repo.get_agent(instance_uid)
    if agent is not None:
        remote_config = await ctx.config_engine.build_remote_config_offer(
            instance_uid, agent.agent_description, None
        )
        if remote_config is not None:
            push_msg = pb.ServerToAgent()
            push_msg.instance_uid = models.instance_uid_from_hex(instance_uid)
            push_msg.capabilities = ctx.registry_server_capabilities
            push_msg.remote_config.CopyFrom(remote_config)
            pushed = await ctx.connection_manager.push(instance_uid, push_msg)

    return {"status": "ok", "pushed_immediately": pushed}


@router.delete("/agents/{instance_uid}/config")
async def delete_agent_config(instance_uid: str, request: Request):
    ctx = request.app.state.ctx
    await ctx.repo.delete_config_override(instance_uid)
    return {"status": "ok"}
