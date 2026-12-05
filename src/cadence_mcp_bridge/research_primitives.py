"""Pinned analogLib master contracts for DUT passives and independent DC current."""

from __future__ import annotations

from hashlib import sha256
from typing import TYPE_CHECKING

from cadence_mcp_bridge.m2_cdf import parse_frame

if TYPE_CHECKING:
    from cadence_mcp_bridge.research_circuit import NetlistedPrimitive


def check_cdf(raw: bytes | None, pin: str, master: str, model: str, units: dict[str, str]) -> None:
    if (
        raw is None
        or len(raw) > 1_048_576
        or not raw.startswith(b"M2_CDF_V2\n")
        or sha256(raw).hexdigest() != pin
    ):
        raise ValueError("missing or stale DUT primitive CDF frame")
    matches = [d for d in parse_frame(raw) if (d["library"], d["cell"]) == ("analogLib", master)]
    if len(matches) != 1:
        raise ValueError("missing or ambiguous DUT primitive CDF master")
    device = matches[0]
    expected_order = ("PLUS", "MINUS")
    terminals, parameters = device["terminals"], device["parameters"]
    if (
        not isinstance(terminals, tuple)
        or len(terminals) != 2
        or set(terminals) != set(expected_order)
        or device["spectre"]
        != (("base", model, expected_order), ("effective", model, expected_order))
        or not isinstance(parameters, tuple)
        or not all(
            (
                scope,
                key,
                "instData"
                if scope == "effective" and device["instance"] is not None
                else "baseCellData",
                unit,
            )
            in {row[:4] for row in parameters}
            for key, unit in units.items()
            for scope in ("base", "effective")
        )
    ):
        raise ValueError("DUT primitive CDF terminal, model, parameter or units mismatch")


def project_primitive(
    name: str, model: str, terminals: list[str], options: str | None
) -> NetlistedPrimitive:
    from cadence_mcp_bridge.research_bench import _spectre_scalar
    from cadence_mcp_bridge.research_circuit import NetlistedPrimitive

    keys = {"capacitor": "c", "resistor": "r", "isource": "dc"}
    if model not in keys or len(terminals) != 2 or not options:
        raise ValueError("unsupported DUT primitive instance")
    words = options.split()
    pairs = [word.partition("=") for word in words]
    args = {key: value for key, _, value in pairs}
    if len(args) != len(words) or not all(sep for _, sep, _ in pairs):
        raise ValueError("invalid DUT primitive options")
    if model == "isource" and args.pop("type", "dc") != "dc":
        raise ValueError("DUT current source must be DC")
    if set(args) != {keys[model]}:
        raise ValueError("unexpected DUT primitive parameter or multiplicity")
    value = _spectre_scalar(args[keys[model]])
    return NetlistedPrimitive.model_validate(
        {"name": name, "model": model, "terminals": tuple(terminals), "effective_value": str(value)}
    )
