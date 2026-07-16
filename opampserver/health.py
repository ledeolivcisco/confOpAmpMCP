"""Health tree helpers.

`models.component_health_to_dict` already turns a ComponentHealth protobuf (with its
recursive `component_health_map`) into a plain nested dict via MessageToDict — no
custom recursive parsing is needed for that. What's useful on top is a flat summary
for the admin API, so operators don't have to walk the tree themselves to see what's
unhealthy.
"""
from typing import Optional


def summarize_health(health: Optional[dict]) -> dict:
    """Flattens a normalized ComponentHealth tree into an overall healthy flag plus
    a list of unhealthy sub-components (path + last_error)."""
    if not health:
        return {"healthy": None, "unhealthy_components": []}

    unhealthy: list[dict] = []

    def walk(node: dict, path: str) -> None:
        if not node.get("healthy", False):
            unhealthy.append({"path": path or "<root>", "last_error": node.get("last_error", "")})
        for name, child in (node.get("component_health_map") or {}).items():
            walk(child, f"{path}/{name}" if path else name)

    walk(health, "")
    return {"healthy": health.get("healthy", False), "unhealthy_components": unhealthy}
