"""Bind a declarative plan to the local site, then verify both physical inventories."""

from __future__ import annotations

import re
from copy import deepcopy
from itertools import combinations
from pathlib import Path, PurePosixPath

from cadence_mcp_bridge.personal_draw_connectivity import check_wiring
from cadence_mcp_bridge.personal_draw_data import (
    expand_plan,
    transform,
    validate_spec,
)
from cadence_mcp_bridge.personal_draw_data import (
    validate_plan as validate_plan,
)
from cadence_mcp_bridge.personal_draw_identity import geometry_key
from cadence_mcp_bridge.personal_draw_placement import check_placement
from cadence_mcp_bridge.personal_registration import (
    Data,
    Grant,
    Refused,
    digest,
    encode,
    read_local,
    require,
    sha,
)


def code_digest() -> str:
    """The same checker implementation must govern all revisions in a campaign."""
    files = (
        "personal_draw",
        "personal_draw_data",
        "personal_draw_connectivity",
        "personal_draw_placement",
        "personal_draw_arrays",
        "personal_draw_oa",
        "personal_draw_identity",
        "personal_campaign",
        "personal_reports",
        "personal_bindings",
        "personal_solver",
        "personal_server",
    )
    return sha({name: digest(read_local(Path(__file__).with_name(name + ".py"))) for name in files})


def check_registration(site: Data) -> None:
    validate_spec(site["drawing"])
    _bindings(site)
    # Path comparisons are lexical here. The fixed adapter must also resolve
    # the actual identities immediately before exclusively creating a copy.
    source = site["drawing_bindings"]["source_path"]
    require(type(source) is str and bool(source), "draw_source")
    for row in [source, *[d["path"] for d in site["targets"]]]:
        require(
            type(row) is str
            and row.startswith("/")
            and not row.startswith("//")
            and ".." not in row.split("/")
            and str(PurePosixPath(row)) == row
            and row != "/"
            and "\\" not in row
            and all(c.isprintable() for c in row),
            "draw_location",
        )
    paths = [PurePosixPath(source), *[PurePosixPath(x["path"]) for x in site["targets"]]]
    for a, b in combinations(paths, 2):
        require(not a.is_relative_to(b) and not b.is_relative_to(a), "draw_destination_alias")


def inputs(site: Data, site_pin: str) -> Data:
    require(sha(site) == site_pin, "site_changed")
    check_registration(site)
    # Expose only the fixed design constraints. No local paths, selectors or code.
    return dict(
        version=1,
        spec=deepcopy(site["drawing"]),
        spec_sha256=sha(site["drawing"]),
        source_sha256=site["source_sha256"],
        pack_sha256=site["geometry"]["rule_pack"],
    )


def check_novel(state: Data, candidate: Data) -> None:
    require(
        all(
            item["validated"]["geometry_sha256"] != candidate["geometry_sha256"]
            for item in state["items"]
        ),
        "draw_duplicate",
    )


def prepare(site: Data, state: Data, plan: Data, grant: Grant) -> Data:
    items = state["items"]
    require(len(items) < grant.max_revisions, "revision_limit")
    check_registration(site)
    require(grant.controls == "none" and state["case"] == "baseline", "draw_case")
    phase = state["phase"]
    require((phase == "place" and not items) or (phase == "repair" and items), "draw_phase")
    result = compile_plan(site, plan)
    if items:
        require(state["edits"] < grant.max_edits, "edit_limit")
        check_novel(state, result)
        state["edits"] += 1
    record: Data = dict(
        revision=len(items) + 1,
        case=state["case"],
        origin=phase,
        parent=len(items) or None,
        flags=[],
        plan=dict(drawing=deepcopy(plan), rule_pack=result["pack_sha256"]),
        validated=result,
    )
    items.append(record)
    return record


def _pin(value: object) -> str:
    require(
        type(value) is str and re.fullmatch("[a-f0-9]{64}", value) and value != "0" * 64,
        "draw_missing_digest",
    )
    return str(value)


def _bindings(site: Data) -> Data:
    """No master, cell, technology or destination is selected by the client."""
    spec = site["drawing"]
    approved = site["drawing_bindings"]
    require(
        approved["source_sha256"] == _pin(site["source_sha256"])
        and approved["pack_sha256"] == _pin(site["geometry"]["rule_pack"])
        and approved["spec_sha256"] == sha(spec)
        and approved["source_library"] == site["reports"]["schematic_library"]
        and approved["cell"] == site["cell"],
        "draw_scope_changed",
    )
    variants = approved["variants"]
    require(
        type(variants) is dict
        and set(variants) == {r["variant"] for r in spec["instances"].values()},
        "draw_variant_coverage",
    )
    for bank in spec.get("arrays", {}).values():
        for group in bank["groups"].values():
            for key in group["members"]:
                v = spec["instances"][key]["variant"]
                require(variants[v]["kind"] == "primitive", "draw_array_master")
        if bank["border"] is not None:
            for key in bank["border"]["members"]:
                v = spec["instances"][key]["variant"]
                require(variants[v]["kind"] == "macro", "draw_array_master")
    for data in variants.values():
        _pin(data["geometry_sha256"])
        _pin(data["parameters_sha256"])
        require(data["kind"] in {"primitive", "child", "macro"}, "draw_master_kind")
        if data["kind"] == "child":
            layout = _pin(data["layout_sha256"])
            require(
                data["mandatory"] == []
                and data["drc"]["layout_sha256"] == data["lvs"]["layout_sha256"] == layout
                and data["drc"]["verdict"] == "CLEAN"
                and data["lvs"]["verdict"] == "MATCH",
                "draw_unqualified_child",
            )
            for k in ("drc", "lvs"):
                row = data[k]
                require(
                    type(row["total"]) is int
                    and row["total"] == 0
                    and row["pack_sha256"] == approved["pack_sha256"]
                    and row["deck_sha256"] == site["deck_sha256"][k]
                    and row["runset_sha256"] == site["runset_sha256"][k],
                    "draw_unqualified_child",
                )
                _pin(row["report_sha256"])
    return dict(approved)


def compile_plan(site: Data, plan: Data) -> Data:
    """This function performs no IO and returns only structured, validated geometry."""
    try:
        spec = site["drawing"]
        result = expand_plan(spec, plan)
        trusted = _bindings(site)
        check = check_placement(spec, plan)
        wire = check_wiring(spec, result)
        require(len(encode(plan)) <= (2 << 20), "draw_size")
        return dict(
            inventory=result,
            placement=check,
            wiring=wire,
            plan_sha256=sha(plan),
            inventory_sha256=sha(result),
            geometry_sha256=geometry_key(result),
            binding_sha256=sha(trusted),
            pack_sha256=trusted["pack_sha256"],
            source_sha256=trusted["source_sha256"],
        )
    except Refused:
        raise
    except (KeyError, IndexError, TypeError, ValueError, OverflowError, AttributeError):
        raise Refused("draw_registration") from None


def _keyed(rows: object) -> Data:
    require(type(rows) is list, "draw_inventory")
    if not isinstance(rows, list):
        raise Refused("draw_inventory")
    result: Data = {}
    for row in rows:
        require(
            type(row) is dict and type(row.get("id")) is str and row["id"] not in result,
            "draw_inventory",
        )
        result[row["id"]] = row
    return result


def _compare(expected: Data, seen: Data) -> None:
    require(type(seen) is dict and set(seen) == set(expected), "draw_inventory")
    for key, rows in expected.items():
        require(
            encode(_keyed(rows)) == encode(_keyed(seen[key])),
            "draw_reopen_mismatch",
        )


def _frame(site: Data, inventory: Data) -> Data:
    """Project measured shapes into the report parser's bounded rectangle vocabulary."""
    rows = ["LY06_BEGIN|1"]
    for r in inventory["rectangles"]:
        rows.append("|".join(("LY06_RECT", r["id"], r["layer"], "drawing", *map(str, r["box"]))))
    for i in inventory["instances"]:
        item = site["drawing"]["instances"][i["id"]]
        for n, port in enumerate(item["access"]):
            box = transform(port["box"], i["at"], i["orientation"])
            rows.append(
                "|".join(("LY06_RECT", f"{i['id']}.{n}", port["layer"], "drawing", *map(str, box)))
            )
    rows.append("LY06_END|1")
    require(2 < len(rows) <= 32768, "draw_frame_size")
    return dict(complete=True, errors=[], lines=rows)


def read_drawing(site: Data, guest: Data, verified: Data, target: str, rev: int) -> Data:
    """Require observations from the save and from a separate, read-only reopen."""
    binding = _bindings(site)
    require(
        guest["separate_reopen"] is True
        and guest["created_exclusive"] is True
        and guest["target_absent_before"] is True
        and guest["copy_target"] == target
        and guest["copy_cell"] == site["cell"]
        and guest["copy_revision"] == rev
        and type(guest["copy_revision"]) is int
        and guest["saved_layout_sha256"] == _pin(guest["readback_layout_sha256"])
        and guest["plan_sha256"] == verified["plan_sha256"]
        and guest["binding_sha256"] == verified["binding_sha256"],
        "draw_destination",
    )
    require("create-clean" not in guest and "reopen-clean" not in guest, "draw_extra_frames")
    truth = verified["inventory"]
    required = {
        key: binding["variants"][r["variant"]] for key, r in site["drawing"]["instances"].items()
    }
    masters = {
        name: {k: data[k] for k in ("geometry_sha256", "parameters_sha256")}
        | ({"layout_sha256": data["layout_sha256"]} if data["kind"] == "child" else {})
        for name, data in required.items()
    }
    for origin, frame in (("saved", "create-clean"), ("reopened", "reopen-clean")):
        measured = guest[origin]
        require(
            measured["complete"] is True
            and measured["errors"] == []
            and measured["target"] == target
            and measured["cell"] == site["cell"]
            and measured["layout_sha256"] == guest["readback_layout_sha256"]
            and measured["masters"] == masters
            and measured["other_objects"] == [],
            "draw_observation",
        )
        _compare(truth, measured["inventory"])
        guest[frame] = _frame(site, measured["inventory"])
    require(
        _pin(guest["saved"]["session_sha256"]) != _pin(guest["reopened"]["session_sha256"]),
        "draw_session_reused",
    )
    return deepcopy(dict(guest["reopened"]["inventory"]))


def relate(site: Data, report: Data, measured: Data) -> None:
    """Resolve each marker against independently reopened conductors and terminal geometry."""
    shapes = [("route." + row["id"], row["layer"], row["box"]) for row in measured["rectangles"]]
    for i in measured["instances"]:
        item = site["drawing"]["instances"][i["id"]]
        for port in item["access"]:
            shapes.append(
                (
                    i["id"] + "." + port["terminal"],
                    port["layer"],
                    transform(port["box"], i["at"], i["orientation"]),
                )
            )
    for m in report["markers"]:
        a, b, c, d = m["box"]
        ids = {
            key
            for key, layer, (x, y, u, v) in shapes
            if layer == m["layer"] and max(a, x) <= min(c, u) and max(b, y) <= min(d, v)
        }
        require(ids, "draw_unknown_marker")
        m["object_ids"] = sorted(ids)
