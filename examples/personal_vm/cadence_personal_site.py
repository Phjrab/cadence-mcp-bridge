"""Local teaching fixture. No networking, executable payloads or native job interface."""

from __future__ import annotations

import base64
import json
import sys
import zlib
from pathlib import Path
from uuid import UUID

from cadence_mcp_bridge import personal_oa, personal_routing
from cadence_mcp_bridge.personal_registration import (
    Data,
    Grant,
    digest,
    encode,
    read_local,
    require,
    reserve,
    sha,
)

_FOLDER = "toy-personal-vm"
_STEPS = ("oa", "drc", "lvs", "repeat-drc", "repeat-lvs")
_REQUEST = {
    "kind",
    "revision",
    "operation",
    "parent",
    "start",
    "seconds",
    "max_revisions",
    "max_checks",
    "max_bytes",
    "check_seconds",
    "layout_sha256",
    "plan",
    "mandatory_failures",
    "create",
    "reopen",
    "expected",
    "drc",
}


def _fixture() -> Data:
    """Everything here is invented. Coordinates are counts in a toy grid."""
    devices: Data = {}
    for name, high in (("FigA", False), ("FigB", True)):
        rail = "North" if high else "South"
        devices[name] = {
            "kind": "pmos" if high else "nmos",
            "master": "ToyUpper" if high else "ToyLower",
            "parameters": [{"name": "style", "kind": "string", "value": "Toy"}],
            "bounds": [-10, -4, 32, 22],
            "orient": "MY" if high else "R0",
            "pins": {
                "D": [4, 10, 8, 18],
                "G": [14, 0, 18, 4],
                "S": [24, 10, 28, 18],
                "B": [-6, 10, -2, 18],
            },
            "terminals": {"D": "Echo", "G": "Ask", "S": rail, "B": rail},
        }
    schematic: Data = {
        "devices": devices,
        "power": "North",
        "ground": "South",
        "ports": {"Ask": "input", "Echo": "output", "North": "inputOutput", "South": "inputOutput"},
    }
    source = sha(schematic)
    bindings = [
        {"name": name, "layer": layer, "kind": kind}
        for name, layer, kind in (
            ("ToyClearance", "Metal1", "spacing"),
            ("ToyFootprint", "Metal1", "area"),
            ("ToyBreadth", "Metal1", "width"),
            ("ToyUpperGap", "Metal2", "spacing"),
            ("ToyUpperArea", "Metal2", "area"),
            ("ToyUpperWidth", "Metal2", "width"),
            ("ToyOverlap", "Via", "enclosure"),
            ("ToyCutGap", "Via", "via_spacing"),
            ("ToyBridge", "Metal2", "short"),
            ("ToyBreak", "Metal1", "open"),
        )
    ]
    rules = {
        "grid": 1,
        "device_gap": 10,
        "Metal1": {"width": 4, "gap": 4, "area": 48},
        "Metal2": {"width": 6, "gap": 4, "area": 72},
        "via": {"cut": 4, "gap": 6, "enclosure": 2},
    }
    pack = sha([rules, bindings])
    cell = "ToyCell"
    return {
        "cell": cell,
        "source_sha256": source,
        "schematic": {**schematic, "source_sha256": source},
        "targets": [{"library": "ToyCopy01", "path": "/fictional/new/ToyCopy01"}],
        "geometry": {
            "scale": 100,
            "technology": "ToyParts",
            "technology_path": "/fictional/kit/ToyParts",
            "via_name": "ToyLink",
            "rule_pack": pack,
            "rules": rules,
        },
        "deck_sha256": {k: sha(["toy closure", k, pack]) for k in ("drc", "lvs")},
        "runset_sha256": {k: sha(["toy settings", k, source]) for k in ("drc", "lvs")},
        "rule_bindings": bindings,
        "reports": {
            "cell": cell,
            "schematic_library": "ToyDiagram",
            "layout_prefix": "ToyCopy",
            "dbu_per_um": 100,
            "source_sha256": source,
            "pack_sha256": pack,
            "drc_rows": len(bindings),
            "rule_layers": [
                {"row": i, "rule_id": b["name"], "layer": b["layer"]}
                for i, b in enumerate(bindings, 1)
            ],
            "cdf_fields": [{"name": "style", "kind": "string"}],
        },
    }


def site() -> Data:
    """Read only this exercise's fixed local file and refuse foreign designs."""
    data = json.loads(read_local(Path.cwd() / _FOLDER / "site.json"))
    require(type(data) is dict and sha(data) == sha(_fixture()), "toy_site_only")
    return dict(data)


def _grant(s: Data) -> Grant:
    return Grant(
        campaign="ToyOnly",
        adapter_sha256=digest(read_local(Path(__file__).absolute())),
        site_sha256=sha(s),
        max_revisions=1,
        max_checks=4,
        max_bytes=1 << 20,
        seconds=3600,
        check_seconds=120,
        max_edits=1,
        controls="none",
        current_capacity="UNVERIFIED",
    )


def prepare() -> None:
    """Run once in a fresh directory. Only the human can switch the profile on."""
    folder = Path.cwd() / _FOLDER
    folder.mkdir(mode=0o700)
    reserve(folder / "site.json", _fixture())
    reserve(folder / "registration.json", _grant(site()).model_dump())
    with (folder / "personal.toml").open("x", encoding="ascii") as handle:
        handle.write("experimental_personal_vm = false\n")


def _transcript(cfg: Data, target: str, kind: str) -> dict[str, str]:
    """Handwritten control cases for the public reader. No vendor files."""
    cell = cfg["cell"]
    if kind == "drc":
        rules = cfg["rule_layers"]
        table = "".join(f"({r['row']}) {r['rule_id']}: toy check 0 0\n" for r in rules)
        stats = "cpu: 1 elapsed: 1 virtual: 1M task sum: 1\n" * len(rules)
        output = (
            f"Library Name : {target}\nCell Name : {cell}\nView Name : layout\n"
            "Finished running rules.\naveng terminated normally\n"
            "Creating Error Database Toy\nRule Message FlatCount RealCount\n---\n"
            f"{table}---\nTotal errors: 0 0\nFinished creating Error Database\n"
            "Assura terminated normally\n"
        )
        summary = (
            "Assura Summary Report\nTime Summary - Database\nTime Summary - Rules\n"
            f"{stats}Run Summary\nTotal cells checked = 1\nTotal rules checked = {len(rules)}\n"
            "End of Summary Report\n"
        )
        files = {".sum": summary, ".err": ""}
    else:
        require(kind == "lvs", "toy_check_only")
        ref = f"{cell} schematic {cfg['schematic_library']}"
        copy = f"{cell} layout {target}"
        match = "Schematic and Layout Match\n"
        output = (
            "aveng terminated normally\nTotal errors: 0 0\navnx terminated normally\n"
            f"Top cell {ref} vs {copy}\n{match}Assura LVS terminated normally.\n"
            "Assura terminated normally\n"
        )
        files = {
            ".csm": f"Schematic | Layout | Status\n---\n{ref} | {copy} | matched\n{match}",
            ".cls": match,
        }
    return {**files, "assura.stdout": output, "assura.stderr": ""}


def _evidence(s: Data, target: str, kind: str, layout: str, streams: dict[str, str]) -> Data:
    """Pair each invented original with its projection. Leave the verdict to the reader."""
    captured, files, inventory, signals, shapes = [], [], [], [], []
    for role, text in streams.items():
        raw, rows = text.encode("ascii"), text.splitlines()
        size = len(raw)
        inventory.append(dict(role=role, size=size, kind="regular"))
        if role.startswith("."):
            info = dict(ext=role, size=size, sha256=digest(raw))
            files.append(info)
            projection = zlib.compress(raw.removesuffix(b"\n"))
            captured.append(
                dict(
                    **info,
                    binary=False,
                    complete_projection=True,
                    line_count=len(rows),
                    redacted_lines=0,
                    masked_zlib_b64=base64.b64encode(projection).decode("ascii"),
                )
            )
        else:
            shapes.append(dict(role=role, tail_truncated=False, tail_lines=len(rows)))
        if role.startswith("assura.") or role == ".err":
            signals.append(
                dict(
                    role=role,
                    size=size,
                    text=True,
                    line_count=len(rows),
                    projected_count=len(rows),
                    lines=[[i, line] for i, line in enumerate(rows, 1)],
                )
            )
    common = dict(kind=kind, expected_pair_present=True, native_verdict=None)
    runset = s["runset_sha256"][kind]
    return dict(
        signals=signals,
        retained_inventory=inventory,
        failure_classes=[],
        reports=dict(
            **common,
            process_completed=True,
            working_copy=target,
            failure_classes=[],
            original_rsf_sha256=runset,
            rsf_sha256=sha([target, runset]),
            native_files=files,
        ),
        capture=dict(**common, native_files=captured, log_shapes=shapes),
        registered_input=dict(
            target=target,
            kind=kind,
            cell=s["cell"],
            source_sha256=s["source_sha256"],
            pack_sha256=s["geometry"]["rule_pack"],
            layout_sha256=layout,
            runset_sha256=runset,
            closure_sha256=s["deck_sha256"][kind],
            binding_sha256=sha(s["rule_bindings"]),
            map_sha256=sha(s["targets"]),
            input_bundle_sha256=sha([s, layout, kind]),
        ),
    )


def _frame(rows: list[str]) -> Data:
    return dict(complete=True, errors=[], lines=["LY06_BEGIN|1", *rows, "LY06_END|1"])


def execute(request: Data) -> Data:
    """Model one deterministic clean sequence in memory. Never run supplied code."""
    require(set(request) == _REQUEST and request["kind"] in _STEPS, "toy_request")
    s = site()
    grant = _grant(s)
    step = _STEPS.index(request["kind"])
    require(
        str(UUID(request["operation"], version=4)) == request["operation"]
        and request["revision"] == 1
        and request["parent"] is None
        and not request["mandatory_failures"]
        and all(request[k] == v for k, v in grant.model_dump().items() if k in _REQUEST),
        "toy_scope",
    )
    plan = personal_routing.plan(s)
    create, reopen, rows = personal_oa.render(s, plan, 1)
    require(
        sha(request["plan"]) == sha(plan)
        and (request["create"], request["reopen"], request["expected"]) == (create, reopen, rows),
        "toy_plan",
    )
    # Round-trip an inventory, never interpret the rendered programs or open their paths.
    saved = encode(sorted(rows))
    layout = digest(saved)
    require(request["layout_sha256"] == (layout if step else None), "toy_layout")
    target = s["targets"][0]["library"]
    source = {"source_sha256": s["source_sha256"]}
    pins = {
        f"{name}_sha256": sha(["toy", name])
        for name in ("technology_tree", "ordinary", "include", "fixed_kit")
    }
    guest: Data = dict(
        synthetic=True,
        state="complete",
        outcome="process_completed",
        stable=True,
        source_preserved=True,
        backup_verified=True,
        previous_preserved=True,
        existing_inputs_preserved=True,
        job_pages_preserved=True,
        older_campaigns_unchanged=True,
        backup_sha256=sha(source),
        pins_before=pins,
        pins_after=pins,
        target_before=source,
        target_after=source,
        coordination=dict(own_descriptor_released=True, exclusive_lock=True),
        custody_before_sha256=layout,
        custody_after_sha256=layout,
        assura_runs=int(step > 0),
        layout_writes=int(step == 0),
    )
    used = len(saved)
    if not step:
        guest.update(
            separate_reopen=True,
            saved_layout_sha256=layout,
            readback_layout_sha256=layout,
            **{"create-clean": _frame(rows), "reopen-clean": _frame(json.loads(saved))},
        )
    else:
        # Count only the bytes of this example's simulated saved inventory and reports.
        for name in _STEPS[1 : step + 1]:
            kind = name.removeprefix("repeat-")
            streams = _transcript(s["reports"], target, kind)
            size = sum(len(v.encode("ascii")) for v in streams.values())
            used += size
        if kind == "lvs":
            drc = request["drc"]
            require(
                drc["complete"] is True and drc["verdict"] == "CLEAN" and drc["total"] == 0,
                "toy_drc_required",
            )
        guest.update(_evidence(s, target, kind, layout, streams))
        guest["monitor"] = dict(
            seconds_limit=grant.check_seconds,
            reaped=True,
            time_stop=False,
            disk_stop=False,
            samples=[[1, size]],
            elapsed_sec=1,
            bytes_limit=grant.max_bytes,
            max_job_bytes=size,
        )
    require(used < grant.max_bytes, "toy_disk")
    guest.update(
        total_dedicated_charge=used,
        total_volume_decrease=used,
        actual_remaining=grant.max_bytes - used,
    )
    return dict(
        operation=request["operation"],
        host_stable=True,
        registered_bindings_preserved=True,
        local_gate={"released": True},
        global_check_count=step,
        global_revision_count=1,
        target=target,
        rc=0,
        guest=guest,
    )


if __name__ == "__main__":
    if sys.argv[1:] != ["--prepare-example"] or not sys.flags.isolated or sys.flags.optimize:
        raise SystemExit("Use python -I -B -m cadence_personal_site --prepare-example")
    prepare()
