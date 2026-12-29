"""Check registered drawing arrays using transformed world boxes only."""

from __future__ import annotations

import re

from cadence_mcp_bridge.personal_registration import Data, Refused, require

_MAX_SITES = 256
_DBU_LIMIT = 100_000_000  # The drawing plan's coordinate envelope.
_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,47}")
_TURN = {"R0": "R180", "R180": "R0", "MX": "MY", "MY": "MX"}

type Point = tuple[int, int]
type Pose = tuple[str, list[int]]
type Sites = dict[Point, tuple[str, str]]


def _identifier(value: object) -> bool:
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _pitch(value: object) -> bool:
    return type(value) is int and 0 < value <= _DBU_LIMIT


def _site(member: str, poses: dict[str, Pose]) -> tuple[Point, str]:
    require(_identifier(member), "draw_array_id")
    try:
        orientation, box = poses[member]
    except KeyError:
        raise Refused("draw_array_pose_missing") from None
    require(orientation in _TURN, "draw_array_orientation")
    require(
        len(box) == 4
        and all(type(v) is int and -_DBU_LIMIT <= v <= _DBU_LIMIT for v in box)
        and box[0] < box[2]
        and box[1] < box[3],
        "draw_array_box",
    )
    # Use the registered box centre, which may be a half-DBU in either axis.
    return (box[0] + box[2], box[1] + box[3]), orientation


def _sites(members: list[str], group: str, poses: dict[str, Pose], sites: Sites) -> None:
    for member in members:
        centre, orientation = _site(member, poses)
        require(centre not in sites, "draw_array_duplicate_site")
        sites[centre] = (group, orientation)


def _pairs(sites: Sites, centre: Point, policy: str) -> int:
    if policy == "same":
        orientations = {orientation for _, orientation in sites.values()}
        require(len(orientations) <= 1, "draw_array_orientation")
    count = 0
    for position, (group, orientation) in sites.items():
        opposite = (2 * centre[0] - position[0], 2 * centre[1] - position[1])
        require(opposite in sites and sites[opposite][0] == group, "draw_array_opposite_group")
        if policy == "opposite":
            # A self-paired central site has no distinct 180-degree mate.
            require(sites[opposite][1] == _TURN[orientation], "draw_array_orientation")
        count += int(position < opposite)
    return count


def _check(rule: Data, poses: dict[str, Pose]) -> Data:
    rows, columns = rule["rows"], rule["columns"]
    px, py = rule["pitch"]
    policy = rule["orientation"]
    require("border" in rule, "draw_array_border")
    border = rule["border"]
    groups = rule["groups"]
    require(
        type(rows) is int
        and type(columns) is int
        and rows > 0
        and columns > 0
        and _pitch(px)
        and _pitch(py),
        "draw_array_grid",
    )
    extra = 0 if border is None else 2
    require((rows + extra) * (columns + extra) <= _MAX_SITES, "draw_array_size")
    require(policy in ("same", "opposite"), "draw_array_orientation")
    require(policy == "same" or rows % 2 == 0 or columns % 2 == 0, "draw_array_orientation")

    active: Sites = {}
    require(
        sum(len(group["members"]) for group in groups.values()) == rows * columns,
        "draw_array_active_count",
    )
    for name, group in groups.items():
        require(_identifier(name), "draw_array_id")
        require(group["members"], "draw_array_active_count")
        _sites(group["members"], name, poses, active)
    x0 = min(x for x, _ in active)
    y0 = min(y for _, y in active)
    centre = (x0 + (columns - 1) * px, y0 + (rows - 1) * py)
    grid = {(x0 + 2 * px * x, y0 + 2 * py * y) for y in range(rows) for x in range(columns)}
    require(active.keys() == grid, "draw_array_grid")
    pair_count = _pairs(active, centre, policy)

    outer: Sites = {}
    if border is not None:
        ring = {
            (x0 + 2 * px * x, y0 + 2 * py * y)
            for y in range(-1, rows + 1)
            for x in range(-1, columns + 1)
        } - grid
        require(len(border["members"]) == len(ring), "draw_array_border")
        _sites(border["members"], "", poses, outer)
        require(outer.keys() == ring, "draw_array_border")
        pair_count += _pairs(outer, centre, policy)

    summaries: Data = {}
    centres: dict[str, list[Point]] = {name: [] for name in groups}
    for position, (group, _) in active.items():
        centres[group].append(position)
    for name, positions in centres.items():
        count = len(positions)
        require(
            sum(p[0] for p in positions) == count * centre[0]
            and sum(p[1] for p in positions) == count * centre[1],
            "draw_array_centroid",
        )
        summaries[name] = {
            "count": count,
            "registered_total": count * rule["unit_value"],
            "center2_dbu": list(centre),
        }

    return {
        "active_units": len(active),
        "border_units": len(outer),
        "opposite_pairs": pair_count,
        "center2_dbu": list(centre),
        "groups": summaries,
        "max_centroid_error_dbu": 0,
    }


def check_arrays(arrays: Data, poses: dict[str, tuple[str, list[int]]]) -> Data:
    """Measure optional, previously validated site arrays without editing the plan.

    The host validates registration, terminal order/nets, totals, macro geometry,
    outline, and overlap. Unrelated poses do not enter these geometry checks.
    A failed check raises Refused with a fixed reason code.
    """
    result: Data = {}
    for name, definition in arrays.items():
        require(_identifier(name), "draw_array_id")
        result[name] = _check(definition, poses)
    return result
