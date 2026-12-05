"""Pinned subprocess entry for a PSF collector site using the installed package."""

from __future__ import annotations

import json
from typing import Any

from cadence_mcp_bridge.generic_schematic_collector_site import (
    CollectorEnrollment,
    collect_enrolled,
)
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes


def exchange_enrolled(envelope: dict[str, Any]) -> dict[str, Any]:
    # The first asset comes from the site configuration verified by SchematicSite.
    # Case documents cannot supply or select this physical enrollment.
    leaf = ReportLeaf.model_validate(envelope["bindings"][0])
    enrollment = CollectorEnrollment.model_validate_json(leaf_bytes(leaf))
    return collect_enrolled(envelope, enrollment)


if __name__ == "__main__":
    print(json.dumps(exchange_enrolled(globals()["envelope"]), allow_nan=False))
