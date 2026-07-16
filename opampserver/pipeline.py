"""Shared per-message processing pipeline used by both the HTTP and WebSocket
transports: registry bookkeeping, then a remote-config offer if one is due."""
from opamp.v1 import opamp_pb2 as pb

from opampserver.config_engine import ConfigEngine
from opampserver.registry import AgentRegistry
from opampserver.storage.repository import Repository


class MessagePipeline:
    def __init__(self, registry: AgentRegistry, config_engine: ConfigEngine, repo: Repository) -> None:
        self._registry = registry
        self._config_engine = config_engine
        self._repo = repo

    async def process(self, msg: pb.AgentToServer) -> pb.ServerToAgent:
        instance_uid, response = await self._registry.process(msg)

        agent = await self._repo.get_agent(instance_uid)
        remote_config = await self._config_engine.build_remote_config_offer(
            instance_uid,
            agent.agent_description if agent else None,
            agent.remote_config_status if agent else None,
        )
        if remote_config is not None:
            response.remote_config.CopyFrom(remote_config)

        return response
