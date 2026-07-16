import base64

from opampserver import models
from opampserver.config_engine import ConfigEngine

_APPLIED = "RemoteConfigStatuses_APPLIED"


async def test_default_config_offered_when_no_match(repo, templates_path):
    engine = ConfigEngine(repo, templates_path)

    config = await engine.resolve_config_for("uid1", None)

    assert "config.yaml" in config
    body = base64.b64decode(config["config.yaml"]["body_b64"]).decode()
    assert "otlp: {}" in body


async def test_group_match_overrides_default(repo, templates_path):
    engine = ConfigEngine(repo, templates_path)
    desc = {
        "identifying_attributes": [
            {"key": "service.name", "value": {"string_value": "special-agent"}}
        ]
    }

    config = await engine.resolve_config_for("uid2", desc)

    body = base64.b64decode(config["config.yaml"]["body_b64"]).decode()
    assert "protocols" in body


async def test_per_instance_override_wins_over_group_and_default(repo, templates_path):
    engine = ConfigEngine(repo, templates_path)
    await repo.set_config_override(
        "uid1",
        {"custom.yaml": {"body_b64": base64.b64encode(b"x: 1").decode(), "content_type": "text/yaml"}},
    )

    config = await engine.resolve_config_for("uid1", None)

    assert list(config.keys()) == ["custom.yaml"]


async def test_no_offer_when_already_applied(repo, templates_path):
    engine = ConfigEngine(repo, templates_path)

    config = await engine.resolve_config_for("uid1", None)
    expected_hash = models.hash_config_dict(config)
    reported_status = {
        "last_remote_config_hash": base64.b64encode(expected_hash).decode(),
        "status": _APPLIED,
        "error_message": "",
    }

    offer = await engine.build_remote_config_offer("uid1", None, reported_status)

    assert offer is None


async def test_offer_present_when_hash_differs(repo, templates_path):
    engine = ConfigEngine(repo, templates_path)
    reported_status = {
        "last_remote_config_hash": base64.b64encode(b"stale-hash-000000000000000").decode(),
        "status": _APPLIED,
        "error_message": "",
    }

    offer = await engine.build_remote_config_offer("uid1", None, reported_status)

    assert offer is not None
    assert "config.yaml" in offer.config.config_map
