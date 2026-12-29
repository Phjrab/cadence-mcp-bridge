"""Strict, operator-bound LVS comparison sections for registered drawings.

The optional lvs_sections inventory belongs to the authenticated site. It pins
a postorder of explicit comparisons and the digest of the normalized reduction
rows for each section. Never learn these pins from a pending verification.
The native projections are kept intact for the report fingerprint.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction

from . import layout_assura_reports as ar
from .layout_models import ZERO_DIGEST
from .personal_draw_oa import _contacts, _keys, _MeasuredParameter, _name, _parameters, _target
from .personal_draw_parallel import _owner_limits
from .personal_geometry import _Parameter
from .personal_registration import Data, sha


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError("invalid_lvs_section")


def _digest(pin: str) -> str:
    _require(pin != ZERO_DIGEST and re.fullmatch("[a-f0-9]{64}", pin) is not None)
    return pin


@dataclass(frozen=True)
class _Section:
    source: str
    layout: str
    rows_sha256: str
    model: str | None
    areas: int
    series: tuple[Fraction, Fraction, int] | None
    area_only: bool = False


def _dimension(parameter: _Parameter) -> Fraction:
    # Use exactly the decimal literal independently checked by the OA renderer.
    if isinstance(parameter, _MeasuredParameter):
        literal = parameter.round_trip_literal()
        if literal is not None:
            return Fraction(literal)
    return Fraction(parameter.value)


def _series(site: Data, spec: Data) -> tuple[Fraction, Fraction, int]:
    """One visible, non-shorted primitive with equal segments in report units."""
    from .personal_draw import check_master_geometry

    _keys(
        spec,
        {"instance", "model", "parameters_sha256", "connection", "segments", "width", "length"},
    )
    drawing = site["drawing"]
    device = drawing["instances"][spec["instance"]]
    key = device["variant"]
    binding = site["drawing_bindings"]["variants"][key]
    oa = site["drawing_oa"]
    master = oa["variants"][key]
    _require(device["role"] == "device" and binding["kind"] == "primitive")
    _require(_name(master["cell"]) == spec["model"])
    _require(binding["parameters_sha256"] == _digest(spec["parameters_sha256"]))
    params = {p.name: p for p in _parameters(master, binding)}
    names = [spec[k] for k in ("connection", "segments", "width", "length")]
    _require(len(set(names)) == 4)
    connection, count, width, length = (params[n] for n in names)
    _require(connection.kind == "string" and connection.value == "Series")
    _require(count.kind == "int" and type(count.value) is int and 2 <= count.value <= 256)
    _require(width.kind == length.kind == "float")
    w, unit = _dimension(width), _dimension(length)
    _require(w > 0 and unit > 0)
    nets: dict[str, str] = {}
    for pin in device["access"]:
        _require(nets.setdefault(pin["terminal"], pin["net"]) == pin["net"])
    _require(len(nets) == len(set(nets.values())) == 2)
    grid = drawing["grid"]
    faces = _contacts(master, oa["layers"], device, grid)
    check_master_geometry(device, master, binding, site["geometry"]["scale"], faces, grid)
    return w, unit, int(count.value)


def _sections(site: Data, revision: int, target: str, area_limit: int) -> list[_Section]:
    sections: list[_Section] = []
    seen = {site["cell"]}
    identities: dict[str, tuple[str, str]] = {}
    libraries: dict[str, str] = {}
    edges: list[tuple[str, str]] = []

    def visit(current: Data, rev: int, library: str, ancestors: set[str], limit: int) -> None:
        _require(len(ancestors) <= 8)
        dest, refs = _target(current, rev)
        _require(dest.library == library)
        for ref in [*refs, dest]:
            _require(libraries.setdefault(ref.library, ref.path) == ref.path)
        _require(len(libraries) == len(set(libraries.values())))
        bound, reports = current["drawing_bindings"], current["reports"]
        cell, source_lib = current["cell"], bound["source_library"]
        _require(
            reports["cell"] == cell
            and reports["source_sha256"] == bound["source_sha256"]
            and reports["pack_sha256"] == bound["pack_sha256"]
            and source_lib == site["drawing_bindings"]["source_library"]
            and current["geometry"]["scale"] == site["geometry"]["scale"]
            and current["deck_sha256"] == site["deck_sha256"]
            and current["runset_sha256"] == site["runset_sha256"]
            and bound["pack_sha256"] == site["drawing_bindings"]["pack_sha256"]
        )
        review = bound["lvs_sections"]
        _keys(review, {"source_sha256", "top_sha256", "children", "series"})
        _require(review["source_sha256"] == bound["source_sha256"])
        children = review["children"]
        _require(type(children) is list and len(children) <= len(bound["variants"]))
        budgets: dict[str, list[int]] = {}
        if "parallel_areas" in bound:
            _name(reports["parallel_area_model"])
            limits = _owner_limits(current)
            limit = sum(limits.values())
            for owner, size in limits.items():
                if owner is not None:
                    variant = current["drawing"]["instances"][owner]["variant"]
                    budgets.setdefault(variant, []).append(size)
        masters = current["drawing_oa"]["variants"]
        for key, data in bound["variants"].items():
            if data["kind"] == "child":
                master = masters[key]
                _parameters(master, data)
                name = _name(master["cell"])
                identity = (_name(master["library"]), data["layout_sha256"])
                edges.append((cell, name))
                _require(name not in ancestors and name != cell and identity[0] != source_lib)
                _require(identities.setdefault(name, identity) == identity)

        for entry in children:
            fields = {"variant", "layout_sha256", "lvs_sha256", "rows_sha256"}
            nested = "site" in entry
            if nested:
                fields.update({"site", "site_sha256", "revision"})
            _keys(entry, fields)
            key = entry["variant"]
            master, data = masters[key], bound["variants"][key]
            name, lib = master["cell"], master["library"]
            _require(name not in seen and len(seen) <= 512 and data["kind"] == "child")
            seen.add(name)
            _require(entry["layout_sha256"] == data["layout_sha256"])
            _require(entry["lvs_sha256"] == data["lvs"]["report_sha256"])
            pin = _digest(entry["rows_sha256"])
            # A bank compared separately cannot also fund reductions at the parent.
            caps = budgets.get(key, [])
            limit -= sum(caps)
            if nested:
                _require(not caps)
                child = entry["site"]
                _require(sha(child) == _digest(entry["site_sha256"]) and child["cell"] == name)
                _require(child["drawing_bindings"]["lvs_sections"]["top_sha256"] == pin)
                _require(
                    child["reports"].get("parallel_area_model") is None
                    or "parallel_areas" in child["drawing_bindings"]
                )
                visit(child, entry["revision"], lib, ancestors | {cell}, 0)
            else:
                # Only an existing reviewed bank can authorize leaf area reductions.
                sections.append(
                    _Section(
                        f"{name} schematic {source_lib}",
                        f"{name} layout {lib}",
                        pin,
                        reports.get("parallel_area_model"),
                        min(caps, default=0),
                        None,
                        area_only=bool(caps),
                    )
                )
        series = review["series"]
        sections.append(
            _Section(
                f"{cell} schematic {source_lib}",
                f"{cell} layout {library}",
                _digest(review["top_sha256"]),
                reports.get("parallel_area_model"),
                limit,
                None if series is None else _series(current, series),
            )
        )

    visit(site, revision, target, set(), area_limit)
    order = {s.source.split()[0]: i for i, s in enumerate(sections)}
    _require(all(child not in order or order[child] < order[parent] for parent, child in edges))
    return sections


_VALUE = r"([0-9]{1,9}(?:\.[0-9]{1,12})?(?:[eE][+-]?[0-9]{1,2})?)"


def _groups(section: _Section, rows: list[str]) -> tuple[int, int]:
    _require(len(rows) % 4 == 0 and sha(rows) == section.rows_sha256)
    parallel: list[str] = []
    steps = 0
    for i in range(0, len(rows), 4):
        if rows[i] != "** Series resistors combined:":
            parallel.extend(rows[i : i + 4])
            continue
        if section.series is None:
            raise ValueError("unbound_series")
        width, length, count = section.series
        steps += 1
        _require(steps < count)
        for offset, (prefix, factor) in enumerate(
            (("1st device", steps), ("2nd device", 1), ("Resulting", steps + 1)), 1
        ):
            suffix = " m = 1" if offset == 3 else " M = 1"
            w, unit = ar._fields(
                prefix + ": W = " + _VALUE + " L = " + _VALUE + suffix, rows[i + offset]
            )
            _require(Fraction(w) == width and Fraction(unit) == factor * length)
    if section.series is not None:
        _require(steps == section.series[2] - 1)
    if parallel:
        ar._parallel_reduction(parallel, area_model=section.model, area_limit=section.areas)
    mos = parallel.count("** Parallel MOS combined:")
    _require(not section.area_only or mos == 0)
    return mos, len(parallel) // 4 - mos


def reviewed_match(
    site: Data,
    revision: int,
    target: str,
    area_limit: int,
    output: list[str],
    summary: list[str],
    detail: list[str],
) -> None:
    """Require every section and the original three complete match projections."""
    sections = _sections(site, revision, target, area_limit)
    phrase = "Schematic and Layout Match"
    _require(detail == [phrase] and len(summary) == len(sections) + 3)
    _require(summary[-1] == phrase)
    _, extract, _, _ = ar._termination(output, lvs=True)
    top = ar._position(output, r"Top cell .+")
    result = ar._position(output, phrase)
    starts = [i for i, row in enumerate(output) if re.match(r"(?i)comparing\b", row)]
    _require(len(starts) == len(sections) - 1)
    starts.append(top)
    _require(extract < starts[0] and starts == sorted(starts) and top < result)
    ar._check_diagnostics(output, ar._position(output, r"(?i)Total errors\b.*"), result)
    mos = areas = 0
    for index, section in enumerate(sections):
        begin = starts[index]
        prefix = "Top cell" if begin == top else "Comparing"
        _require(output[begin] == f"{prefix} {section.source} vs {section.layout}")
        _require(ar._csm_columns(summary[index + 2]) == (section.source, section.layout, "matched"))
        end = starts[index + 1] if begin != top else result
        n, m = _groups(section, output[begin + 1 : end])
        mos += n
        areas += m
    _require(mos <= 8 and areas <= 512)
    if area_limit:
        _require(areas <= area_limit)
    # Validate the ordinary top-level envelope after consuming every group.
    # Retain the entire preamble and trailer, including any orphan diagnostics.
    parent = sections[-1]
    status = ar._comparison_status(
        parent.source,
        parent.layout,
        output[: starts[0]] + [output[top]] + output[result:],
        summary[:2] + summary[-2:],
        detail,
    )
    _require(status == "matched")
