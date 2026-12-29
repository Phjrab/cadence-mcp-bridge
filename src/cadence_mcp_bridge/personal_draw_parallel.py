"""Review parallel area reductions against fixed source and child inventories."""

from __future__ import annotations

from collections import Counter

from .personal_draw_data import local_geometry
from .personal_registration import Data, Refused, require, sha

_BAD = "draw_parallel_inventory"


def _fields(data: Data, *keys: str) -> None:
    require(type(data) is dict and data.keys() == set(keys), _BAD)


def _nets(device: Data) -> dict[str, str]:
    result: dict[str, str] = {}
    for contact in device["access"]:
        name, net = contact["terminal"], contact["net"]
        require(result.setdefault(name, net) == net, _BAD)
    return result


def _child(
    site: Data, owner: str, record: Data, terminals: list[str], model: str
) -> tuple[Data, dict[str, str]]:
    # Use a single verified level. Nested declarations cannot multiply the budget.
    _fields(record, "site", "site_sha256", "layout_sha256", "lvs_sha256")
    child = record["site"]
    require(sha(child) == record["site_sha256"], _BAD)
    placement = site["drawing"]["instances"][owner]
    key = placement["variant"]
    master = site["drawing_oa"]["variants"][key]
    binding = site["drawing_bindings"]["variants"][key]
    require(
        binding["kind"] == "child"
        and binding["layout_sha256"] == master["layout_sha256"] == record["layout_sha256"]
        and binding["lvs"]["report_sha256"] == record["lvs_sha256"]
        and child["cell"] == master["cell"]
        and child["reports"]["parallel_area_model"] == model
        and child["deck_sha256"] == site["deck_sha256"]
        and child["runset_sha256"] == site["runset_sha256"]
        and "parallel_areas" not in child["drawing_bindings"],
        _BAD,
    )
    library = master["library"]
    witness = {"library": library, "path": site["drawing_oa"]["libraries"][library]}
    require(child["targets"].count(witness) == 1, _BAD)
    spec = child["drawing"]
    # A nested certificate must pass the same checks as a standalone site.
    # Reject recursion above, before resolving the parent validator.
    from .personal_draw import check_registration

    check_registration(child)
    require(
        child["reports"]["pack_sha256"] == child["geometry"]["rule_pack"]
        and child["reports"]["source_sha256"] == child["source_sha256"]
        and child["reports"]["cell"] == child["cell"]
        and child["geometry"]["scale"] == site["geometry"]["scale"],
        _BAD,
    )
    # Each unit belongs to exactly one reviewed bank. No dummy, hidden device,
    # inaccessible electrode or alias between two ports can add a reduction.
    members: set[str] = set()
    for bank in spec["arrays"].values():
        require(bank["border"] is None and bank["terminals"] == terminals, _BAD)
        for group in bank["groups"].values():
            require(members.isdisjoint(group["members"]), _BAD)
            members.update(group["members"])
    require(members == set(spec["instances"]), _BAD)
    exposed = _nets(placement)
    require(exposed.keys() == spec["pins"].keys(), _BAD)
    links = {pin["net"]: exposed[name] for name, pin in spec["pins"].items()}
    require(len(links) == len(set(links.values())) == len(exposed), _BAD)
    return child, links


def _identity(site: Data, device: Data, model: str) -> tuple[str, str]:
    key = device["variant"]
    bound = site["drawing_bindings"]["variants"][key]
    native = site["drawing_oa"]["variants"][key]
    require(
        device["role"] == "device" and bound["kind"] == "primitive" and native["cell"] == model,
        _BAD,
    )
    from .personal_draw import check_master_geometry
    from .personal_draw_oa import _contacts, _parameters

    _parameters(native, bound)
    grid = site["drawing"]["grid"]
    faces = _contacts(native, site["drawing_oa"]["layers"], device, grid)
    check_master_geometry(device, native, bound, site["geometry"]["scale"], faces, grid)
    return bound["parameters_sha256"], sha([native, local_geometry(device)])


def _owner_limits(site: Data) -> dict[str | None, int]:
    """Derive a two-sided upper bound. No caller-supplied count is accepted."""
    binding = site["drawing_bindings"]
    review = binding["parallel_areas"]
    _fields(review, "source_sha256", "model", "terminals", "units", "children")
    model = review["model"]
    terminals, units, children = review["terminals"], review["units"], review["children"]
    require(
        review["source_sha256"] == binding["source_sha256"] == site["source_sha256"]
        and site["reports"]["source_sha256"] == site["source_sha256"]
        and site["reports"]["cell"] == binding["cell"] == site["cell"]
        and site["reports"]["pack_sha256"]
        == binding["pack_sha256"]
        == site["geometry"]["rule_pack"]
        and site["reports"]["schematic_library"] == binding["source_library"]
        and model == site["reports"]["parallel_area_model"]
        and type(model) is str
        and model
        and model.lower() != "mos"
        and "arrays" not in site["drawing"]
        and type(terminals) is list
        and len(terminals) == len(set(terminals)) == 2
        and type(units) is dict
        and 2 <= len(units) <= 512
        and type(children) is dict
        and 0 < len(children) <= 128,
        _BAD,
    )
    devices = site["drawing"]["instances"]
    direct = {
        name: d
        for name, d in devices.items()
        if site["drawing_oa"]["variants"][d["variant"]]["cell"] == model
    }
    expected: dict[tuple[str | None, str], tuple[Data, dict[str, str]]] = {
        (None, key): (site, {}) for key in direct
    }
    for owner, record in children.items():
        child, mapping = _child(site, owner, record, terminals, model)
        for member in child["drawing"]["instances"]:
            expected[owner, member] = child, mapping
        require(len(expected) <= 512, _BAD)
    sizes: Counter[tuple[str | None, str, str, str]] = Counter()
    for source_id, unit in units.items():
        _fields(unit, "owner", "member", "nets", "parameters_sha256")
        owner, member = unit["owner"], unit["member"]
        require(bool(source_id) and (owner, member) in expected, _BAD)
        catalog, links = expected.pop((owner, member))
        device = catalog["drawing"]["instances"][member]
        params, geometry = _identity(catalog, device, model)
        require(params == unit["parameters_sha256"], _BAD)
        ports = _nets(device)
        require(set(ports) == set(terminals), _BAD)
        nets = [ports[k] if owner is None else links[ports[k]] for k in terminals]
        require(nets == unit["nets"] and nets[0] != nets[1], _BAD)
        sizes[owner, geometry, nets[0], nets[1]] += 1
    pairs = sum(n - 1 for n in sizes.values())
    require(not expected and 0 < pairs <= 256 and max(sizes.values()) <= 256, _BAD)
    limits: Counter[str | None] = Counter()
    for (owner, _, _, _), size in sizes.items():
        limits[owner] += 2 * (size - 1)
    return dict(limits)


def reduction_limit(site: Data) -> int:
    try:
        return sum(_owner_limits(site).values())
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, RecursionError):
        raise Refused(_BAD) from None
