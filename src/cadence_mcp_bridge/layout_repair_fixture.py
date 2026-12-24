"""Entirely fictional single routing layer. No VM, PDK, physical qualification or license."""

from __future__ import annotations

import hashlib
import os
from itertools import combinations
from pathlib import Path

from cadence_mcp_bridge.layout_analog import AnalogFloorplan, Body, Limits, Metal, Port, Route, _gap
from cadence_mcp_bridge.layout_assura import CheckResult, Marker
from cadence_mcp_bridge.layout_owned import (
    Add,
    Box,
    Catalog,
    Device,
    DeviceSpec,
    Edit,
    Label,
    Layer,
    Layout,
    Object,
    Point,
    Rect,
    Resize,
    segments,
)
from cadence_mcp_bridge.layout_owned import (
    Path as Wire,
)
from cadence_mcp_bridge.layout_repair import Approval, Session
from cadence_mcp_bridge.layout_verification import (
    FixedCheckProfile,
    LayoutCheckRequest,
    SchematicReference,
)
from cadence_mcp_bridge.variable_contracts import canonical_digest

WIDTH = 4
SPACE = 4
SIGNALS = ("A", "B")
PORT_OFFSETS = ((4, 6), (4, 22))
TRACK = "Track"


def sample(
    *, faults: frozenset[str] = frozenset({"width", "spacing", "open", "short"})
) -> Approval:
    if faults - {"width", "spacing", "open", "short"}:
        raise ValueError("unknown_fixture")
    catalog = Catalog(
        dbu_per_um=100,
        grid=1,
        layers=(
            Layer(layer=TRACK, purpose="draw", label_purpose="pin", minimum_width=2),
            Layer(layer="Tub", purpose="draw", minimum_width=2),
        ),
        devices=tuple(
            DeviceSpec(variant=n, instance=n.upper(), box=(0, 0, 8, 28)) for n in ("q1", "q2")
        ),
        pins=SIGNALS,
    )
    objects: list[Object] = [
        Device(object_id="west", variant="q1", at=(8, 10)),
        Device(object_id="east", variant="q2", at=(72, 10)),
        Rect(object_id="well", layer="Tub", box=(68, 6, 92, 54)),
        Rect(object_id="high", layer=TRACK, box=(-12, 50, 92, 56)),
        Rect(object_id="low", layer=TRACK, box=(-12, -6, 92, 0)),
        Rect(object_id="substrate", layer=TRACK, box=(-6, 0, 0, 14)),
        Rect(object_id="body", layer=TRACK, box=(86, 36, 92, 50)),
        Wire(
            object_id="lead",
            layer=TRACK,
            width=2 if "width" in faults else WIDTH,
            points=((12, 16), (64 if "open" in faults else 76, 16)),
        ),
        Wire(object_id="return", layer=TRACK, width=WIDTH, points=((12, 32), (76, 32))),
        Label(object_id="in", name="A", layer=TRACK, at=(12, 16)),
        Label(object_id="out", name="B", layer=TRACK, at=(76, 32)),
    ]
    nets = {
        "high": "Power",
        "low": "Ground",
        "substrate": "Ground",
        "body": "Power",
        "lead": "A",
        "return": "B",
    }
    if "spacing" in faults:
        objects.append(
            Wire(object_id="spur", layer=TRACK, width=WIDTH, points=((50, 32), (50, 19)))
        )
        nets["spur"] = "B"
    if "short" in faults:
        objects.append(
            Wire(object_id="branch", layer=TRACK, width=WIDTH, points=((36, 16), (36, 32)))
        )
        nets["branch"] = "A"
    analog = AnalogFloorplan(
        block="inverter",
        power="high",
        ground="low",
        signal_flow="left_to_right",
        matching=(),
        sensitive_nets=(),
        clock_nets=(),
        pins=(
            Port(name="A", layer=TRACK, at=(12, 16), role="input"),
            Port(name="B", layer=TRACK, at=(76, 32), role="output"),
        ),
        bodies=(
            Body(device="west", well=None, tap="substrate", reference="Ground", guard=None),
            Body(device="east", well="well", tap="body", reference="Power", guard=None),
        ),
        routes=tuple(
            Route(object_id=k, net=n, current_na=2, via_variant=None, vias=())
            for k, n in nets.items()
        ),
    )
    limits = Limits(
        provenance="synthetic_placeholder",
        rule_pack_sha256="e" * 64,
        metals=(Metal(layer=TRACK, direction="horizontal", nanoamps_per_dbu=1, minimum_width=2),),
        cuts=(),
        symmetry_dbu=0,
        centroid_dbu=0,
        sensitive_length_dbu=80,
        clock_clearance_dbu=6,
        tap_distance_dbu=10,
        guard_required=False,
    )

    def profile(lvs: bool) -> FixedCheckProfile:
        return FixedCheckProfile(
            kind="lvs" if lvs else "drc",
            engine="assura",
            tool_version="toy",
            deck_id="toy-lvs" if lvs else "toy-drc",
            deck_version="fiction",
            deck_sha256=("a" if lvs else "b") * 64,
            options_id="toy",
            options_sha256="d" * 64,
            rule_pack_sha256=limits.rule_pack_sha256,
            layout_top="Example",
            dbu_per_um=catalog.dbu_per_um,
            schematic=SchematicReference(
                revision_id="fixture", top="Example", semantic_sha256="c" * 64
            )
            if lvs
            else None,
        )

    return Approval(
        grant_id="fixture",
        workspace_id="local",
        design_id="example",
        cell="Example",
        source_sha256="f" * 64,
        catalog=catalog,
        placement=tuple(Add(item=x) for x in objects),
        drc=profile(False),
        lvs=profile(True),
        evidence="SYNTHETIC",
        max_iterations=8,
        seconds=1800,
        disk_bytes=1 << 24,
        copy_bytes=1 << 17,
        check_bytes=1 << 17,
        analog=analog,
        limits=limits,
    )


def _tracks(layout: Layout) -> list[Rect | Wire]:
    return [o for o in layout.objects if isinstance(o, Rect | Wire) and o.layer == TRACK]


def _width(w: Rect | Wire) -> int:
    if isinstance(w, Wire):
        return w.width
    a, b, c, d = w.box
    return min(c - a, d - b)


def _pairs(layout: Layout) -> list[tuple[Rect | Wire, Rect | Wire, float, Box, Box]]:
    pairs = []
    for a, b in combinations(_tracks(layout), 2):
        dist, x, y = min((_gap(x, y), x, y) for x in segments(a) for y in segments(b))
        pairs.append((a, b, dist, x, y))
    return pairs


def drc(layout: Layout) -> tuple[Marker, ...]:
    markers = [
        Marker(rule_id="TOY.WIDTH", box=segments(w)[0], layer=w.layer, object_ids=(w.object_id,))
        for w in _tracks(layout)
        if _width(w) < WIDTH
    ]
    for a, b, d, x, y in _pairs(layout):
        if 0 < d < SPACE:
            box = (max(x[0], y[0]), max(x[1], y[1]), min(x[2], y[2]), min(x[3], y[3]))
            box = (
                min(box[0], box[2]),
                min(box[1], box[3]),
                max(box[0], box[2]),
                max(box[1], box[3]),
            )
            markers.append(
                Marker(
                    rule_id="TOY.SPACE",
                    layer=a.layer,
                    box=box,
                    object_ids=(a.object_id, b.object_id),
                )
            )
    return tuple(markers)


def _terminals(layout: Layout, net: str) -> dict[str, Point]:
    x, y = PORT_OFFSETS[SIGNALS.index(net)]
    return {
        o.variant.upper(): (o.at[0] + x, o.at[1] + y)
        for o in layout.objects
        if isinstance(o, Device)
    }


def compare(layout: Layout) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Build conductor components by overlap. Ignore declared net names during extraction."""
    components = {w.object_id: w.object_id for w in _tracks(layout)}
    for a, b, d, _, _ in _pairs(layout):
        if d == 0:
            first, second = components[a.object_id], components[b.object_id]
            components = {k: (first if v == second else v) for k, v in components.items()}

    def at(p: Point) -> str | None:
        return next(
            (
                components[w.object_id]
                for w in _tracks(layout)
                if any(_gap((*p, *p), box) == 0 for box in segments(w))
            ),
            None,
        )

    labels = {o.name: at(o.at) for o in layout.objects if isinstance(o, Label)}
    bad_pins = {n for n in SIGNALS if not labels.get(n)}
    bad_nets = set(bad_pins)
    devices = set()
    for n in SIGNALS:
        reference = labels.get(n)
        if reference and any(v == reference for k, v in labels.items() if k != n):
            bad_nets.add(n)
            bad_pins.add(n)
        pins = _terminals(layout, n)
        for name in ("Q1", "Q2"):
            if name not in pins or not reference or at(pins[name]) != reference:
                devices.add(name)
                bad_nets.add(n)
    return tuple(sorted(bad_nets)), tuple(sorted(devices)), tuple(sorted(bad_pins))


def suggest(layout: Layout, report: CheckResult, plan: AnalogFloorplan) -> tuple[Edit, ...]:
    """Derive one local change from measurements. Only the toy geometry has this topology."""
    if report.evidence != "SYNTHETIC" or report.request.expected_layout_sha256 != canonical_digest(
        layout
    ):
        raise ValueError("synthetic_revision_required")
    wires = {o.object_id: o for o in _tracks(layout) if isinstance(o, Wire)}
    for marker in report.markers:
        if marker.rule_id == "TOY.WIDTH":
            return (Resize(object_id=marker.object_ids[0], width=WIDTH),)
    nets = {r.object_id: r.net for r in plan.routes}
    for a, b, d, _, _ in _pairs(layout):
        if (
            not isinstance(a, Wire)
            or not isinstance(b, Wire)
            or nets[a.object_id] == nets[b.object_id]
        ):
            continue
        pair = {a.object_id, b.object_id}
        conflict = any(set(m.object_ids) == pair for m in report.markers)
        short = d == 0 and {nets[a.object_id], nets[b.object_id]} <= set(report.mismatched_nets)
        if not (conflict or short):
            continue
        for stem, bar in ((a, b), (b, a)):
            (x, y), (u, v) = stem.points
            if x == u and bar.points[0][1] == bar.points[1][1]:
                cross = bar.points[0][1]
                direction = 1 if y > cross else -1
                end = cross + direction * (bar.width // 2 + SPACE)
                if abs(y - end) < abs(y - v) and y != end:
                    return (Resize(object_id=stem.object_id, points=((x, y), (x, end))),)
    for key, wire in wires.items():
        net = nets[key]
        if net not in report.mismatched_nets or wire.points[0][1] != wire.points[-1][1]:
            continue
        required = _terminals(layout, net)
        for name, point in required.items():
            if name in report.mismatched_devices and wire.points[0][1] == point[1]:
                return (Resize(object_id=key, points=(wire.points[0], point)),)
    raise ValueError("no_supported_local_repair")


class Fixture:
    """Serialize exclusive copies. Actual verification always re-reads the sealed file."""

    evidence = "SYNTHETIC"

    def __init__(self, root: Path, approval: Approval) -> None:
        self.root = root
        self.approval = approval

    def validate_scope(
        self,
        cell: str,
        catalog: Catalog,
        source_sha256: str,
        schematic_sha256: str,
        rule_pack_sha256: str,
    ) -> None:
        if self.approval.evidence != "SYNTHETIC" or catalog != self.approval.catalog:
            raise ValueError("fixture_only")

    def save(
        self, revision_id: str, layout: Layout, *, timeout_seconds: int, disk_bytes: int
    ) -> Layout:
        raw = layout.model_dump_json().encode()
        if len(raw) > disk_bytes:
            raise ValueError
        with (self.root / revision_id).open("xb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        return self.reopen(
            revision_id, layout, timeout_seconds=timeout_seconds, disk_bytes=disk_bytes
        )

    def reopen(
        self, revision_id: str, expected: Layout, *, timeout_seconds: int, disk_bytes: int
    ) -> Layout:
        with (self.root / revision_id).open("rb") as f:
            raw = f.read(disk_bytes + 1)
        if len(raw) > disk_bytes:
            raise ValueError
        return Layout.model_validate_json(raw)

    def run(
        self, request: LayoutCheckRequest, *, timeout_seconds: int, disk_bytes: int
    ) -> CheckResult:
        layout = self.reopen(
            request.binding.revision_id,
            Layout(),
            timeout_seconds=timeout_seconds,
            disk_bytes=disk_bytes,
        )
        if canonical_digest(layout) != request.expected_layout_sha256:
            raise ValueError
        physical = request.kind == "drc"
        markers = drc(layout) if physical else ()
        nets, devices, pins = ((), (), ()) if physical else compare(layout)
        raw = repr((request, markers, nets, devices, pins)).encode()
        if len(raw) > disk_bytes:
            raise ValueError
        return CheckResult(
            request=request,
            profile=self.approval.drc if physical else self.approval.lvs,
            report_sha256=hashlib.sha256(raw).hexdigest(),
            evidence="SYNTHETIC",
            markers=markers,
            mismatched_nets=nets,
            mismatched_devices=devices,
            mismatched_pins=pins,
        )


def synthetic_session(root: Path, approval: Approval | None = None) -> Session:
    grant = approval or sample()
    fixture = Fixture(root, grant)
    journal = root / "journal.sqlite"
    session = Session(journal, grant, fixture, fixture)
    if not journal.exists():
        session.enroll()
    return session
