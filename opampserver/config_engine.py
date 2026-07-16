"""Remote config resolution: turns (agent identity, per-instance override, YAML
templates) into an AgentRemoteConfig offer, only when it actually differs from what
the agent has already applied — mirrors the spec's status-compression intent of not
re-sending config the agent already has.
"""
import base64
from typing import Optional

import yaml
from opamp.v1 import opamp_pb2 as pb

from opampserver import models
from opampserver.storage.repository import Repository

_APPLIED = "RemoteConfigStatuses_APPLIED"


def _normalize_files(files: dict) -> dict:
    """Raw YAML {filename: {content_type, body(str)}} -> the
    {filename: {body_b64, content_type}} shape used everywhere else in this codebase."""
    out = {}
    for name, entry in (files or {}).items():
        body_bytes = (entry.get("body") or "").encode("utf-8")
        out[name] = {
            "body_b64": base64.b64encode(body_bytes).decode(),
            "content_type": entry.get("content_type", "text/plain"),
        }
    return out


def _flatten_identifying_attrs(agent_description: Optional[dict]) -> dict:
    if not agent_description:
        return {}
    attrs = {}
    for kv in agent_description.get("identifying_attributes", []):
        value = kv.get("value", {}) or {}
        attrs[kv.get("key")] = value.get("string_value")
    return attrs


class ConfigEngine:
    def __init__(self, repo: Repository, template_path: str) -> None:
        self._repo = repo
        self._default_config: dict = {}
        self._groups: list[dict] = []
        self._load_templates(template_path)

    def _load_templates(self, template_path: str) -> None:
        with open(template_path) as f:
            data = yaml.safe_load(f) or {}
        self._default_config = _normalize_files((data.get("default") or {}).get("files"))
        self._groups = [
            {
                "match": group.get("match") or {},
                "config": _normalize_files(group.get("files")),
            }
            for group in (data.get("groups") or [])
        ]

    async def resolve_config_for(self, instance_uid: str, agent_description: Optional[dict]) -> dict:
        """Per-instance override (set via admin API) wins; otherwise the first
        matching group's config; otherwise the default template."""
        override = await self._repo.get_config_override(instance_uid)
        if override is not None:
            return override

        attrs = _flatten_identifying_attrs(agent_description)
        for group in self._groups:
            if all(attrs.get(key) == value for key, value in group["match"].items()):
                return group["config"]

        return self._default_config

    async def build_remote_config_offer(
        self,
        instance_uid: str,
        agent_description: Optional[dict],
        reported_status: Optional[dict],
    ) -> Optional[pb.AgentRemoteConfig]:
        """Returns an AgentRemoteConfig to send, or None if the agent has already
        applied the config it should have (avoids redundant pushes on every poll)."""
        config_dict = await self.resolve_config_for(instance_uid, agent_description)
        new_hash = models.hash_config_dict(config_dict)

        if reported_status:
            last_hash_b64 = reported_status.get("last_remote_config_hash")
            already_applied = (
                last_hash_b64
                and base64.b64decode(last_hash_b64) == new_hash
                and reported_status.get("status") == _APPLIED
            )
            if already_applied:
                return None

        remote_config = pb.AgentRemoteConfig()
        remote_config.config.CopyFrom(models.dict_to_config_map(config_dict))
        remote_config.config_hash = new_hash
        return remote_config
