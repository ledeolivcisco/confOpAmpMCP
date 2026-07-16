from fastapi.testclient import TestClient
from opamp.v1 import opamp_pb2 as pb

from opampserver.app import create_app


def _make_client(tmp_path, templates_path) -> TestClient:
    app = create_app(db_path=str(tmp_path / "integration.sqlite3"), template_path=templates_path)
    return TestClient(app)


def test_http_status_and_remote_config_round_trip(tmp_path, templates_path):
    with _make_client(tmp_path, templates_path) as client:
        msg = pb.AgentToServer(sequence_num=1)
        msg.capabilities = pb.AgentCapabilities_ReportsStatus | pb.AgentCapabilities_AcceptsRemoteConfig

        resp = client.post(
            "/v1/opamp",
            content=msg.SerializeToString(),
            headers={"Content-Type": "application/x-protobuf"},
        )
        assert resp.status_code == 200

        s2a = pb.ServerToAgent()
        s2a.ParseFromString(resp.content)
        assert s2a.instance_uid
        assert s2a.HasField("remote_config")

        instance_uid = s2a.instance_uid.hex()
        agents = client.get("/api/agents").json()
        assert len(agents) == 1
        assert agents[0]["instance_uid"] == instance_uid


def test_http_rejects_wrong_content_type(tmp_path, templates_path):
    with _make_client(tmp_path, templates_path) as client:
        resp = client.post("/v1/opamp", content=b"not-protobuf", headers={"Content-Type": "text/plain"})
        assert resp.status_code == 400


def test_websocket_full_flow_config_apply_then_admin_push(tmp_path, templates_path):
    with _make_client(tmp_path, templates_path) as client:
        with client.websocket_connect("/v1/opamp") as ws:
            msg = pb.AgentToServer(sequence_num=1)
            msg.capabilities = pb.AgentCapabilities_ReportsStatus | pb.AgentCapabilities_AcceptsRemoteConfig
            ws.send_bytes(msg.SerializeToString())

            s2a = pb.ServerToAgent()
            s2a.ParseFromString(ws.receive_bytes())
            instance_uid = s2a.instance_uid.hex()
            assert s2a.HasField("remote_config")

            # Report the config as applied — server should stop re-offering it.
            msg2 = pb.AgentToServer(instance_uid=s2a.instance_uid, sequence_num=2)
            msg2.capabilities = msg.capabilities
            msg2.remote_config_status.status = pb.RemoteConfigStatuses_APPLIED
            msg2.remote_config_status.last_remote_config_hash = s2a.remote_config.config_hash
            ws.send_bytes(msg2.SerializeToString())

            s2a_2 = pb.ServerToAgent()
            s2a_2.ParseFromString(ws.receive_bytes())
            assert not s2a_2.HasField("remote_config")

            # Admin sets a per-instance override — should be pushed immediately
            # over the still-open WebSocket connection.
            put_resp = client.put(
                f"/api/agents/{instance_uid}/config",
                json={"files": {"custom.yaml": {"body": "custom: true", "content_type": "text/yaml"}}},
            )
            assert put_resp.status_code == 200
            assert put_resp.json()["pushed_immediately"] is True

            s2a_3 = pb.ServerToAgent()
            s2a_3.ParseFromString(ws.receive_bytes())
            assert list(s2a_3.remote_config.config.config_map.keys()) == ["custom.yaml"]


def test_sequence_gap_over_http_sets_report_full_state(tmp_path, templates_path):
    with _make_client(tmp_path, templates_path) as client:
        msg1 = pb.AgentToServer(sequence_num=1)
        resp1 = client.post(
            "/v1/opamp", content=msg1.SerializeToString(), headers={"Content-Type": "application/x-protobuf"}
        )
        s2a1 = pb.ServerToAgent()
        s2a1.ParseFromString(resp1.content)

        msg2 = pb.AgentToServer(instance_uid=s2a1.instance_uid, sequence_num=10)
        resp2 = client.post(
            "/v1/opamp", content=msg2.SerializeToString(), headers={"Content-Type": "application/x-protobuf"}
        )
        s2a2 = pb.ServerToAgent()
        s2a2.ParseFromString(resp2.content)

        assert s2a2.flags & pb.ServerToAgentFlags_ReportFullState
