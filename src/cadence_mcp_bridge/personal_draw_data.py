"""Closed, data-only drawing plans and integer rectangle expansion.

The client supplies logical selectors. Only the registered site knows the
physical variants. Placement and connectivity checks consume this projection.
"""

from __future__ import annotations

import re
from itertools import pairwise

from cadence_mcp_bridge.personal_registration import Data, Refused, require

_LIMIT = 100_000_000
_PLACED = 512
_PAIRS = 512
_ROUTES = 2048
_SEGMENTS = 4096
_VIAS = 1024
_PINS = 256
_FIXED = 8192
_LAYERS = 128
_NETS = 2048
_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,47}")
_ORIENTATIONS = ("R0", "MY", "MX", "R180")
_ROLES = {"devices": "device", "dummies": "dummy", "guards": "guard"}


def plan_schema() -> Data:
    """Return a fresh inline MCP argument schema without site or transport fields."""

    def record(**fields: Data) -> Data:
        return {
            "type": "object",
            "properties": fields,
            "additionalProperties": False,
            "required": list(fields),
        }

    def rows(item: Data, upper: int, lower: int = 0) -> Data:
        return {"type": "array", "items": item, "minItems": lower, "maxItems": upper}

    name = {
        "type": "string",
        "pattern": f"^{_ID.pattern}$",
        # Some schema engines match '$' immediately before a trailing newline.
        "not": {"pattern": "[^A-Za-z0-9_]"},
        "minLength": 1,
        "maxLength": 48,
    }
    dbu = {"type": "integer", "minimum": -_LIMIT, "maximum": _LIMIT}
    point = rows(dbu, 2, 2)
    pose = record(id=name, at=point, orientation={"type": "string", "enum": list(_ORIENTATIONS)})
    return record(
        version={"type": "integer", "const": 1},
        devices=rows(pose, _PLACED),
        dummies=rows(pose, _PLACED),
        guards=rows(pose, _PLACED),
        symmetry=rows(
            record(
                first=name, second=name, axis={"type": "string", "enum": ["x", "y"]}, center=dbu
            ),
            _PAIRS,
        ),
        routes=rows(
            record(
                net=name,
                layer=name,
                width={"type": "integer", "minimum": 2, "maximum": _LIMIT, "multipleOf": 2},
                points=rows(point, _SEGMENTS + 1, 2),
            ),
            _ROUTES,
        ),
        vias=rows(record(net=name, via=name, at=point), _VIAS),
        pins=rows(record(id=name, net=name, layer=name, box=rows(dbu, 4, 4)), _PINS),
    )


def _record(value: object, *fields: str) -> Data:
    if (
        type(value) is not dict
        or len(value) != len(fields)
        or any(type(k) is not str or k not in fields for k in value)
    ):
        raise Refused("draw_fields")
    return value


def _rows(value: object, limit: int, minimum: int = 0) -> list[object]:
    if type(value) is not list or not minimum <= len(value) <= limit:
        raise Refused("draw_count")
    return value


def _number(value: object, minimum: int = -_LIMIT) -> int:
    if type(value) is not int or not minimum <= value <= _LIMIT:
        raise Refused("draw_integer")
    return value


def _name(value: object) -> str:
    if type(value) is not str or not _ID.fullmatch(value):
        raise Refused("draw_identifier")
    return value


def _index(value: object, limit: int) -> Data:
    if type(value) is not dict or len(value) > limit:
        raise Refused("draw_index")
    for key in value:
        _name(key)
    return value


def _point(value: object, grid: int = 1) -> list[int]:
    point = [_number(n) for n in _rows(value, 2, 2)]
    require(all(n % grid == 0 for n in point), "draw_grid")
    return point


def _inside(outer: list[int], inner: list[int]) -> bool:
    return (
        outer[0] <= inner[0]
        and outer[1] <= inner[1]
        and inner[2] <= outer[2]
        and inner[3] <= outer[3]
    )


def _box(value: object, grid: int = 1, outer: list[int] | None = None) -> list[int]:
    box = [_number(n) for n in _rows(value, 4, 4)]
    require(box[0] < box[2] and box[1] < box[3], "draw_box")
    require(all(n % grid == 0 for n in box), "draw_grid")
    require(outer is None or _inside(outer, box), "draw_bounds")
    return box


def transform(box: list[int], at: list[int], orientation: str) -> list[int]:
    """Orient a local rectangle about the origin, then translate in world DBU."""
    x0, y0, x1, y1 = _box(box)
    x, y = _point(at)
    require(_name(orientation) in _ORIENTATIONS, "draw_orientation")
    if orientation in ("MY", "R180"):
        x0, x1 = -x1, -x0
    if orientation in ("MX", "R180"):
        y0, y1 = -y1, -y0
    return _box([x + x0, y + y0, x + x1, y + y1])


def _symmetry(rows: object, ids: set[str], *, client: bool) -> set[tuple[str, str, str]]:
    result: set[tuple[str, str, str]] = set()
    for raw in _rows(rows, _PAIRS):
        row = _record(raw, "first", "second", "axis", "center" if client else "relation")
        a, b, axis = _name(row["first"]), _name(row["second"]), _name(row["axis"])
        require(a != b and a in ids and b in ids and axis in ("x", "y"), "draw_symmetry")
        require((a, b, axis) not in result and (b, a, axis) not in result, "draw_symmetry")
        result.add((a, b, axis))
        if client:
            _number(row["center"])
        else:
            require(_name(row["relation"]) in ("same", "reflected"), "draw_symmetry")
    return result


def _client(plan: Data) -> set[tuple[str, str, str]]:
    _record(plan, "version", *_ROLES, "symmetry", "routes", "vias", "pins")
    require(_number(plan["version"]) == 1, "draw_version")
    placed: set[str] = set()
    for section in _ROLES:
        for raw in _rows(plan[section], _PLACED - len(placed)):
            pose = _record(raw, "id", "at", "orientation")
            key = _name(pose["id"])
            require(key not in placed, "draw_duplicate_instance")
            placed.add(key)
            _point(pose["at"])
            require(_name(pose["orientation"]) in _ORIENTATIONS, "draw_orientation")
    pairs = _symmetry(plan["symmetry"], placed, client=True)
    remaining = _SEGMENTS
    for raw in _rows(plan["routes"], _ROUTES):
        wire = _record(raw, "net", "layer", "width", "points")
        _name(wire["net"])
        _name(wire["layer"])
        width = _number(wire["width"], 2)
        require(width % 2 == 0, "draw_width")
        points = [_point(p) for p in _rows(wire["points"], remaining + 1, 2)]
        remaining -= len(points) - 1
        for (x, y), (u, v) in pairwise(points):
            require((x == u) != (y == v), "draw_segment")
            require(max(abs(x), abs(u), abs(y), abs(v)) + width // 2 <= _LIMIT, "draw_bounds")
    for raw in _rows(plan["vias"], _VIAS):
        via = _record(raw, "net", "via", "at")
        _name(via["net"])
        _name(via["via"])
        _point(via["at"])
    pins: set[str] = set()
    for raw in _rows(plan["pins"], _PINS):
        pin = _record(raw, "id", "net", "layer", "box")
        key = _name(pin["id"])
        require(key not in pins, "draw_duplicate_pin")
        pins.add(key)
        _name(pin["net"])
        _name(pin["layer"])
        _box(pin["box"])
    return pairs


def validate_plan(plan: Data) -> None:
    """Reject malformed or excessive client inputs before accessing the site."""
    _client(plan)


def _selection(raw: object, choices: set[str], minimum: int = 1) -> set[str]:
    rows = _rows(raw, len(choices), minimum)
    selected = {_name(row) for row in rows}
    require(len(selected) == len(rows) and selected <= choices, "draw_selection")
    return selected


def _templates(spec: Data, grid: int) -> set[str]:
    layers = _index(spec["layers"], _LAYERS)
    for raw in layers.values():
        rules = _record(raw, "width", "space", "area")
        for n in rules.values():
            _number(n, 1)
    cuts: set[str] = set()
    for raw in _index(spec["vias"], _LAYERS).values():
        via = _record(raw, "lower", "upper", "cut_layer", "cut", "bottom", "top", "space")
        lower, upper, cut = _name(via["lower"]), _name(via["upper"]), _name(via["cut_layer"])
        require(
            lower != upper and lower in layers and upper in layers and cut not in layers,
            "draw_via_layers",
        )
        cuts.add(cut)
        _number(via["space"], 1)
        bottom = _box(via["bottom"], grid)
        top = _box(via["top"], grid)
        opening = _box(via["cut"], grid)
        require(_inside(bottom, opening) and _inside(top, opening), "draw_via_enclosure")
    return cuts


def _instances(spec: Data, grid: int, cuts: set[str]) -> set[str]:
    instances = _index(spec["instances"], _PLACED)
    ids = set(instances)
    remaining = _FIXED
    for key, raw in instances.items():
        row = _record(
            raw,
            "role",
            "box",
            "orientations",
            "access",
            "blockages",
            "opening",
            "contains",
            "variant",
        )
        require(_name(row["role"]) in _ROLES.values(), "draw_role")
        _name(row["variant"])
        _selection(row["orientations"], set(_ORIENTATIONS))
        body = _box(row["box"], grid)
        terminals: dict[str, str] = {}
        for shape in _rows(row["access"], remaining):
            contact = _record(shape, "terminal", "net", "layer", "box")
            terminal = _name(contact["terminal"])
            net = _name(contact["net"])
            require(
                net in spec["nets"]
                and terminals.setdefault(terminal, net) == net
                and _name(contact["layer"]) in spec["layers"],
                "draw_terminal",
            )
            _box(contact["box"], grid, body)
            remaining -= 1
        for shape in _rows(row["blockages"], remaining):
            obstacle = _record(shape, "layer", "box")
            layer = _name(obstacle["layer"])
            require(layer in spec["layers"] or layer in cuts, "draw_blockage_layer")
            _box(obstacle["box"], grid, body)
            remaining -= 1
        contained = _selection(row["contains"], ids, 0)
        if row["role"] == "guard":
            _box(row["opening"], grid, body)
            require(key not in contained, "draw_guard")
        else:
            require(row["opening"] is None and not contained, "draw_guard")
    return ids


def _registration(spec: Data) -> set[tuple[str, str, str]]:
    _record(
        spec,
        "grid",
        "outline",
        "nets",
        "separation",
        "layers",
        "vias",
        "instances",
        "pins",
        "symmetry",
        "dummy_pairs",
    )
    grid = _number(spec["grid"], 1)
    _box(spec["outline"], grid)
    nets = _index(spec["nets"], _NETS)
    kinds = {_name(value) for value in nets.values()}
    require(kinds <= {"signal", "sensitive", "clock", "supply", "ground"}, "draw_net_role")
    separation = _number(spec["separation"], 0)
    require(separation > 0 or not {"sensitive", "clock"} <= kinds, "draw_separation")
    cuts = _templates(spec, grid)
    ids = _instances(spec, grid, cuts)
    for raw in _index(spec["pins"], _PINS).values():
        pin = _record(raw, "net", "layers", "direction")
        require(_name(pin["net"]) in nets, "draw_pin_net")
        require(_name(pin["direction"]) in ("input", "output", "inputOutput"), "draw_direction")
        _selection(pin["layers"], set(spec["layers"]))
    pairs: set[tuple[str, ...]] = set()
    for raw in _rows(spec["dummy_pairs"], _PAIRS):
        pair = _record(raw, "left", "right", "first", "second")
        keys = tuple(_name(pair[k]) for k in ("left", "right", "first", "second"))
        require(len(set(keys)) == 4 and set(keys) <= ids and keys not in pairs, "draw_dummy_pair")
        roles = tuple(spec["instances"][k]["role"] for k in keys)
        require(roles == ("dummy", "dummy", "device", "device"), "draw_dummy_pair")
        pairs.add(keys)
    return _symmetry(spec["symmetry"], ids, client=False)


def _placements(spec: Data, plan: Data) -> list[Data]:
    catalog = spec["instances"]
    result: list[Data] = []
    for section, role in _ROLES.items():
        for pose in plan[section]:
            key, orientation = pose["id"], pose["orientation"]
            require(key in catalog and catalog[key]["role"] == role, "draw_instance")
            entry = catalog[key]
            require(orientation in entry["orientations"], "draw_orientation")
            at = _point(pose["at"], spec["grid"])
            _box(transform(entry["box"], at, orientation), spec["grid"], spec["outline"])
            result.append({"id": key, "at": at, "orientation": orientation})
    # The client preflight already established global uniqueness across roles.
    require(len(result) == len(catalog), "draw_missing_instance")
    return result


def _pins(spec: Data, plan: Data) -> list[Data]:
    pins: list[Data] = []
    require(len(plan["pins"]) == len(spec["pins"]), "draw_missing_pin")
    for pin in plan["pins"]:
        key, net, layer = pin["id"], pin["net"], pin["layer"]
        require(key in spec["pins"], "draw_pin")
        registered = spec["pins"][key]
        require(registered["net"] == net and layer in registered["layers"], "draw_pin_binding")
        pins.append(
            {
                "id": key,
                "net": net,
                "layer": layer,
                "box": _box(pin["box"], spec["grid"], spec["outline"]),
            }
        )
    return pins


def _rectangles(spec: Data, plan: Data) -> list[Data]:
    grid = spec["grid"]
    result: list[Data] = []

    def add(name: str, kind: str, net: str, layer: str, box: list[int]) -> None:
        result.append(
            {
                "id": name,
                "kind": kind,
                "net": net,
                "layer": layer,
                "box": _box(box, grid, spec["outline"]),
            }
        )

    for i, wire in enumerate(plan["routes"]):
        net, layer, width = wire["net"], wire["layer"], wire["width"]
        require(net in spec["nets"] and layer in spec["layers"], "draw_route_binding")
        require(width >= spec["layers"][layer]["width"] and width % (2 * grid) == 0, "draw_width")
        radius = width // 2
        points = (_point(p, grid) for p in wire["points"])
        for j, ((x, y), (u, v)) in enumerate(pairwise(points)):
            box = [min(x, u) - radius, min(y, v) - radius, max(x, u) + radius, max(y, v) + radius]
            add(f"W{i}_{j}", "wire", net, layer, box)
    for i, via in enumerate(plan["vias"]):
        net, key = via["net"], via["via"]
        require(net in spec["nets"] and key in spec["vias"], "draw_via_binding")
        at = _point(via["at"], grid)
        template = spec["vias"][key]
        for kind, layer in (("bottom", "lower"), ("top", "upper"), ("cut", "cut_layer")):
            add(f"V{i}_{kind}", kind, net, template[layer], transform(template[kind], at, "R0"))
    return result


def validate_spec(spec: Data) -> None:
    """Only a validated constraint set may be returned by local discovery."""
    _registration(spec)


def expand_plan(spec: Data, plan: Data) -> Data:
    """Bind the complete request to the site and return detached, ordered geometry."""
    pairs = _client(plan)
    require(_registration(spec) <= pairs, "draw_required_symmetry")
    return {
        "instances": _placements(spec, plan),
        "rectangles": _rectangles(spec, plan),
        "pins": _pins(spec, plan),
    }
