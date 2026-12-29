"""Validate retained paired projections from a registered personal worker.

The adapter supplies authenticated guest records. This reader has no file,
command or network interface. A masked projection cannot re-create an original.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import zlib
from collections import Counter
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field

from cadence_mcp_bridge import layout_assura_reports as ar
from cadence_mcp_bridge import personal_mismatch, personal_routing
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_models import ZERO_DIGEST
from cadence_mcp_bridge.layout_reports import REPORT_LIMIT, _um
from cadence_mcp_bridge.personal_bindings import drawing_layers
from cadence_mcp_bridge.personal_draw_parallel import reduction_limit
from cadence_mcp_bridge.variable_contracts import BindingName, Digest, VariableModel

_Record = dict[str, Any]
_Box = tuple[int, int, int, int]


class _Field(VariableModel):
    name: BindingName
    kind: Literal["string", "pm"]


class _Site(VariableModel):
    cell: BindingName
    schematic_library: BindingName
    layout_prefix: BindingName
    dbu_per_um: Annotated[int, Field(gt=0, le=1_000_000_000)]
    drc_rows: Annotated[int, Field(gt=0, le=32768)]
    rule_layers: Annotated[tuple[ar.AssuraRuleLayer, ...], Field(max_length=4096)]
    source_sha256: Digest
    pack_sha256: Digest
    cdf_fields: Annotated[tuple[_Field, ...], Field(max_length=32)]
    parallel_area_model: BindingName | None = None


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("unverified_personal_report")


def _fingerprint(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _pin(value: str) -> str:
    _require(value != ZERO_DIGEST and re.fullmatch("[a-f0-9]{64}", value) is not None)
    return value


def _one(rows: list[_Record], key: str, value: str) -> _Record:
    (row,) = (r for r in rows if r[key] == value)
    return row


def _clean(lines: list[str]) -> list[str]:
    _require(len(lines) <= 32768 and sum(map(len, lines)) <= 2 * REPORT_LIMIT)
    _require(all(re.fullmatch(r"[\x20-\x7e\t]{0,4096}", s) for s in lines))
    return [" ".join(s.split()) for s in lines if s.strip()]


def _size(g: _Record, role: str, size: int) -> None:
    item = _one(g["retained_inventory"], "role", role)
    _require(type(size) is int and 0 <= size <= 2 * REPORT_LIMIT)
    _require(item["kind"] == "regular" and item["size"] == size)


def _stream(g: _Record, role: str) -> list[str]:
    signal = _one(g["signals"], "role", role)
    shape = _one(g["capture"]["log_shapes"], "role", role)
    _size(g, role, signal["size"])
    rows = signal["lines"]
    _require(signal["text"] is True and shape["tail_truncated"] is False)
    _require(len(rows) == signal["line_count"] == signal["projected_count"] == shape["tail_lines"])
    _require(all(type(i) is int and i == index for index, (i, _) in enumerate(rows, 1)))
    if role == "assura.stderr":
        _require(signal["size"] == 0 and rows == [])
    else:
        _require(signal["size"] > 0 and bool(rows))
    return _clean([line for _, line in rows])


def _file(g: _Record, ext: str) -> list[str]:
    record = _one(g["capture"]["native_files"], "ext", ext)
    paired = _one(g["reports"]["native_files"], "ext", ext)
    size = record["size"]
    _size(g, ext, size)
    _require(size == paired["size"] and size <= REPORT_LIMIT)
    _require(record["complete_projection"] is True and record["binary"] is False)
    digest = _pin(record["sha256"])
    # Large masked summaries can lack an independent file digest in the manifest.
    if ext != ".sum" or "sha256" in paired:
        _require(digest == paired["sha256"])
    encoded = record["masked_zlib_b64"]
    _require(type(encoded) is str and 0 < len(encoded) <= 2 * REPORT_LIMIT)
    stream = zlib.decompressobj()
    raw = stream.decompress(base64.b64decode(encoded, validate=True), REPORT_LIMIT + 1)
    _require(len(raw) <= REPORT_LIMIT and stream.eof and not stream.unused_data)
    rows = raw.decode("ascii").split("\n") if raw else []
    _require(len(rows) == record["line_count"])
    masked = rows.count("[redacted]")
    _require(masked == record["redacted_lines"])
    if size == 0:
        _require(ext == ".err" and not raw and digest == hashlib.sha256(b"").hexdigest())
    else:
        _require(bool(raw.strip()) and digest != hashlib.sha256(b"").hexdigest())
        if not masked:
            # The line projection drops the final LF.
            _require(size == len(raw) + 1 and hashlib.sha256(raw + b"\n").hexdigest() == digest)
        else:
            _require(ext in (".sum", ".err") and len(raw) <= size)
    if ext == ".err":
        signal = _one(g["signals"], "role", ext)
        _require(signal["size"] == size and signal["line_count"] == len(rows))
        _require(signal["text"] is True and signal["projected_count"] == len(signal["lines"]))
        previous = 0
        for index, line in signal["lines"]:
            _require(type(index) is int and previous < index <= len(rows))
            _require(line.split() == rows[index - 1].split())
            previous = index
    return _clean(rows)


def _readback(oa: _Record, layout: str) -> list[list[str]]:
    _require(
        oa["stable"] is True and oa["state"] == "complete" and oa["previous_preserved"] is True
    )
    _require(oa["separate_reopen"] is True and oa["saved_layout_sha256"] == layout)
    _require(oa["readback_layout_sha256"] == layout)
    frames = []
    for action in ("create-clean", "reopen-clean"):
        item = oa[action]
        _require(item["complete"] is True and item["errors"] == [])
        lines = item["lines"]
        _require(lines[0] == "LY06_BEGIN|1" and lines[-1] == "LY06_END|1")
        _require(2 < len(lines) <= 32768 and all(len(row) <= 4096 for row in lines))
        frames.append(lines[1:-1])
    _require(sorted(frames[0]) == sorted(frames[1]))
    return [line.split("|") for line in frames[1]]


def _box(values: list[str]) -> _Box:
    a, b, c, d = (int(x) for x in values)
    _require(-2147483647 <= a < c <= 2147483647 and -2147483647 <= b < d <= 2147483647)
    return a, b, c, d


def _coordinate(text: str, prefix: str, scale: int) -> _Box:
    _require(text.startswith(prefix))
    values = text[len(prefix) :].split()
    _require(all(re.fullmatch(ar._NUMBER, x) for x in values))
    return _box([str(_um(x, scale)) for x in values])


def _terminal(
    cfg: _Site,
    rows: list[list[str]],
    block: list[str],
    layer: str,
    world: _Box,
    contacts: list[_Record] | None = None,
) -> str:
    # The display includes duplicated, ordered CDF assignments. Resolve the
    # instance independently by master, then compare both assignments exactly.
    _require(block[2].startswith("Cell Name : ") and bool(cfg.cdf_fields))
    name, view, library, *args = block[2].removeprefix("Cell Name : ").split()
    _require(view == "layout" and re.fullmatch(ar._NAME, name) is not None)
    _require(re.fullmatch(ar._NAME, library) is not None)
    local = _coordinate(block[9], "1 X ", cfg.dbu_per_um)
    matches = []
    for r in rows:
        if r[0] != "LY06_INSTANCE" or r[2:4] != [library, name]:
            continue
        _require(len(r) == 11 and r[4] in ("R0", "MY"))
        a, b, c, d = local
        if r[4] == "MY":
            a, c = -c, -a
        x, y = int(r[5]), int(r[6])
        if world == (a + x, b + y, c + x, d + y):
            matches.append(r)
    (inst,) = matches
    expected = []
    for spec in cfg.cdf_fields:
        (value,) = (r[3] for r in rows if r[:3] == ["LY06_CDF", inst[1], spec.name])
        if spec.kind == "string":
            text = json.dumps(value)
        else:
            _require(re.fullmatch(r"[0-9]{1,18}", value) is not None)
            metres = Decimal(value).scaleb(-12)
            text = format(float(metres), "g")
            _require(Decimal(text) == metres)
        assignment = f"{spec.name}={text}"
        _require(ar._PARAMETER.fullmatch(assignment) is not None)
        expected.extend([assignment, assignment])
    _require(args == expected)
    left, bottom, right, top = _box(inst[7:])
    _require(left <= world[0] and bottom <= world[1] and right >= world[2] and top >= world[3])
    terms = [r for r in rows if r[:2] == ["LY06_TERM", inst[1]]]
    _require(len({r[2] for r in terms}) == len(terms))
    if contacts is not None:
        (contact,) = (v for v in contacts if v["layer"] == layer and v["instance"] == inst[1])
        _require(list(world) == contact["original"])
        (body,) = (_box(t[3:]) for t in terms if t[2] == "B")
        _require(all(world[k] <= body[k] < body[k + 2] <= world[k + 2] for k in (0, 1)))
    else:
        _require(any(r[0] == "LY06_RECT" and r[2:4] == [layer, "drawing"] for r in rows))
        _require(sum(_box(r[3:]) == world for r in terms) == 1)
    return inst[1]


def _layer_boxes(layer: str, rows: list[list[str]], multilayer: bool) -> list[_Box]:
    return [
        _box(r[-4:])
        for r in rows
        if (r[0] == "LY06_RECT" and r[2:4] == [layer, "drawing"])
        or (
            multilayer
            and r[0] == "LY06_VIA"
            and len(r) == 10
            and layer in ("Via", "Metal1", "Metal2")
        )
    ]


def _top_shapes(lines: list[str], envelope: _Box, scale: int, rects: list[_Box]) -> list[_Box]:
    boxes = [_coordinate(line, f"{i} X ", scale) for i, line in enumerate(lines, 1)]
    _require(
        envelope
        == (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )
    )
    # An intersection with the combined boundary does not establish a
    # corresponding shape for every individual marker.
    for a, b, c, d in boxes:
        _require(any(x <= c and y <= d and u >= a and v >= b for x, y, u, v in rects))
    return boxes


def _markers(
    cfg: _Site,
    tag: str,
    rows: list[list[str]],
    output: list[str],
    errors: list[str],
    *,
    multilayer: bool = False,
    contacts: list[_Record] | None = None,
) -> list[_Record]:
    grouped: dict[int, int] = {}
    active = ar._count_rows(
        tag,
        cfg.cell,
        cfg.drc_rows,
        cfg.rule_layers,
        output,
        repeated=True,
        grouped=grouped if multilayer and contacts else None,
    )
    counts = Counter(rule.row for rule, _ in active)
    blocks = [line for line in errors if not ar._SEPARATOR.fullmatch(line)]
    _require(bool(active) or not errors)
    target = f"Cell Name : {cfg.cell} layout {tag}"
    markers: list[_Record] = []
    geometry: dict[str, list[_Box]] = {}
    seen = set()
    index = offset = 0
    while index < len(active):
        rule, message = active[index]
        copies = grouped.get(rule.row, 1)
        _require(offset + 10 <= len(blocks))
        size = 1
        if blocks[offset + 1] != f"Real Error Count : 1; Flat Error Count : {copies}":
            # A top-cell group consumes the entire contiguous rule run.
            # A shared child error still has one real row, regardless of copies.
            size = counts[rule.row]
            _require(
                size >= 2
                and copies == 1
                and blocks[offset + 2] == target
                and active[index : index + size] == [(rule, message)] * size
            )
        block = blocks[offset : offset + 9 + size]
        _require(len(block) == 9 + size)
        index += size
        offset += len(block)
        _require(block[0].startswith(f"Rule No. {rule.row} : {message}"))
        _require(block[1] == f"Real Error Count : {size}; Flat Error Count : {size * copies}")
        _require(
            block[3:6]
            == [
                "Cell Errors Real Errors Cell Placements Environments",
                f"{size} {size} {copies} 1",
                "[redacted]",
            ]
        )
        _require(block[7:9] == ["Shape Environments Status & Error Marker", "1 X1 Y1 X2 Y2"])
        box = _coordinate(block[6], f"1 {copies} ", cfg.dbu_per_um)
        bulk = any(b["layer"] == rule.layer for b in contacts or [])
        if copies > 1:
            _require(bulk and block[2] != target)
            name, view, lib, *_ = block[2].removeprefix("Cell Name : ").split()
            instances = [r[1] for r in rows if r[0] == "LY06_INSTANCE" and r[2:4] == [lib, name]]
            _require(view == "layout" and len(set(instances)) == len(instances) == copies)
            worlds = []
            for inst in instances:
                (contact,) = (
                    b for b in contacts or [] if b["layer"] == rule.layer and b["instance"] == inst
                )
                x, y, u, v = contact["original"]
                world = (x, y, u, v)
                _require(_terminal(cfg, rows, block, rule.layer, world, contacts) == inst)
                _require((rule.row, world) not in seen)
                seen.add((rule.row, world))
                worlds.append(world)
                markers.append(
                    dict(
                        layer=rule.layer,
                        rule=rule.rule_id,
                        box=list(world),
                        instance=inst,
                        object_ids=[inst + ".B"],
                    )
                )
            _require(box in worlds)
            continue
        instance: str | None = None
        if block[2] == target:
            _require(not bulk)
            if rule.layer not in geometry:
                geometry[rule.layer] = _layer_boxes(rule.layer, rows, multilayer)
            shapes = _top_shapes(block[9:], box, cfg.dbu_per_um, geometry[rule.layer])
        else:
            _require(bulk or (counts[rule.row] == 1 and (not multilayer or rule.layer == "Metal1")))
            instance = _terminal(cfg, rows, block, rule.layer, box, contacts if bulk else None)
            shapes = [box]
        for shape in shapes:
            identity = rule.row, shape
            _require(identity not in seen)
            seen.add(identity)
            marker: _Record = {"layer": rule.layer, "rule": rule.rule_id, "box": list(shape)}
            if bulk and instance is not None:
                marker["instance"] = instance
                marker["object_ids"] = [instance + ".B"]
            markers.append(marker)
    _require(
        offset == len(blocks) and len(markers) == len(active) + sum(n - 1 for n in grouped.values())
    )
    return markers


def _completed(g: _Record, kind: str, tag: str) -> None:
    _require(
        g["state"] == "complete" and g["outcome"] == "process_completed" and not g.get("blocked")
    )
    _require(type(g["assura_runs"]) is int and g["assura_runs"] == 1 and g["layout_writes"] == 0)
    for key in (
        "stable",
        "previous_preserved",
        "source_preserved",
        "existing_inputs_preserved",
        "backup_verified",
        "job_pages_preserved",
    ):
        _require(g[key] is True)
    _require(g["coordination"]["own_descriptor_released"] is True)
    _require(g["coordination"]["exclusive_lock"] is True)
    _require(_pin(g["custody_before_sha256"]) == g["custody_after_sha256"])
    monitor = g["monitor"]
    _require(monitor["reaped"] is True and monitor["disk_stop"] is monitor["time_stop"] is False)
    _require(0 <= monitor["elapsed_sec"] < monitor["seconds_limit"] and bool(monitor["samples"]))
    _require(0 < monitor["max_job_bytes"] <= monitor["bytes_limit"])
    report = g["reports"]
    _require(report["process_completed"] is True and report["working_copy"] == tag)
    _require(report["failure_classes"] == g["failure_classes"])
    # These are keyword hits in the masked stream. Require independently
    # framed, ordered normal termination of every stage before any verdict.
    _require(set(report["failure_classes"]) <= {"ABORT", "ERROR"})
    for projection in (report, g["capture"]):
        _require(projection["kind"] == kind and projection["expected_pair_present"] is True)
        _require(len(projection["native_files"]) == 2 and projection["native_verdict"] is None)


def _array_reduction_limit(drawing: _Record, model: str) -> int:
    """Each side can merge at most n-1 pairs per registered array group."""
    _require(model.lower() != "mos")
    pairs = 0
    seen: set[str] = set()
    for array in drawing["arrays"].values():
        for group in array["groups"].values():
            members = group["members"]
            _require(type(members) is list and 1 <= len(members) <= 256)
            _require(all(type(member) is str and member for member in members))
            _require(len(set(members)) == len(members) and seen.isdisjoint(members))
            seen.update(members)
            pairs += len(members) - 1
    _require(0 < pairs <= 256)
    # The reduction log carries one device type and no group identifier.
    variants = {drawing["instances"][name]["variant"] for name in seen}
    _require(len(variants) == 1 and all(type(v) is str and v for v in variants))
    return 2 * pairs


def _parent_summary(
    site: _Record,
    output: list[str],
    summary: list[str],
    detail: list[str],
    revision: int,
    target_library: str,
) -> list[str]:
    """Account for every hierarchical match before parsing the final top-cell row."""
    comparisons = [i for i, line in enumerate(output) if re.match(r"(?i)comparing\b", line)]
    if not comparisons and not any(
        b["kind"] == "child" for b in site.get("drawing_bindings", {}).get("variants", {}).values()
    ):
        return summary

    # The log may flatten some children. Each explicit comparison must have
    # exactly one matching row, in order, and a separately qualified master.
    from cadence_mcp_bridge.personal_draw import check_registration
    from cadence_mcp_bridge.personal_draw_oa import _name, _parameters, _target

    if comparisons:
        target, _ = _target(site, revision)
        _require(target.library == target_library)
    else:
        check_registration(site)
    binding = site["drawing_bindings"]
    cfg = site["reports"]
    _require(
        cfg["cell"] == site["cell"]
        and cfg["source_sha256"] == binding["source_sha256"]
        and cfg["pack_sha256"] == binding["pack_sha256"]
    )
    approved: dict[str, str] = {}
    for key, bound in binding["variants"].items():
        if bound["kind"] == "child":
            master = site["drawing_oa"]["variants"][key]
            _parameters(master, bound)
            cell, library = _name(master["cell"]), _name(master["library"])
            _require(cell != cfg["cell"] and library != binding["source_library"])
            source = f"{cell} schematic {binding['source_library']}"
            layout = f"{cell} layout {library}"
            _require(approved.setdefault(source, layout) == layout)

    count = len(comparisons)
    top = ar._position(output, r"Top cell .+")
    if not comparisons:
        return summary
    _, extract, _, _ = ar._termination(output, lvs=True)
    _require(extract < comparisons[0])
    _require(0 < count <= len(approved) and comparisons == list(range(top - count, top)))
    _require(len(summary) == count + 4 and detail == ["Schematic and Layout Match"])
    for index, row in zip(comparisons, summary[2 : 2 + count], strict=True):
        source, layout, status = ar._csm_columns(row)
        _require(status == "matched" and approved.pop(source) == layout)
        _require(output[index] == f"Comparing {source} vs {layout}")
    # The unmodified projections, including child rows, remain in the digest.
    return summary[:2] + summary[2 + count :]


def parse(
    site: _Record,
    guest: _Record,
    readback: _Record,
    kind: str,
    revision: int,
    *,
    drawing: bool = False,
) -> _Record:
    """Only the trusted adapter may supply the site and authenticated records."""
    try:
        cfg = _Site.model_validate_json(json.dumps(site["reports"]))
        _require(kind in ("drc", "lvs") and type(revision) is int and 1 <= revision <= 99)
        _require(len({r.name for r in cfg.cdf_fields}) == len(cfg.cdf_fields))
        _require(len({r.row for r in cfg.rule_layers}) == len(cfg.rule_layers))
        _require(all(r.row <= cfg.drc_rows for r in cfg.rule_layers))
        area_limit = 0
        if cfg.parallel_area_model is not None:
            _require(drawing is True)
            if "parallel_areas" in site.get("drawing_bindings", {}):
                area_limit = reduction_limit(site)
            else:
                area_limit = _array_reduction_limit(site["drawing"], cfg.parallel_area_model)
        contacts: list[_Record] = []
        if drawing:
            _require("geometry" in site and "drawing" in site)
        if "geometry" in site:
            geometry = site["geometry"]
            _require(
                geometry["scale"] == cfg.dbu_per_um and geometry["rule_pack"] == cfg.pack_sha256
            )
            if drawing:
                allowed = drawing_layers(site)
                _require(all(r.layer in allowed for r in cfg.rule_layers))
            elif "schematic" in site:
                if geometry.get("rules", {}).get("bulk_areas"):
                    contacts = personal_routing.bulk_contacts(site)
                allowed = {"Metal1", "Metal2", "Via"} | {b["layer"] for b in contacts}
                _require(all(r.layer in allowed for r in cfg.rule_layers))
            else:
                _require(all(r.layer == geometry["layer"] for r in cfg.rule_layers))
        tag = f"{cfg.layout_prefix}{revision:02d}"
        _completed(guest, kind, tag)
        inputs = guest["registered_input"]
        _require(inputs["target"] == tag and inputs["kind"] == kind and inputs["cell"] == cfg.cell)
        _require(inputs["pack_sha256"] == _pin(cfg.pack_sha256))
        _require(inputs["source_sha256"] == _pin(cfg.source_sha256))
        _require(inputs["runset_sha256"] == _pin(guest["reports"]["original_rsf_sha256"]))
        _pin(guest["reports"]["rsf_sha256"])
        for key in ("map_sha256", "binding_sha256", "input_bundle_sha256", "closure_sha256"):
            _pin(inputs[key])
        rows = _readback(readback, _pin(inputs["layout_sha256"]))
        _require(guest["custody_before_sha256"] == readback["custody_after_sha256"])
        output = _stream(guest, "assura.stdout")
        _stream(guest, "assura.stderr")
        markers: list[_Record] = []
        pins = []
        mismatch: dict[str, list[_Record]] = {}
        if kind == "drc":
            ar._summary(_file(guest, ".sum"))
            markers = _markers(
                cfg,
                tag,
                rows,
                output,
                _file(guest, ".err"),
                multilayer="schematic" in site and not drawing,
                contacts=contacts,
            )
            verdict = "VIOLATIONS" if markers else "CLEAN"
        else:
            source = f"{cfg.cell} schematic {cfg.schematic_library}"
            target = f"{cfg.cell} layout {tag}"
            summary, detail = _file(guest, ".csm"), _file(guest, ".cls")
            if drawing and "lvs_sections" in site.get("drawing_bindings", {}):
                from .personal_draw_lvs import reviewed_match

                reviewed_match(site, revision, tag, area_limit, output, summary, detail)
                status = "matched"
            else:
                if drawing:
                    summary = _parent_summary(site, output, summary, detail, revision, tag)
                status = ar._comparison_status(
                    source,
                    target,
                    output,
                    summary,
                    detail,
                    allow_reduced_match=drawing,
                    area_model=cfg.parallel_area_model,
                    area_limit=area_limit,
                )
            if status in ("errors", "fatal_pins"):
                _require(drawing or "schematic" in site)
                ports = None
                if status == "fatal_pins":
                    ports = set(site["drawing"]["pins"] if drawing else site["schematic"]["ports"])
                mismatch = personal_mismatch.parse(detail, source, target, ports=ports)
                if ports is not None:
                    pins = [dict(p) for p in mismatch["unmatched_pins"]]
                _require(bool(mismatch["net_mismatches"]) and bool(mismatch["unmatched_instances"]))
            elif (
                status == "pins"
                and (drawing or "schematic" in site)
                and any(" MosBlk " in r for r in detail)
            ):
                side, pin = personal_mismatch.grouped_pin(detail, source, target)
                pins.append({"side": side, "pin": pin})
            elif status == "pins":
                for pin in ar._lvs_detail(detail, source, target):
                    _require(re.fullmatch(ar._NAME, pin) is not None)
                    (side,) = (line[0] for line in detail if line in ("S " + pin, "L " + pin))
                    pins.append({"side": side, "pin": pin})
                _require(bool(pins))
            else:
                _require(status == "matched")
            verdict = "MATCH" if status == "matched" else "MISMATCH"
        # Bind both original fingerprints and the exact retained projections.
        digest = _fingerprint([inputs, guest["reports"], guest["capture"], guest["signals"]])
        return {
            "complete": True,
            "report_sha256": digest,
            "verdict": verdict,
            "total": len(markers) + len(pins) + sum(map(len, mismatch.values())),
            **mismatch,
            "markers": markers,
            "unbound_pins": pins,
        }
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        ArithmeticError,
        AttributeError,
        RecursionError,
        zlib.error,
    ):
        raise LayoutRejected("personal_report_invalid_or_incomplete") from None
