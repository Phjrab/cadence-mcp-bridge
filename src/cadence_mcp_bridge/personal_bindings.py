"""Resolve a reviewed report row to its semantic kind before solver isolation."""

from __future__ import annotations

import re

from cadence_mcp_bridge.personal_draw_data import enclosure_layers, validate_spec
from cadence_mcp_bridge.personal_registration import Data, require

KINDS = {"spacing", "area", "width", "enclosure", "via_spacing", "short", "open"}


def drawing_layers(site: Data) -> set[str]:
    """Limit report layers to registered conductors, cuts and via enclosures."""
    if "drawing" not in site:
        return set()
    spec = site["drawing"]
    require(
        type(spec) is dict
        and type(spec.get("layers")) is dict
        and type(spec.get("vias")) is dict
        and 0 < len(spec["layers"]) <= 128
        and len(spec["vias"]) <= 128,
        "draw_report_layers",
    )
    names = set(spec["layers"])
    for via in spec["vias"].values():
        require(type(via) is dict and type(via.get("cut_layer")) is str, "draw_report_via")
        names.add(via["cut_layer"])
    if any("enclosures" in via for via in spec["vias"].values()):
        validate_spec(spec)
        names.update(enclosure_layers(spec))
    require(
        all(type(k) is str and re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,63}", k) for k in names),
        "draw_report_layer",
    )
    return names


def bindings(site: Data) -> dict[tuple[str, str], str]:
    rows = site.get("rule_bindings", [])
    require(type(rows) is list and 0 < len(rows) <= 4096, "rule_bindings_required")
    by_key: dict[tuple[str, str], str] = {}
    extra_layers = drawing_layers(site)
    for entry in rows:
        require(type(entry) is dict and set(entry) == {"name", "kind", "layer"}, "binding_schema")
        name, layer, kind = (entry[k] for k in ("name", "layer", "kind"))
        require(
            all(isinstance(x, str) for x in (name, layer, kind))
            and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}", name)
            and kind in KINDS
            and (
                layer in {"Metal1", "Metal2", "Via"}
                or layer in extra_layers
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
