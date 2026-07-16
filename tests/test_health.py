from opampserver.health import summarize_health


def test_summarize_health_none():
    assert summarize_health(None) == {"healthy": None, "unhealthy_components": []}


def test_summarize_health_all_healthy():
    health = {"healthy": True, "component_health_map": {"receiver:otlp": {"healthy": True}}}

    summary = summarize_health(health)

    assert summary["healthy"] is True
    assert summary["unhealthy_components"] == []


def test_summarize_health_nested_unhealthy_component():
    health = {
        "healthy": True,
        "component_health_map": {
            "receiver:otlp": {"last_error": "connection refused"},
            "exporter:otlp": {"healthy": True},
        },
    }

    summary = summarize_health(health)

    assert summary["healthy"] is True
    assert summary["unhealthy_components"] == [
        {"path": "receiver:otlp", "last_error": "connection refused"}
    ]
