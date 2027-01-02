"""Bind a declarative plan to the local site, then verify both physical inventories."""

from __future__ import annotations

import re
from copy import deepcopy
from itertools import combinations
from pathlib import Path, PurePosixPath
from typing import Any

from cadence_mcp_bridge.layout_review import drawing_review, registration
from cadence_mcp_bridge.personal_draw_connectivity import check_terminal_metal, check_wiring
from cadence_mcp_bridge.personal_draw_data import (
    _box,
    expand_plan,
    local_geometry,
    transform,
    validate_spec,
)
from cadence_mcp_bridge.personal_draw_data import (
    validate_plan as validate_plan,
)
from cadence_mcp_bridge.personal_draw_identity import geometry_key
from cadence_mcp_bridge.personal_draw_parallel import reduction_limit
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
        "layout_review",
        "layout_power",
        "library_visibility",
        "personal_draw_data",
        "personal_draw_connectivity",
        "personal_draw_placement",
        "personal_draw_arrays",
        "personal_draw_oa",
        "personal_draw_identity",
        "personal_draw_parallel",
        "personal_draw_lvs",
        "layout_assura_reports",
        "personal_mismatch",
        "personal_campaign",
        "personal_reports",
        "personal_bindings",
        "personal_solver",
        "personal_server",
    )
    return sha({name: digest(read_local(Path(__file__).with_name(name + ".py"))) for name in files})


def check_registration(site: Data) -> None:
    validate_spec(site["drawing"])
    registration(site)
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
        design_review=result.pop("design_review"),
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


def child_connections(device: Data) -> dict[str, str]:
    """Map each physical child terminal once, even when it has multiple access windows."""
    links: dict[str, str] = {}
    for contact in device["access"]:
        term, net = contact["terminal"], contact["net"]
        require(links.setdefault(term, net) == net, "draw_child_terminal")
    require(bool(links), "draw_child_terminal")
    return links


def access_faces(device: Data, layers: Data, purpose: str) -> list[list[Any]]:
    return [[p["terminal"], layers[p["layer"]], purpose, *p["box"]] for p in device["access"]]


def check_master_geometry(
    device: Data, master: Data, bound: Data, scale: int, contacts: list[list[Any]], grid: int
) -> list[int]:
    """Verify the native outline and return it for independent OA readback."""
    box = _box(device["box"], grid)
    if "measured_box" in master:
        require(bound["kind"] == "child", "draw_oa_child")
        measured = _box(master["measured_box"])
        # Floor for lower coordinates and ceil for upper ones, including negatives.
        envelope = [x // grid * grid for x in measured[:2]]
        envelope.extend(-(-x // grid) * grid for x in measured[2:])
        require(envelope == box, "draw_oa_envelope")
        for shape in [*device["access"], *device.get("terminal_metal", [])]:
            _box(shape["box"], grid, measured)
        box = measured
    witness = dict(
        library=master["library"],
        cell=master["cell"],
        kind=bound["kind"],
        scale=scale,
        box=box,
        terminals=contacts,
    )
    require(sha(witness) == bound["geometry_sha256"], "draw_oa_master")
    return box


def _check_children(site: Data, variants: Data) -> None:
    # Compare local geometry, not the orientations and nets chosen by each parent.
    seen: dict[tuple[str, ...], tuple[object, ...]] = {}
    for device in site["drawing"]["instances"].values():
        variant = device["variant"]
        bound = variants[variant]
        if "terminal_metal" in device:
            require(bound["kind"] == "child", "draw_terminal_metal")
            check_terminal_metal(device)
        if bound["kind"] != "child":
            continue
        child_connections(device)
        identity: tuple[str, ...] = (variant,)
        if "drawing_oa" in site:
            oa = site["drawing_oa"]
            master = oa["variants"][variant]
            identity = master["library"], master["cell"]
            require(master["layout_sha256"] == bound["layout_sha256"], "draw_oa_child")
            faces = access_faces(device, oa["layers"], master["purpose"])
            check_master_geometry(
                device,
                master,
                bound,
                site["geometry"]["scale"],
                sorted(faces),
                site["drawing"]["grid"],
            )
        shape = (bound["layout_sha256"], bound["geometry_sha256"], local_geometry(device))
        require(seen.setdefault(identity, shape) == shape, "draw_child_geometry")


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
    _check_children(site, variants)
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
    if "parallel_areas" in approved:
        reduction_limit(site)
    return dict(approved)


def compile_plan(site: Data, plan: Data) -> Data:
    """Review a new plan without changing any identity in the drawing contract."""
    compiled = validate_geometry(site, plan)
    compiled["design_review"] = drawing_review(site, plan, compiled["wiring"])
    return compiled


def validate_geometry(site: Data, plan: Data) -> Data:
    """This function performs no IO and returns only structured, validated geometry."""
    try:
        spec = site["drawing"]
        result = expand_plan(spec, plan)
        trusted = _bindings(site)
        check = check_placement(spec, plan)
        if not check["symmetry_pairs"]:
            check["max_symmetry_error_dbu"] = None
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
        | (
            dict(
                layout_sha256=data["layout_sha256"],
                connections=child_connections(site["drawing"]["instances"][name]),
            )
            if data["kind"] == "child"
            else {}
        )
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
