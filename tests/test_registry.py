from opamp.v1 import opamp_pb2 as pb

from opampserver.registry import AgentRegistry


async def test_assigns_new_instance_uid_when_absent(repo):
    registry = AgentRegistry(repo)
    msg = pb.AgentToServer(sequence_num=1)

    instance_uid, response = await registry.process(msg)

    assert instance_uid
    assert response.agent_identification.new_instance_uid.hex() == instance_uid
    assert response.instance_uid.hex() == instance_uid


async def test_no_report_full_state_on_first_message(repo):
    registry = AgentRegistry(repo)
    msg = pb.AgentToServer(sequence_num=1)

    _, response = await registry.process(msg)

    assert not (response.flags & pb.ServerToAgentFlags_ReportFullState)


async def test_sequential_messages_do_not_trigger_report_full_state(repo):
    registry = AgentRegistry(repo)
    _, first = await registry.process(pb.AgentToServer(sequence_num=1))
    uid_bytes = first.instance_uid

    msg2 = pb.AgentToServer(instance_uid=uid_bytes, sequence_num=2)
    _, second = await registry.process(msg2)

    assert not (second.flags & pb.ServerToAgentFlags_ReportFullState)


async def test_sequence_gap_triggers_report_full_state(repo):
    registry = AgentRegistry(repo)
    _, first = await registry.process(pb.AgentToServer(sequence_num=1))
    uid_bytes = first.instance_uid

    msg_with_gap = pb.AgentToServer(instance_uid=uid_bytes, sequence_num=5)
    _, second = await registry.process(msg_with_gap)

    assert second.flags & pb.ServerToAgentFlags_ReportFullState


async def test_partial_messages_preserve_previously_reported_fields(repo):
    registry = AgentRegistry(repo)
    msg = pb.AgentToServer(sequence_num=1)
    msg.capabilities = pb.AgentCapabilities_ReportsStatus
    kv = msg.agent_description.identifying_attributes.add()
    kv.key = "service.name"
    kv.value.string_value = "collector-a"

    instance_uid, first = await registry.process(msg)

    # Second message omits agent_description entirely (per status compression) —
    # the stored value must not be clobbered.
    msg2 = pb.AgentToServer(instance_uid=first.instance_uid, sequence_num=2)
    msg2.capabilities = pb.AgentCapabilities_ReportsStatus
    await registry.process(msg2)

    agent = await repo.get_agent(instance_uid)
    assert agent.agent_description["identifying_attributes"][0]["key"] == "service.name"


async def test_request_instance_uid_flag_forces_reassignment(repo):
    registry = AgentRegistry(repo)
    _, first = await registry.process(pb.AgentToServer(sequence_num=1))
    old_uid = first.instance_uid

    msg = pb.AgentToServer(
        instance_uid=old_uid,
        sequence_num=2,
        flags=pb.AgentToServerFlags_RequestInstanceUid,
    )
    instance_uid, response = await registry.process(msg)

    assert response.HasField("agent_identification")
    assert response.agent_identification.new_instance_uid != old_uid
