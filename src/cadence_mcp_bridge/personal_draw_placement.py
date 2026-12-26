"""Check registered placement constraints after structural draw-plan validation.

Only the placement and matching geometry are measured here. Connectivity,
readback and physical verification require their own evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

from .personal_draw_arrays import check_arrays
from .personal_draw_data import transform
from .personal_registration import Data, Refused, require

_MIRROR = {
    "x": {"R0": "MY", "MY": "R0", "MX": "R180", "R180": "MX"},
    "y": {"R0": "MX", "MX": "R0", "MY": "R180", "R180": "MY"},
}
_ROLES = {"devices": "device", "dummies": "dummy", "guards": "guard"}


@dataclass(frozen=True)
class _Placed:
    role: str
    variant: str
    orientation: str
    box: list[int]
    opening: list[int] | None
    members: frozenset[str]


def _inside(outer: list[int], inner: list[int], margin: int = 0) -> bool:
    return all(
        outer[i] + margin <= inner[i] and inner[i + 2] <= outer[i + 2] - margin for i in (0, 1)
    )


def _overlap(a: list[int], b: list[int]) -> bool:
    return all(a[i] < b[i + 2] and b[i] < a[i + 2] for i in (0, 1))


def _placed(source: Data, pose: Data, outline: list[int], grid: int) -> _Placed:
    orientation, at = pose["orientation"], pose["at"]
    require(
        orientation in _MIRROR["x"] and orientation in source["orientations"], "draw_orientation"
    )

    def world(local: list[int]) -> list[int]:
        box = transform(local, at, orientation)
        require(all(v % grid == 0 for v in box), "draw_grid")
        return box

    require(all(type(v) is int and v % grid == 0 for v in at), "draw_grid")
    box = world(source["box"])
    require(_inside(outline, box), "draw_outline")
    members: frozenset[str] = frozenset(source["contains"])
    opening = None
    if source["role"] == "guard":
        require(source["opening"] is not None, "draw_guard_opening")
        opening = world(source["opening"])
        require(_inside(box, opening, grid), "draw_guard_opening")
        require(
            members and len(members) == len(source["contains"]) and pose["id"] not in members,
            "draw_guard_membership",
        )
    else:
        require(source["opening"] is None and not members, "draw_guard_membership")
    for shape in source["access"] + source["blockages"] + source.get("terminal_metal", []):
        region = world(shape["box"])
        require(_inside(box, region), "draw_outline")
        require(opening is None or not _overlap(opening, region), "draw_guard_opening")
    return _Placed(source["role"], source["variant"], orientation, box, opening, members)


def _inventory(spec: Data, plan: Data) -> dict[str, _Placed]:
    sources = spec["instances"]
    grid = spec["grid"]
    require(type(grid) is int and grid > 0, "draw_grid")
    require(0 < len(sources) <= 512, "draw_role_coverage")
    placed: dict[str, _Placed] = {}
    for field, role in _ROLES.items():
        for pose in plan[field]:
            key = pose["id"]
            require(
                key not in placed and key in sources and sources[key]["role"] == role,
                "draw_role_coverage",
            )
            placed[key] = _placed(sources[key], pose, spec["outline"], grid)
    require(placed.keys() == sources.keys(), "draw_role_coverage")
    for item in placed.values():
        if item.opening is not None:
            for key in item.members:
                require(
                    key in placed and _inside(item.opening, placed[key].box, grid),
                    "draw_guard_membership",
                )
    for (a, first), (b, second) in combinations(placed.items(), 2):
        if b not in first.members and a not in second.members:
            require(not _overlap(first.box, second.box), "draw_instance_overlap")
    return placed


def _dummies(groups: list[Data], placed: dict[str, _Placed], arrays: Data) -> None:
    used = {
        key
        for bank in arrays.values()
        if bank["border"] is not None
        for key in bank["border"]["members"]
    }
    code = "draw_dummy_pairs"
    for group in groups:
        left, a, b, right = (group[k] for k in ("left", "first", "second", "right"))
        require(
            len({left, a, b, right}) == 4
            and {left, a, b, right} <= placed.keys()
            and not used.intersection((left, right)),
            code,
        )
        require(
            placed[left].role == placed[right].role == "dummy"
            and placed[a].role == placed[b].role == "device"
            and placed[left].variant == placed[right].variant,
            code,
        )
        # The two registered end dummies must flank the active pair on its row.
        # Use doubled centers so odd-sized outlines retain their half-DBU offsets.
        lbox, first, second, rbox = (placed[k].box for k in (left, a, b, right))
        require(
            lbox[2] <= first[0]
            and first[2] <= second[0]
            and second[2] <= rbox[0]
            and first[0] - lbox[2] == rbox[0] - second[2]
            and lbox[2] - lbox[0] == rbox[2] - rbox[0]
            and lbox[1::2] == rbox[1::2]
            and sum(lbox[1::2]) == sum(first[1::2]) == sum(second[1::2]),
            code,
        )
        used.update((left, right))
    require(used == {key for key, item in placed.items() if item.role == "dummy"}, code)


def _symmetry(spec: Data, plan: Data, placed: dict[str, _Placed]) -> int:
    code = "draw_symmetry_pairs"
    required: dict[tuple[str, str, str], str] = {}
    for rule in spec["symmetry"]:
        key = rule["first"], rule["second"], rule["axis"]
        require(key not in required and rule["relation"] in ("same", "reflected"), code)
        required[key] = rule["relation"]
    seen: set[tuple[str, str, str]] = set()
    max_error = 0
    for pair in plan["symmetry"]:
        a, b, axis, center = (pair[k] for k in ("first", "second", "axis", "center"))
        key = a, b, axis
        require(
            a != b
            and a in placed
            and b in placed
            and axis in _MIRROR
            and key not in seen
            and (b, a, axis) not in seen,
            code,
        )
        seen.add(key)
        first, second = placed[a], placed[b]
        require(first.role == second.role, code)
        relation = required.get(key)
        require(relation is not None or first.variant == second.variant, code)
        allowed = {"same": first.orientation, "reflected": _MIRROR[axis][first.orientation]}
        require(
            second.orientation in (allowed.values() if relation is None else (allowed[relation],)),
            "draw_symmetry_orientation",
        )
        # Origins need not coincide with the centers of the registered outlines.
        require(type(center) is int and center % spec["grid"] == 0, "draw_symmetry_axis")
        i = 0 if axis == "x" else 1
        mirror = first.box.copy()
        mirror[i], mirror[i + 2] = 2 * center - first.box[i + 2], 2 * center - first.box[i]
        error = max(abs(u - v) for u, v in zip(mirror, second.box, strict=True))
        max_error = max(error, max_error)
    require(required.keys() <= seen, code)
    require(max_error == 0, "draw_symmetry_axis")
    return max_error


def _measure_arrays(arrays: Data, placed: dict[str, _Placed]) -> Data:
    if not arrays:
        return {}
    metrics = check_arrays(arrays, {k: (item.orientation, item.box) for k, item in placed.items()})
    envelopes: list[list[int]] = []
    for bank in arrays.values():
        keys = {k for g in bank["groups"].values() for k in g["members"]}
        if bank["border"] is not None:
            keys.update(bank["border"]["members"])
        boxes = [placed[k].box for k in keys]
        bounds = [
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        ]
        require(not any(_overlap(bounds, b) for b in envelopes), "draw_array_intrusion")
        envelopes.append(bounds)
        for key, item in placed.items():
            if key not in keys and _overlap(bounds, item.box):
                # Only an enclosing guard may surround the complete bank.
                require(keys <= item.members, "draw_array_intrusion")
    return {"arrays": metrics}


def check_placement(spec: Data, plan: Data) -> Data:
    """Return aggregate DBU metrics only if every registered constraint holds."""
    try:
        placed = _inventory(spec, plan)
        arrays = spec.get("arrays", {})
        _dummies(spec["dummy_pairs"], placed, arrays)
        max_error = _symmetry(spec, plan, placed)
        boxes = [item.box for item in placed.values()]
        return {
            **{field: len(plan[field]) for field in _ROLES},
            **_measure_arrays(arrays, placed),
            "enclosed": sum(len(item.members) for item in placed.values()),
            "dummy_pairs": len(spec["dummy_pairs"]),
            "symmetry_pairs": len(plan["symmetry"]),
            "required_pairs": len(spec["symmetry"]),
            "max_symmetry_error_dbu": max_error,
            "width_dbu": max(b[2] for b in boxes) - min(b[0] for b in boxes),
            "height_dbu": max(b[3] for b in boxes) - min(b[1] for b in boxes),
        }
    except (KeyError, IndexError, TypeError, AttributeError):
        raise Refused("draw_placement_invalid") from None
