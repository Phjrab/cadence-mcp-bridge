"""Compose the opt-in provider asset without altering the legacy provider bytes."""

from __future__ import annotations

from importlib.resources import files

_ENDPOINT_LINE = b'        "storage_cleanup",\n'
_DISPATCH = b'    request = closed(sys.stdin.read(LIMIT + 1).encode("ascii"))\n'
_ENTRYPOINT = b'if __name__ == "__main__":\n    try:\n        main()\n'


def geometry_provider_source(stock: bytes) -> bytes:
    """Return a new provider artifact for normal stock stage/CAS and operator review."""
    if any(stock.count(anchor) != 1 for anchor in (_ENDPOINT_LINE, _DISPATCH, _ENTRYPOINT)):
        raise ValueError("unexpected stock native dispatcher source")
    fragment = (
        files("cadence_mcp_bridge")
        .joinpath("prelayout_geometry_guest.py")
        .read_bytes()
        .replace(b"\r\n", b"\n")
    )
    dispatch = (
        b'    if action == "prelayout_geometry_v1":\n'
        b"        geometry_dispatch(here, expected, manifest, assets, profile)\n"
        b"        return\n"
    )
    augmented = stock.replace(
        _ENDPOINT_LINE, _ENDPOINT_LINE + b'        "prelayout_geometry_v1",\n', 1
    ).replace(_DISPATCH, dispatch + _DISPATCH, 1)
    result = augmented.replace(_ENTRYPOINT, b"\n" + fragment + b"\n\n" + _ENTRYPOINT, 1)
    if len(result) > 262144:
        raise ValueError("opt-in provider exceeds the native installer asset limit")
    compile(result, "<fixed prelayout geometry native asset>", "exec")
    return result
