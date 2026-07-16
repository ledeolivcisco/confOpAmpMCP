from fastapi.testclient import TestClient
from opamp.v1 import opamp_pb2 as pb

from opampserver.app import create_app

CONFIG_YAML = "receivers:\n  otlp: {}\n"


def _make_client(tmp_path, templates_path) -> TestClient:
    app = create_app(db_path=str(tmp_path / "admin.sqlite3"), template_path=templates_path)
    return TestClient(app)


def _register_agent_with_config(client: TestClient) -> str:
    msg = pb.AgentToServer(sequence_num=1)
    msg.capabilities = pb.AgentCapabilities_ReportsStatus | pb.AgentCapabilities_AcceptsRemoteConfig
    msg.effective_config.config_map.config_map[""].body = CONFIG_YAML.encode("utf-8")
    msg.effective_config.config_map.config_map[""].content_type = "text/yaml"

    resp = client.post(
        "/v1/opamp",
        content=msg.SerializeToString(),
        headers={"Content-Type": "application/x-protobuf"},
    )
    assert resp.status_code == 200
    s2a = pb.ServerToAgent()
    s2a.ParseFromString(resp.content)
    return s2a.instance_uid.hex()


def test_get_agent_default_returns_body_b64(tmp_path, templates_path):
    with _make_client(tmp_path, templates_path) as client:
        instance_uid = _register_agent_with_config(client)

        agent = client.get(f"/api/agents/{instance_uid}").json()
        assert "body_b64" in agent["effective_config"][""]
        assert "body" not in agent["effective_config"][""]
        assert agent["effective_config"][""]["content_type"] == "text/yaml"


def test_get_agent_decode_returns_body(tmp_path, templates_path):
    with _make_client(tmp_path, templates_path) as client:
        instance_uid = _register_agent_with_config(client)

        agent = client.get(f"/api/agents/{instance_uid}?decode=true").json()
        assert agent["effective_config"][""]["body"] == CONFIG_YAML
        assert "body_b64" not in agent["effective_config"][""]
        assert agent["effective_config"][""]["content_type"] == "text/yaml"


def test_list_agents_decode(tmp_path, templates_path):
    with _make_client(tmp_path, templates_path) as client:
        instance_uid = _register_agent_with_config(client)

        agents = client.get("/api/agents?decode=true").json()
        assert len(agents) == 1
        assert agents[0]["instance_uid"] == instance_uid
        assert agents[0]["effective_config"][""]["body"] == CONFIG_YAML


def test_get_agent_without_effective_config(tmp_path, templates_path):
    with _make_client(tmp_path, templates_path) as client:
        msg = pb.AgentToServer(sequence_num=1)
        resp = client.post(
            "/v1/opamp",
            content=msg.SerializeToString(),
            headers={"Content-Type": "application/x-protobuf"},
        )
        instance_uid = pb.ServerToAgent()
        instance_uid.ParseFromString(resp.content)
        uid = instance_uid.instance_uid.hex()

        assert client.get(f"/api/agents/{uid}").json()["effective_config"] is None
        assert client.get(f"/api/agents/{uid}?decode=true").json()["effective_config"] is None
