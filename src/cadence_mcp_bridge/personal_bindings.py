"""Resolve a reviewed report row to its semantic kind before solver isolation."""

from __future__ import annotations

import re

from cadence_mcp_bridge.personal_registration import Data, require

KINDS = {"spacing", "area", "width", "enclosure", "via_spacing", "short", "open"}


def bindings(site: Data) -> dict[tuple[str, str], str]:
    rows = site.get("rule_bindings", [])
    require(type(rows) is list and 0 < len(rows) <= 4096, "rule_bindings_required")
    by_key: dict[tuple[str, str], str] = {}
    for entry in rows:
        require(type(entry) is dict and set(entry) == {"name", "kind", "layer"}, "binding_schema")
        name, layer, kind = (entry[k] for k in ("name", "layer", "kind"))
        require(
            all(isinstance(x, str) for x in (name, layer, kind))
            and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}", name)
            and kind in KINDS
            and (
                layer in {"Metal1", "Metal2", "Via"}
                or (
                    "schematic" in site
                    and kind in ("area", "width")
                    and layer
                    in site.get("geometry", {})
                    .get("rules", {})
                    .get("bulk_areas" if kind == "area" else "well_widths", {})
                )
            ),
            "binding_value",
        )
        require((name, layer) not in by_key, "duplicate_binding")
        by_key[name, layer] = kind
    reported = site["reports"].get("rule_layers")
    require(
        type(reported) is list
        and len(reported) == len(by_key)
        and {(r["rule_id"], r["layer"]) for r in reported} == set(by_key),
        "report_binding_mismatch",
    )
    return by_key


def semantic_markers(site: Data, report: Data) -> list[Data]:
    lookup = bindings(site)
    result = []
    for m in report["markers"]:
        key = m["rule"], m["layer"]
        require(key in lookup, "unregistered_rule")
        result.append(dict(rule=lookup[key], layer=m["layer"], box=m["box"]))
    return result
