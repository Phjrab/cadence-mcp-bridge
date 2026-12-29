"""Physical duplicate detection for expanded drawings under one fixed registration.

Instance and pin IDs are logical bindings. Rectangle IDs and enumeration order
are incidental. Compare the union of metal on each net and layer, retaining
separate bottom, top, cut and optional process mask footprints for each layer.
This key is for novelty only. Save/reopen must still compare the exact inventory.
"""

from __future__ import annotations

import hashlib
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterator
from functools import reduce
from itertools import groupby
from operator import or_

from .personal_draw_data import MAX_RECTANGLES, check_rectangle_limit
from .personal_registration import Data, Refused, encode, require

type _Box = tuple[int, int, int, int]
_INVALID = "draw_identity_inventory"


def _rows(value: object, limit: int, *fields: str) -> list[Data]:
    if type(value) is not list or len(value) > limit:
        raise Refused(_INVALID)
    keys = set(fields)
    for row in value:
        require(type(row) is dict and row.keys() == keys, _INVALID)
        for key in keys - {"box", "at"}:
            require(type(row[key]) is str and 0 < len(row[key]) <= 48, _INVALID)
    return value


def _coordinates(value: object, size: int) -> list[int]:
    if (
        type(value) is not list
        or len(value) != size
        or any(type(x) is not int or abs(x) > 100_000_000 for x in value)
    ):
        raise Refused(_INVALID)
    return value


def _box(value: object) -> _Box:
    x, y, u, v = _coordinates(value, 4)
    require(x < u and y < v, _INVALID)
    return x, y, u, v


def _profiles(boxes: list[_Box], axis: int, samples: list[int]) -> Iterator[tuple[int, int]]:
    """Emit a profile only where the union changes along the sweep axis.

    Bit j samples the perpendicular half-open interval starting at samples[j].
    Each integer in levels stores one binary digit of all coverage counts.
    Adding or removing an interval updates those counts in parallel with
    carry or borrow. Overlapping rectangles can therefore end independently.
    """
    other = 1 - axis
    events = sorted(
        (box[axis + offset], entering, box[other], box[other + 2])
        for box in boxes
        for offset, entering in ((0, True), (2, False))
    )
    levels = [0] * len(boxes).bit_length()
    previous = 0
    for coordinate, batch in groupby(events, key=lambda event: event[0]):
        for _, entering, low, high in batch:
            start, end = bisect_left(samples, low), bisect_left(samples, high)
            mask = (1 << end) - (1 << start)
            for digit, before in enumerate(levels):
                if not mask:
                    break
                levels[digit] ^= mask
                mask &= before if entering else ~before
            require(mask == 0, _INVALID)
        covered = reduce(or_, levels, 0)
        if covered != previous:
            yield coordinate, covered
            previous = covered


def geometry_key(inventory: Data) -> str:
    """Return a deterministic SHA-256 key for a validated, expanded inventory.

    The caller must separately bind the source, site and rule pack. The first
    sweep finds the visible horizontal boundaries. The second uses precisely
    those intervals, so hidden edges from input segmentation never enter the
    digest. Profiles stream into the hash without allocating a coordinate grid
    or retaining an output rectangle for every intersection.
    """
    require(
        type(inventory) is dict and inventory.keys() == {"instances", "pins", "rectangles"},
        _INVALID,
    )
    instances = _rows(inventory["instances"], 512, "id", "at", "orientation")
    pins = _rows(inventory["pins"], 256, "id", "net", "layer", "box")
    rectangles = _rows(inventory["rectangles"], MAX_RECTANGLES, "id", "net", "layer", "box", "kind")
    check_rectangle_limit(rectangles, _INVALID)
    for rows in (instances, pins):
        require(len({row["id"] for row in rows}) == len(rows), _INVALID)
    for row in instances:
        _coordinates(row["at"], 2)
        require(row["orientation"] in ("R0", "MY", "MX", "R180"), _INVALID)
    for row in pins:
        _box(row["box"])
    groups: dict[tuple[str, str, str], list[_Box]] = defaultdict(list)
    for row in rectangles:
        kind, net, layer = row["kind"], row["net"], row["layer"]
        require(kind in ("wire", "bottom", "top", "cut", "enclosure"), _INVALID)
        box = _box(row["box"])
        if kind in ("wire", "bottom", "top"):
            groups["metal", net, layer].append(box)
        if kind != "wire":
            groups[kind, net, layer].append(box)

    digest = hashlib.sha256(b"draw-geometry-v1\n")
    for rows in (instances, pins):
        digest.update(encode(sorted(rows, key=lambda item: item["id"])) + b"\n")
    for group, boxes in sorted(groups.items()):
        xs = sorted({edge for x, _, u, _ in boxes for edge in (x, u)})
        ys = [y for y, _ in _profiles(boxes, 1, xs)]
        digest.update(encode((group, ys)) + b"\n")
        for x, profile in _profiles(boxes, 0, ys):
            digest.update(encode((x, format(profile, "x"))) + b"\n")
    return digest.hexdigest()
