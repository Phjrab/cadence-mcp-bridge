"""Private-to-tests rule inputs for the existing synthetic service and receipt oracles."""

import json
from pathlib import Path
from typing import Any

from cadence_mcp_bridge.layout_rules import LayoutRulePack
from cadence_mcp_bridge.layout_service import LayoutProvider, LayoutService

EXAMPLE = Path(__file__).resolve().parents[2] / "docs/examples/layout/synthetic-rule-pack-v1.json"


def fixture_rules() -> LayoutRulePack:
    # Preserve the existing independent coordinate oracles and their LPP spellings.
    document = json.loads(EXAMPLE.read_bytes())
    layers = [
        {"layer": name, "purpose": purpose}
        for name, purpose in (
            ("M1", "drawing"),
            ("metal1", "drawing"),
            ("metal1", "pin"),
            ("Metal1", "drawing"),
        )
    ]
    document["observed"].update(
        dbu_per_um=1000, manufacturing_grid_um="0.005", layers=layers, vias=[], pcells=[]
    )
    document["rules"] = [
        dict(
            document["rules"][0],
            id=f"mock-{i}",
            layers=[row["layer"], row["purpose"]],
            value_um="0.005",
        )
        for i, row in enumerate(layers)
    ]
    return LayoutRulePack.model_validate_json(json.dumps(document))


def fixture_service(provider: LayoutProvider, **kwargs: Any) -> LayoutService:
    return LayoutService(provider, rule_loader=fixture_rules, **kwargs)
