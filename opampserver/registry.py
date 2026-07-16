"""AgentRegistry: the core per-message OpAMP bookkeeping that every message goes
through regardless of transport — sequence-gap detection, instance_uid assignment,
and merging the (possibly partial, per the spec's status-compression rules) fields
of an AgentToServer into persistent storage.
"""
import uuid

from opamp.v1 import opamp_pb2 as pb

from opampserver import models
from opampserver.storage.repository import Repository

SERVER_CAPABILITIES = (
    pb.ServerCapabilities_AcceptsStatus
    | pb.ServerCapabilities_OffersRemoteConfig
    | pb.ServerCapabilities_AcceptsEffectiveConfig
)


class AgentRegistry:
    def __init__(self, repo: Repository) -> None:
        self._repo = repo

    async def process(self, msg: pb.AgentToServer) -> tuple[str, pb.ServerToAgent]:
        """Validate/merge an AgentToServer into storage.

        Returns (instance_uid_hex, partial_response). The partial response has
        instance_uid, capabilities, flags, and agent_identification (if applicable)
        set; callers (config engine, health, transport layer) add remote_config /
        error_response etc. before it's sent back to the agent.
        """
        response = pb.ServerToAgent()
        response.capabilities = SERVER_CAPABILITIES

        instance_uid_bytes = msg.instance_uid
        needs_new_uid = not instance_uid_bytes or (
            msg.flags & pb.AgentToServerFlags_RequestInstanceUid
        )
        if needs_new_uid:
            # Spec recommends UUID v7; uuid4 is used here for simplicity — either
            # satisfies the "globally unique 16-byte identifier" requirement.
            instance_uid_bytes = uuid.uuid4().bytes
            response.agent_identification.new_instance_uid = instance_uid_bytes

        instance_uid = models.instance_uid_to_hex(instance_uid_bytes)
        response.instance_uid = instance_uid_bytes

        existing = await self._repo.get_agent(instance_uid)
        if existing is not None and existing.last_sequence_num > 0:
            expected_seq = existing.last_sequence_num + 1
            if msg.sequence_num != expected_seq:
                # Agent's sequence_num doesn't follow on from what we last saw —
                # ask it to resend its full (uncompressed) state.
                response.flags |= pb.ServerToAgentFlags_ReportFullState

        fields: dict = {"last_sequence_num": msg.sequence_num}
        if msg.HasField("agent_description"):
            fields["agent_description"] = models.agent_description_to_dict(msg.agent_description)
        if msg.capabilities:
            fields["capabilities"] = msg.capabilities
        if msg.HasField("health"):
            fields["health"] = models.component_health_to_dict(msg.health)
        if msg.HasField("effective_config"):
            fields["effective_config"] = models.config_map_to_dict(msg.effective_config.config_map)
        if msg.HasField("remote_config_status"):
            fields["remote_config_status"] = models.remote_config_status_to_dict(
                msg.remote_config_status
            )

        await self._repo.upsert_agent_fields(instance_uid, **fields)
        return instance_uid, response
