"""Compare a candidate OA netlist with declared named nets and the stock NN experiment."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Literal

from cadence_mcp_bridge._native_rendering import partition_input
from cadence_mcp_bridge.research_bench import _spectre_scalar
from cadence_mcp_bridge.research_circuit import (
    Analysis,
    Child,
    Circuit,
    Instance,
    Mos,
    ResearchCircuit,
    VoltageSource,
    passive_mapping,
)
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


class NetlistComparison(VariableModel):
    raw_sha256: Digest
    semantic_sha256: Digest
    cells: int
    instances: int
    analysis: Literal["dc", "ac", "tran"]


def _value(s: str) -> str:
    if re.fullmatch(r"\([^()]+\)", s):
        s = s[1:-1]
    if s.endswith("k"):
        s = s[:-1] + "K"
    value = format(_spectre_scalar(s), "f")
    return value.rstrip("0").rstrip(".") if "." in value else value


def _normal(s: str) -> str:
    if re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?[afpnumkK]?", s):
        return _value(s)
    return s


def _pairs(options: str) -> dict[str, str]:
    out = {}
    for word in options.split():
        k, sep, val = word.partition("=")
        if not sep or not val or k in out or "=" in val:
            raise ValueError("invalid or duplicate Spectre parameter")
        out[k] = _normal(val)
    return out


def _options(
    observed: Mapping[str, str], required: Mapping[str, str], optional: Mapping[str, str]
) -> None:
    permitted = {**required, **optional}
    if not required.keys() <= observed.keys() or any(
        k not in permitted or v != _normal(permitted[k]) for k, v in observed.items()
    ):
        raise ValueError("simulator options differ from the fixed experiment")


_INFO = {
    "modelParameter": "models",
    "element": "inst",
    "outputParameter": "output",
    "designParamVals": "parameters",
    "primitives": "primitives",
    "subckts": "subckts",
}
_DEFAULTS = {
    "reltol": "1e-3",
    "vabstol": "1e-6",
    "iabstol": "1e-12",
    "scalem": "1",
    "scale": "1",
    "gmin": "1e-12",
    "rforce": "1",
    "maxnotes": "5",
    "maxwarns": "5",
    "digits": "5",
    "cols": "80",
    "pivrel": "1e-3",
    "sensfile": '"../psf/sens.output"',
    "checklimitdest": "psf",
}


def _analysis_opts(a: Analysis, opts: dict[str, str]) -> None:
    defaults = {"annotate": "status"}
    required: dict[str, str] = {}
    if a.kind == "dc":
        defaults.update(write='"spectre.dc"', maxiters="150", maxsteps="10000")
    elif a.kind == "ac":
        required = {
            "start": str(a.start_hz),
            "stop": str(a.stop_hz),
            "dec": str(a.points_per_decade),
        }
    else:
        required = {"stop": str(a.stop_s), "maxstep": str(a.max_step_s)}
        defaults.update(
            errpreset="moderate",
            write='"spectre.ic"',
            writefinal='"spectre.fc"',
            method="gear2only",
            maxiters="5",
        )
    _options(opts, required, defaults)


def _control(name: str, kind: str, opts: dict[str, str], analysis: Analysis) -> None:
    if name == "simulatorOptions" and kind == "options":
        _options(opts, {"temp": analysis.temperature_c}, {**_DEFAULTS, "tnom": "27"})
    elif name == "saveOptions" and kind == "options":
        if opts.get("save") not in {"allpub", "all", "selected"}:
            raise ValueError("missing or unknown save policy")
        _options(opts, {"save": opts["save"]}, {})
    else:
        valid = dict(_INFO)
        if analysis.kind == "dc":
            valid["dcOpInfo"] = "oppoint"
        elif analysis.kind == "tran":
            valid["finalTimeOP"] = "oppoint"
        if kind != "info" or name not in valid:
            raise ValueError("unknown simulator control")
        _options(opts, {"what": valid[name], "where": "rawfile"}, {})


def _source_options(inst: VoltageSource) -> dict[str, str]:
    if inst.dc_variable is not None or inst.dc_v is None:
        raise ValueError("generic sources require fixed DC values")
    expected = {"type": "dc", "dc": _value(inst.dc_v)}
    if inst.pulse is not None:
        p = inst.pulse
        expected.update(
            type="pulse",
            val0=p.low_v,
            val1=p.high_v,
            delay=p.delay_s,
            rise=p.rise_s,
            fall=p.fall_s,
            width=p.width_s,
            period=p.period_s,
        )
    if Decimal(inst.ac_magnitude_v):
        expected["mag"] = inst.ac_magnitude_v
    if Decimal(inst.ac_phase_deg):
        expected["phase"] = inst.ac_phase_deg
    return {k: _normal(v) for k, v in expected.items()}


def _expected(inst: Instance) -> tuple[str, dict[str, str], dict[str, str]]:
    links = inst.connections
    if isinstance(inst, Child):
        return inst.circuit, links, {}
    if isinstance(inst, Mos):
        g, s = inst.geometry, inst.spectre
        obs = g.generation_observation
        if (
            s is None
            or obs is None
            or g.fw.metres() != s.width.metres()
            or g.length.metres() != s.length.metres()
            or s.multiplier != g.multiplier
        ):
            raise ValueError("expected independently bound effective width, length and junctions")
        factor = f"({g.multiplier})*({g.fingers})"
        values = {k: _value(v) for k, v in obs.junctions.model_dump(by_alias=True).items()}
        values.update(
            w=_value(str(s.width.metres())), l=_value(str(s.length.metres())), m=factor, simM=factor
        )
        return s.model, links, values
    if isinstance(inst, VoltageSource):
        return "vsource", links, _source_options(inst)
    _, model, _, key, _, value = passive_mapping(inst)
    expected = {key: _value(value)}
    if model == "isource":
        expected["type"] = "dc"
    return model, links, expected


def _formal_mapping(cell: Circuit, formals: list[str]) -> dict[str, str]:
    """Resolve a unique HNL-generated formal, then check every contact using that map."""
    names = {p.name for p in cell.ports}
    if len(formals) != len(names) or len(set(formals)) != len(names):
        raise ValueError("incomplete or duplicate formal terminals")
    added = set(formals) - names
    missing = names - set(formals)
    result = {n: n for n in formals if n in names}
    if added:
        if len(added) != 1 or len(missing) != 1:
            raise ValueError("ambiguous generated formal terminals")
        generated = next(iter(added))
        if not re.fullmatch(r"_net[0-9]+", generated) or generated in cell.nets:
            raise ValueError("unexpected formal terminal alias")
        result[generated] = next(iter(missing))
    return result


def verify_generic_netlist(
    definition: ResearchCircuit,
    ground_net: str,
    raw: bytes,
    *,
    analysis_kind: str,
    expected_include: str,
    expected_section: str,
) -> NetlistComparison:
    """Validate every top-level and scoped statement and retain byte and semantic identities."""
    parameters, includes, analyses, static = partition_input(raw)  # type: ignore[no-untyped-call]
    cellmap = {c.name: c for c in definition.circuits}
    root = definition.bench
    matches = [a for a in definition.analyses if a.kind == analysis_kind]
    if (
        len(matches) != 1
        or parameters
        or includes != [(expected_include, expected_section)]
        or len(analyses) != 1
        or analyses[0][0] != analysis_kind
    ):
        raise ValueError("unexpected fixed model, corner, parameters or analysis")
    a = matches[0]
    ao = _pairs(analyses[0][1])
    _analysis_opts(a, ao)
    ports: dict[str, list[str]] = {}
    physical_formals: dict[str, dict[str, str]] = {root: {}}
    device_lines: dict[str, list[str]] = {root: []}
    controls: dict[str, object] = {}
    saves: set[str] = set()
    scope = root
    for line in static:
        words = line.split()
        if words[0] == "subckt":
            name = words[1]
            formals = " ".join(words[2:]).strip("()").split()
            if scope != root or name == root or name not in cellmap or name in ports:
                raise ValueError("unexpected subcircuit or formal terminals")
            scope = name
            mapping = _formal_mapping(cellmap[name], formals)
            ports[name] = [mapping[n] for n in formals]
            physical_formals[name] = {logical: native for native, logical in mapping.items()}
            device_lines[name] = []
        elif words[0] == "ends":
            if scope == root or len(words) > 2 or (len(words) == 2 and words[1] != scope):
                raise ValueError("mismatched subcircuit boundary")
            scope = root
        elif len(words) > 1 and words[1].startswith("("):
            device_lines[scope].append(line)
        elif scope != root:
            raise ValueError("unsupported scoped control")
        elif words[0] == "save":
            names = set(words[1:])
            if len(names) != len(words) - 1 or names & saves:
                raise ValueError("duplicate saved signal")
            saves.update(names)
        else:
            if words[0] in controls:
                raise ValueError("duplicate Spectre control")
            if line == "global 0":
                controls["global"] = "0"
                continue
            opts = _pairs(" ".join(words[2:]))
            _control(words[0], words[1], opts, a)
            controls[words[0]] = opts
    if (
        scope != root
        or set(device_lines) != set(cellmap)
        or not {"global", "simulatorOptions"} <= controls.keys()
    ):
        raise ValueError("incomplete hierarchy or experiment controls")
    cells = {
        name: _verify_cell(
            cellmap[name],
            lines,
            ports,
            physical_formals[name],
            ground_net if name == root else None,
        )
        for name, lines in device_lines.items()
    }
    identity = {
        "cells": cells,
        "formals": {k: sorted(v) for k, v in ports.items()},
        "model": includes,
        "analysis": [a.kind, ao],
        "controls": controls,
        "save": sorted(saves),
    }
    data = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("ascii")
    return NetlistComparison(
        raw_sha256=hashlib.sha256(raw).hexdigest(),
        semantic_sha256=hashlib.sha256(data).hexdigest(),
        cells=len(cells),
        instances=sum(map(len, device_lines.values())),
        analysis=a.kind,
    )


def _verify_cell(
    cell: Circuit,
    lines: list[str],
    ports: dict[str, list[str]],
    physical_formals: dict[str, str],
    ground: str | None,
) -> dict[str, object]:
    instances = {i.name: i for i in cell.instances}
    aliases = {p.net: p.name for p in cell.ports}
    if len(aliases) != len(cell.ports):
        raise ValueError("shorted formal ports cannot be resolved unambiguously")
    if ground is not None:
        aliases[ground] = "0"
    results: dict[str, object] = {}
    for line in lines:
        match = re.fullmatch(r"([^ ]+) \(([^()]+)\) ([^ ]+)(?: (.*))?", line)
        if match is None:
            raise ValueError("malformed Spectre instance")
        name, nodes, model, opts = match.groups()
        if name not in instances or name in results:
            raise ValueError("missing or duplicate named instance")
        inst = instances[name]
        expected_model, links, wanted = _expected(inst)
        if model != expected_model:
            raise ValueError("device or child master changed")
        if isinstance(inst, Child):
            order = ports[model]
        elif isinstance(inst, Mos):
            order = ["D", "G", "S", "B"]
        else:
            order = ["PLUS", "MINUS"]
        params = _pairs(opts or "")
        if isinstance(inst, Mos):
            for dim in ("w", "l"):
                if dim in params:
                    params[dim] = _value(params[dim])
            for key in ("m", "simM"):
                factors = re.fullmatch(r"\(([^()]+)\)\*\(([^()]+)\)", params.get(key, ""))
                if factors is not None:
                    params[key] = f"({_value(factors[1])})*({_value(factors[2])})"
        elif isinstance(inst, VoltageSource):
            # Explicit zero AC magnitude/phase and omitted zero fields are equivalent.
            for key in ("mag", "phase"):
                if key not in wanted and params.get(key) == "0":
                    params.pop(key)
        elif model == "isource":
            params.setdefault("type", "dc")
        logical_nodes = [aliases.get(links[k], links[k]) for k in order]
        if nodes.split() != [physical_formals.get(n, n) for n in logical_nodes] or params != wanted:
            raise ValueError(
                f"named terminals or effective parameters differ for {cell.name}/{name}"
            )
        results[name] = (model, dict(zip(order, logical_nodes, strict=True)), params)
    if results.keys() != instances.keys():
        raise ValueError("incomplete instance set")
    return results
