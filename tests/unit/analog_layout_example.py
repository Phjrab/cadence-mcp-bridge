"""Render a deterministic review from fictional DBU data. No operator input."""

from __future__ import annotations

from html import escape
from pathlib import Path

from cadence_mcp_bridge.layout_analog import (
    AnalogFloorplan,
    Audit,
    Cut,
    Limits,
    Metal,
    Pair,
    Port,
    Route,
    audit,
)
from cadence_mcp_bridge.layout_models import Orientation
from cadence_mcp_bridge.layout_owned import (
    Catalog,
    Device,
    DeviceSpec,
    Label,
    Layer,
    Layout,
    Rect,
    Via,
    ViaSpec,
    bounds,
    segments,
    validate_layout,
)
from cadence_mcp_bridge.layout_owned import (
    Path as Wire,
)
from cadence_mcp_bridge.variable_contracts import VariableModel


class Example(VariableModel):
    plan: AnalogFloorplan
    limits: Limits
    catalog: Catalog
    layout: Layout
    measured_orientations: dict[str, Orientation]

    def inspect(self) -> Audit:
        validate_layout(self.layout, self.catalog)
        return audit(
            self.layout,
            self.catalog,
            self.plan,
            self.limits,
            orientations=self.measured_orientations,
        )


def example(broken: bool) -> Example:
    sites = {
        "a1": (-10, 20),
        "a2": (10, 40),
        "b1": (14 if broken else 10, 20),
        "b2": (-10, 40),
        "d1": (-30, 20),
        "d2": (30, 20),
    }
    cat = Catalog(
        dbu_per_um=100,
        grid=1,
        pins=("Sense",),
        layers=tuple(
            Layer(layer=n, purpose="draw", label_purpose="pin", minimum_width=2)
            for n in ("East", "North")
        ),
        devices=tuple(DeviceSpec(variant=n, instance=n.upper(), box=(-6, -6, 6, 6)) for n in sites),
        vias=(
            ViaSpec(
                variant="joint", definition="Link", lower="East", upper="North", box=(-1, -1, 1, 1)
            ),
        ),
    )
    parts = [
        Device(object_id=k, variant=k, at=p) for k, p in sites.items() if k != "d2" or not broken
    ]
    height = 66 if broken else 76
    layout = Layout(
        objects=(
            *parts,
            Rect(object_id="power", layer="East", box=(-50, 88, 50, 94)),
            Rect(object_id="ground", layer="East", box=(-50, -2, 50, 4)),
            Wire(
                object_id="sense",
                layer="East",
                width=2 if broken else 6,
                points=((-32, 60), (46 if broken else 32, 60)),
            ),
            Label(object_id="port", layer="East", name="Sense", at=(-32, 60)),
            Wire(object_id="clk", layer="East", width=4, points=((-32, height), (32, height))),
            Rect(object_id="contact", layer="North", box=(-34, 55, -26, 64)),
            Via(object_id="first", variant="joint", at=(-31, 60)),
            *((Via(object_id="second", variant="joint", at=(-28, 60)),) if not broken else ()),
        )
    )
    limits = Limits(
        provenance="synthetic_placeholder",
        rule_pack_sha256="a" * 64,
        metals=(
            Metal(layer="East", direction="horizontal", nanoamps_per_dbu=1, minimum_width=2),
            Metal(layer="North", direction="vertical", nanoamps_per_dbu=1, minimum_width=2),
        ),
        cuts=(Cut(variant="joint", nanoamps_per_via=3, minimum_vias=1),),
        symmetry_dbu=0,
        centroid_dbu=0,
        sensitive_length_dbu=74,
        clock_clearance_dbu=8,
        tap_distance_dbu=6,
        guard_required=False,
    )
    routes = tuple(
        Route(
            object_id=k,
            net=net,
            current_na=current,
            via_variant="joint" if k == "sense" else None,
            vias=("first", "second") if k == "sense" else (),
        )
        for k, net, current in (
            ("power", "High", 4),
            ("ground", "Low", 4),
            ("sense", "Sense", 6),
            ("clk", "Clock", 4),
            ("contact", "Sense", 6),
        )
    )
    plan = AnalogFloorplan(
        block="capacitor_array",
        power="power",
        ground="ground",
        signal_flow="left_to_right",
        routes=routes,
        sensitive_nets=("Sense",),
        clock_nets=("Clock",),
        pins=(Port(name="Sense", layer="East", at=(-32, 60), role="other"),),
        matching=(
            Pair(
                group="units",
                left=("a1", "a2"),
                right=("b1", "b2"),
                axis_x=0,
                orientation="R0",
                dummies=("d1", "d2"),
                common_centroid=True,
            ),
        ),
        bodies=(),
    )
    return Example(
        plan=plan,
        limits=limits,
        catalog=cat,
        layout=layout,
        measured_orientations={"b1": "MX" if broken else "R0"},
    )


def draw() -> str:
    rows = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 896" width="1080" height="896" '
        'role="img" aria-labelledby="title desc">',
        '<title id="title">Common-centroid array and routing audit</title>',
        '<desc id="desc">Synthetic before and after layouts. Red entries fail the analog rules.'
        " All nine injected defects are corrected in the right column.</desc>",
        '<rect width="1080" height="896" fill="#f4f6f9"/>',
        '<g font-family="Arial,sans-serif" fill="#132838">',
    ]

    def text(
        x: int, y: int, value: str, size: int = 17, color: str = "#132838", bold: bool = False
    ) -> None:
        rows.append(
            f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
            f'font-weight="{700 if bold else 400}">{escape(value)}</text>'
        )

    text(40, 45, "Common-centroid array · analog review", 29, bold=True)
    text(40, 73, "Synthetic geometry in DBU   /   Independent of DRC and LVS", 16, "#42586c")
    labels = {
        "mirror_error": "Mirror error",
        "centroid_delta": "Centroid distance",
        "orientation_mismatch": "Different orientation",
        "missing_dummies": "Missing dummies",
        "sensitive_length": "Sensitive wire length",
        "clock_clearance": "Clock clearance",
        "width": "Sensitive wire width",
        "vias": "Usable vias",
        "unit_lattice": "Irregular lattice",
    }
    for i in range(2):
        case = example(i == 0)
        check = case.inspect()
        origin = i * 522 + 28
        accent = "#af352a" if not i else "#006956"
        rows.append(f'<rect x="{origin}" y="100" width="502" height="762" rx="14" fill="white"/>')
        text(
            origin + 22,
            139,
            ("Injected faults" if not i else "Corrected geometry"),
            22,
            accent,
            True,
        )
        text(origin + 367, 138, f"{len(check.mandatory_failures)} failures", 16, accent, True)
        for item in sorted(case.layout.objects, key=lambda obj: isinstance(obj, Via)):
            if isinstance(item, Label):
                continue
            color = {
                "clk": "#b65336",
                "power": "#264664",
                "ground": "#264664",
                "contact": "#7893a4",
                "sense": "#008e82",
            }.get(item.object_id, "#0f3144")
            if isinstance(item, Device):
                color = {"a": "#11695e", "b": "#485f9e", "d": "#718294"}[item.object_id[0]]
            for x, y, u, v in (
                segments(item) if isinstance(item, Wire) else (bounds(item, case.catalog),)
            ):
                left = origin + 251 + 4 * x
                top = 443 - 3 * v
                rows.append(
                    f'<rect x="{left}" y="{top}" width="{4 * (u - x)}" height="{3 * (v - y)}" '
                    f'rx="2" fill="{color}"/>'
                )
                if isinstance(item, Device):
                    tag = item.variant[0].upper()
                    text(left + 17, top + 24, tag, 18, "white", True)
                    if case.measured_orientations.get(item.variant) == "MX":
                        text(left + 49, top + 25, "MX", 13, accent, True)
        rows.append(f'<path d="M{origin + 251} 284v140" stroke="#536575" stroke-dasharray="4 4"/>')
        text(origin + 18, 225 if i else 251, "CLK", 13, "#af352a", True)
        text(origin + 18, 270, "SENSE", 13, "#006956", True)
        text(origin + 24, 488, "Measurement", 15, bold=True)
        text(origin + 306, 488, "Actual", 15, bold=True)
        text(origin + 396, 488, "Limit", 15, bold=True)
        for j, (rule, label) in enumerate(labels.items()):
            m = next(
                m
                for m in check.metrics
                if m.rule == rule and (rule != "width" or m.subject == "sense")
            )
            y = 521 + 39 * j
            rows.append(f'<path d="M{origin + 20} {y - 24}h460" stroke="#dfe6ec"/>')
            text(origin + 24, y, label)
            text(origin + 310, y, f"{m.value:g}", 18, "#006956" if m.passed else "#af352a", True)
            text(origin + 396, y, {"<=": "≤", ">=": "≥", "=": "="}[m.relation] + f" {m.limit:g}")
    rows.append("</g></svg>")
    return "\n".join(rows) + "\n"


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2] / "docs" / "examples" / "layout"
    for broken, tag in [(True, "bad"), (False, "fixed")]:
        payload = example(broken)
        (root / f"synthetic-analog-{tag}.json").write_bytes(
            (payload.model_dump_json(indent=2) + "\n").encode()
        )
    (root / "synthetic-analog-review.svg").write_bytes(draw().encode())
