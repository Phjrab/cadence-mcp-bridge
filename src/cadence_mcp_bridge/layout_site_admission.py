"""Operator packaging for the opt-in layout site gate. No activation or deployment."""

from importlib.resources import files


def guest_asset() -> bytes:
    """Build one pin for the exact scanner and gate. No observer injection at runtime."""
    package = files("cadence_mcp_bridge")
    return b"\n".join(
        package.joinpath(name).read_bytes().replace(b"\r\n", b"\n")
        for name in ("_layout_occupancy.py", "_layout_site_admission.py")
    )
