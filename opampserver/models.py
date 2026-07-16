"""Helpers converting between OpAMP protobuf messages and JSON-serializable dicts.

The storage layer only ever sees plain dicts (so it doesn't need to know about
protobuf), and the transport layer only ever sees protobuf messages (per the wire
format) — this module is the boundary between the two.
"""
import base64
import hashlib
import json

from google.protobuf.json_format import MessageToDict
from opamp.v1 import opamp_pb2 as pb


def instance_uid_to_hex(instance_uid: bytes) -> str:
    return instance_uid.hex()


def instance_uid_from_hex(hex_str: str) -> bytes:
    return bytes.fromhex(hex_str)


def agent_description_to_dict(desc: pb.AgentDescription) -> dict:
    return MessageToDict(desc, preserving_proto_field_name=True)


def component_health_to_dict(health: pb.ComponentHealth) -> dict:
    return MessageToDict(health, preserving_proto_field_name=True)


def remote_config_status_to_dict(status: pb.RemoteConfigStatus) -> dict:
    return {
        "last_remote_config_hash": base64.b64encode(status.last_remote_config_hash).decode(),
        "status": pb.RemoteConfigStatuses.Name(status.status),
        "error_message": status.error_message,
    }


def config_map_to_dict(config_map: pb.AgentConfigMap) -> dict:
    """AgentConfigMap -> {filename: {body_b64, content_type}}. Body is always
    base64-encoded for fidelity (config files aren't guaranteed to be valid UTF-8)."""
    return {
        name: {
            "body_b64": base64.b64encode(file.body).decode(),
            "content_type": file.content_type,
        }
        for name, file in config_map.config_map.items()
    }


def config_map_to_decoded_dict(config_dict: dict | None) -> dict | None:
    """Inverse of config_map_to_dict for API responses — {filename: {body, content_type}}."""
    if config_dict is None:
        return None
    return {
        name: {
            "body": base64.b64decode(entry["body_b64"]).decode("utf-8", errors="replace"),
            "content_type": entry.get("content_type", ""),
        }
        for name, entry in config_dict.items()
    }


def dict_to_config_map(config_dict: dict) -> pb.AgentConfigMap:
    """Inverse of config_map_to_dict — builds a protobuf AgentConfigMap for a
    ServerToAgent.remote_config offer."""
    config_map = pb.AgentConfigMap()
    for name, entry in config_dict.items():
        file = config_map.config_map[name]
        file.body = base64.b64decode(entry["body_b64"])
        file.content_type = entry.get("content_type", "")
    return config_map


def hash_config_dict(config_dict: dict) -> bytes:
    """Deterministic hash of a config dict, used as the opaque `hash`/
    `last_remote_config_hash` the spec expects the server to mint and the agent to
    echo back unchanged."""
    canonical = json.dumps(config_dict, sort_keys=True).encode("utf-8")
    return hashlib.sha256(canonical).digest()
