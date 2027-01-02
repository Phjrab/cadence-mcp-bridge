"""Advisory analog coverage for a new, site-bound drawing. Never a sign-off verdict."""

from decimal import Decimal
from itertools import combinations
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from cadence_mcp_bridge.layout_power import rail_metrics
from cadence_mcp_bridge.personal_registration import Data, Refused, require
from cadence_mcp_bridge.variable_contracts import VariableModel

type Rule = Literal["symmetry", "dummies", "guard_ring", "sensitive", "clock"]
type Reason = Annotated[str, Field(min_length=1, max_length=240)]
type Resistance = Annotated[str, Field(max_length=32, pattern=r"^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")]


class Review(VariableModel):
    omissions: dict[Rule, Reason] = Field(default_factory=dict)
    mos_kinds: dict[str, Literal["nmos", "pmos"]] = Field(default_factory=dict)
    domains: dict[str, Literal["analog", "digital"]] = Field(default_factory=dict)
    sheet_ohms: dict[str, Resistance] = Field(default_factory=dict)


def registration(site: Data) -> Review:
    try:
        review = Review.model_validate(site.get("design_review", {}))
    except ValidationError:
        raise Refused("draw_review_registration") from None
    spec = site["drawing"]
    require(
        review.domains.keys() <= spec["instances"].keys()
        and review.mos_kinds.keys() <= spec["instances"].keys()
        and review.sheet_ohms.keys() <= spec["layers"].keys()
        and all(Decimal(v) > 0 for v in review.sheet_ohms.values()),
        "draw_review_registration",
    )
    require(
        all(v.strip() and v.isprintable() for v in review.omissions.values()),
        "draw_omission_reason",
    )
    return review


def _candidates(site: Data, review: Review) -> tuple[list[Data], int, int]:
    spec = site["drawing"]
    schematic = site.get("schematic", {}).get("devices", {})
    devices: dict[str, tuple[str, dict[str, str]]] = {}
    for name, inst in sorted(spec["instances"].items()):
        if inst["role"] != "device":
            continue
        accessed = {a["terminal"]: a["net"] for a in inst["access"]}
        source = schematic.get(name, {})
        terminals = source.get("terminals", accessed)
        kind = source.get("kind", review.mos_kinds.get(name))
        if kind is not None and kind not in ("nmos", "pmos"):
            continue
        if not {"D", "G", "S"} <= terminals.keys():
            continue
        require(
            all(terminals.get(k) == v for k, v in accessed.items() if k in {"D", "G", "S", "B"})
            and all(type(v) is str and v in spec["nets"] for v in terminals.values())
            and (name not in review.mos_kinds or review.mos_kinds[name] == kind),
            "draw_review_connectivity",
        )
        # Without polarity metadata compare only identical registered variants.
        devices[name] = (kind or "variant:" + inst["variant"], terminals)
    require(review.mos_kinds.keys() <= devices.keys(), "draw_review_mos")
    found: list[Data] = []
    count = 0
    for a, b in combinations(devices, 2):
        ka, x = devices[a]
        kb, y = devices[b]
        if (
            ka != kb
            or x["S"] != y["S"]
            or x.get("B") != y.get("B")
            or x["D"] == y["D"]
            or x["S"] in (x["D"], y["D"])
        ):
            continue
        if x["G"] == y["G"] and x["G"] in (x["D"], y["D"]):
            role = "current_mirror"
        elif (
            x["G"] != y["G"]
            and x["G"] != x["D"]
            and y["G"] != y["D"]
            and spec["nets"][x["S"]] not in ("supply", "ground")
        ):
            role = "differential_pair"
        else:
            continue
        count += 1
        if len(found) < 512:
            found.append(dict(kind=role, first=a, second=b, source=x["S"]))
    return found, count, len(devices)


def drawing_review(site: Data, plan: Data, wire: Data) -> Data:
    review = registration(site)
    spec = site["drawing"]
    pairs, total, scanned = _candidates(site, review)
    symmetry = {frozenset((p["first"], p["second"])) for p in spec["symmetry"]}
    dummies = {frozenset((p["first"], p["second"])) for p in spec["dummy_pairs"]}
    guards = [set(i["contains"]) for i in spec["instances"].values() if i["role"] == "guard"]
    checks: Data = {}
    warnings = []
    missing: set[str] = set()
    for pair in pairs:
        ids = frozenset((pair["first"], pair["second"]))
        pair["unregistered"] = [
            k
            for k, present in (
                ("symmetry", ids in symmetry),
                ("dummies", ids in dummies),
                ("guard_ring", any(ids <= members for members in guards)),
            )
            if not present
        ]
        missing.update(pair["unregistered"])
    if total > len(pairs):
        warnings.append("candidate_list_truncated")
    if not scanned:
        warnings.append("mos_connectivity_not_available")
    counts: dict[Rule, int] = {
        "symmetry": len(spec["symmetry"]),
        "dummies": len(spec["dummy_pairs"])
        + sum(a["border"] is not None for a in spec.get("arrays", {}).values()),
        "guard_ring": sum(bool(g) for g in guards),
        "sensitive": sum(k == "sensitive" for k in spec["nets"].values()),
        "clock": sum(k == "clock" for k in spec["nets"].values()),
    }
    for rule, count in counts.items():
        reason = review.omissions.get(rule)
        uncovered = count == 0 or rule in missing
        require(uncovered or reason is None, "draw_unnecessary_omission")
        if uncovered:
            warnings.append(f"{rule}_omitted" if reason else f"{rule}_unregistered")
        checked = count
        if rule in ("clock", "sensitive") and "min_clock_sensitive_dbu" not in wire:
            checked = 0
        checks[rule] = dict(
            registered=count,
            checked=checked,
            status=(
                "omitted"
                if reason
                else "not_evaluated"
                if not checked
                else "partial"
                if uncovered
                else "checked"
            ),
            reason=reason,
        )
    rails = rail_metrics(spec, plan, review.domains, review.sheet_ohms)
    if not rails:
        warnings.append("supply_ground_unregistered")
    if any(r["sharing"]["status"] == "not_evaluated" for r in rails.values()):
        warnings.append("rail_sharing_not_evaluated")
    if any(r["sharing"]["shared_segments"] for r in rails.values()):
        warnings.append("analog_digital_shared_segments")
    return dict(
        checks=checks,
        warnings=warnings,
        candidates=pairs,
        candidates_total=total,
        mos_devices_scanned=scanned,
        rails=rails,
        current_capacity="UNVERIFIED",
    )
