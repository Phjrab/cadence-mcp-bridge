"""Plumbing between registered source views, checked plans and anonymous observations."""

from __future__ import annotations

import random
from copy import deepcopy

from cadence_mcp_bridge import personal_multilayer as ml
from cadence_mcp_bridge import personal_routing as routing
from cadence_mcp_bridge.personal_registration import Data, Refused, require


def schematic(site: Data) -> Data:
    src = site["schematic"]
    return dict(
        terminals={name: d["terminals"] for name, d in src["devices"].items()},
        ports={k: k for k in src["ports"]},
    )


def rules(site: Data) -> Data:
    return {k: site["geometry"]["rules"][k] for k in ("grid", "Metal1", "Metal2", "via")}


def inventory(z: Data) -> Data:
    wire = [dict(layer=w["layer"], box=w["box"]) for w in z["wires"]]
    return dict(
        wires=sorted(wire, key=lambda w: (w["layer"], w["box"])),
        vias=sorted(v["at"] for v in z["vias"]),
        device_contacts=z["absolute_pins"],
        ports={p["name"]: dict(layer=p["layer"], box=p["box"]) for p in z["ports"]},
    )


def state(site: Data, z: Data) -> ml.State:
    routing.validate(site, z)
    try:
        return ml.measure(ml.read(inventory(z), schematic(site), rules(site)))
    except (KeyError, TypeError, ValueError, ArithmeticError):
        raise Refused("unsupported_two_layer_geometry") from None


def audit(site: Data, z: Data) -> list[str]:
    return sorted(state(site, z).flags())


def new_id(z: Data) -> str:
    names = {obj["id"] for key in ("wires", "vias", "ports") for obj in z[key]}
    return next(f"change{i}" for i in range(1, len(names) + 2) if f"change{i}" not in names)


def apply(site: Data, plan: Data, edit: Data) -> None:
    z = deepcopy(plan)
    before = state(site, z).flags()
    old, new = edit["old"], edit["new"]
    if edit["target"] == "wire":
        (wire,) = [w for w in z["wires"] if w["box"] == old["box"] and w["layer"] == old["layer"]]
        if new is None:
            z["wires"].remove(wire)
        else:
            require(new["layer"] == wire["layer"], "layer_change")
            wire["box"] = new["box"]
    else:
        require(edit["target"] == "via", "edit_target")
        if old is None:
            z["vias"].append(dict(id=new_id(z), net=edit["net"], at=new))
        else:
            (via,) = [v for v in z["vias"] if v["at"] == old]
            if new is None:
                z["vias"].remove(via)
            else:
                via["at"] = new
    after = state(site, z).flags()
    require(
        len(after) < len(before) and all(v <= before.get(k, 0) for k, v in after.items()),
        "mandatory_regression",
    )
    plan.update(z)


def control(site: Data, baseline: Data, seed: str) -> Data:
    """Two independent undersized extensions. Never choose a new case on failure."""
    z = deepcopy(baseline)
    r = rules(site)
    g = r["grid"]
    width = r["Metal2"]["width"]
    require(
        width > g
        and any(b["layer"] == "Metal2" and b["kind"] == "width" for b in site["rule_bindings"]),
        "width_control_unavailable",
    )
    gen = random.Random(int(seed, 16))
    tracks = [w for w in z["wires"] if w["layer"] == "Metal2"]
    require(len(tracks) >= 2, "insufficient_tracks")
    for w in gen.sample(tracks, 2):
        a, b, c, d = w["box"]
        edge = gen.randrange(g, width, g)
        length = gen.randrange(2, 8) * width
        box = [c, b, c + length, b + edge] if gen.getrandbits(1) else [a - length, b, a, b + edge]
        z["wires"].append(dict(id=new_id(z), layer="Metal2", box=box, net=w["net"]))
    issues = state(site, z).issues
    require(len(issues) == 2 and all(f.kind == "width" for f in issues), "control_not_isolated")
    return z


def related(report: Data, z: Data, site: Data) -> None:
    via = rules(site)["via"]
    for m in report["markers"]:
        layer = m["layer"]
        region = ml.rect(m["box"])
        if any(
            layer in site["geometry"]["rules"].get(k, {}) for k in ("bulk_areas", "well_widths")
        ):
            matches = [
                b
                for b in routing.bulk_contacts(site)
                if b["layer"] == layer
                and b["original"] == m["box"]
                and b["instance"] == m.get("instance")
            ]
            require(len(matches) == 1, "unrelated_marker")
            m["object_ids"] = [matches[0]["instance"] + ".B"]
            continue
        ref = [
            (w["id"], w["box"]) for key in ("wires", "ports") for w in z[key] if w["layer"] == layer
        ]
        if layer == "Metal1":
            ref.extend(
                (f"{name}.{key}", box)
                for name, terms in z["absolute_pins"].items()
                for key, box in terms.items()
            )
        radius = via["cut"] // 2 + (0 if layer == "Via" else via["enclosure"])
        ids = [key for key, box in ref if ml.intersects(ml.rect(box), region)]
        ids.extend(
            v["id"] for v in z["vias"] if ml.intersects(ml.pad(tuple(v["at"]), radius), region)
        )
        require(ids, "unrelated_marker")
        m["object_ids"] = sorted(ids)


SINGLE_CONTROLS = {"via_open", "metal_open", "short_bridge", "via_shift", "metal_gap"}


def single_control(site: Data, baseline: Data, seed: str, mode: str) -> Data:
    """Select exactly once among geometric opportunities, before observing any verdict."""
    require(mode in SINGLE_CONTROLS, "control_not_authorized")
    z = deepcopy(baseline)
    cfg = rules(site)
    step = cfg["grid"]
    gen = random.Random(int(seed, 16))
    metal = cfg["Metal2"]
    width = metal["width"]
    track = sorted((w for w in z["wires"] if w["layer"] == "Metal2"), key=lambda w: w["box"][1])
    if mode in {"via_shift", "via_open"}:
        options = [v for v in z["vias"] if v["net"] in site["schematic"]["ports"]]
        require(options, "no_control_via")
        via = gen.choice(options)
        if mode == "via_open":
            z["vias"].remove(via)
        else:
            via["at"][0] += step
    elif mode == "metal_open":
        choices = []
        for w in track:
            if w["net"] not in site["schematic"]["ports"]:
                continue
            a, b, c, d = w["box"]
            landing = min(v["at"][0] for v in z["vias"] if v["net"] == w["net"])
            span = max(width, (metal["area"] + d - b - 1) // (d - b), d - b)
            x = a + (-(-span // step) + 1) * step
            y = x + (-(-metal["gap"] // step) + 1) * step
            if y + d - b < landing:
                choices.append((w, x, y))
        require(choices, "no_control_span")
        chosen, x, y = gen.choice(choices)
        segment = deepcopy(chosen)
        segment["box"][2] = x
        segment["id"] = new_id(z)
        chosen["box"][0] = y
        z["wires"].append(segment)
    else:
        choices2 = []
        for w, nxt in zip(track, track[1:], strict=False):
            a, b, c, d = w["box"]
            lft, btm, rgt, top = nxt["box"]
            x = max(a, lft) + 2 * width
            if x + width < min(c, rgt):
                choices2.append((w, x, b, btm))
        require(choices2, "no_control_bridge")
        chosen, x, b, btm = gen.choice(choices2)
        # A conditional long-run spacing threshold may exceed the applicable
        # short-edge minimum. Leave a positive, measurable one-grid gap.
        if mode == "metal_gap":
            require(metal["gap"] > step, "no_control_gap")
        end = btm + step if mode == "short_bridge" else btm - step
        z["wires"].append(
            dict(id=new_id(z), layer="Metal2", net=chosen["net"], box=[x, b, x + width, end])
        )
    expected = {
        "via_open": "open",
        "metal_open": "open",
        "short_bridge": "short",
        "metal_gap": "spacing",
        "via_shift": "enclosure",
    }[mode]
    issues = state(site, z).issues
    require(issues and all(f.kind == expected for f in issues), "control_not_isolated")
    return z
