"""Bind archived phase parents to reviewed public bytes in synthetic tests only."""

from __future__ import annotations

import hashlib
import json
import runpy
from pathlib import Path

from reference_fixture import ROOT

# Canonical identities retained by the descendant policies and operator checks.
# These are not the file digests in the archive manifest or current authority.
_HISTORICAL = {
    "PHASE_B_OA_FACTS_V7.json": (
        "0b2f34a85f614bcb847d980fb90257bc1cf4643ee7479eecb2228083c3cb7d74"
    ),
    "PHASE_B_ROLE_V1.json": ("1af76b66d64427e24206174f0335a2e5ea978406e49a7b8ab057b5f1ce05a771"),
    "PHASE_B_ROLE_V2.json": ("076994d3ffdc2c02c00bb243fdf32f8c5c2e24d1b7c55102b7f0317f70e7a6ad"),
    "PHASE_B_ROLE_V3.json": ("dbc4ec32784966aef3e62a8698c5ebd73ace27556f12973a89015d28e214709d"),
    "PHASE_B_ROLE_V4.json": ("88226087cc47b176fe47b31dc1f8435ea0e7ebeb05cbc1d2dc095be15664e9e4"),
    "PHASE_B_ROLE_V5.json": ("97e0d6ea2a6e19a6cb6905668cf0b5a1eccffaebfbab6ccd9476e3276f8b6f8b"),
    "PHASE_B_ROLE_V6.json": ("8ce8005a53fb4a25f294671e3c3aa7f0e0dafe7ddb952a95a73c1a1f06e427c6"),
    "PHASE_CAMPAIGN_V1.json": ("1f363673a2e9d7dcc1b0630e7478c46e0cd43e107f8c54b18932c3a7b8d8f7a8"),
    "PHASE_C_COPY_V1.json": ("cd6ce5e553fe2c30ff6cfa9e2f32c781d873139b991a45ede2882175528fdfe1"),
    "PHASE_D_NETLIST_V1.json": ("2a30bda217d363a27b49b7a799b3df1fba371d80757ba333e2f57bba5d334c41"),
    "PHASE_E_COPIED_DC_V1.json": (
        "b337ab3d91b9f90c45f09989deef902e9681b88cea42b3904529bb093a28c953"
    ),
    "PHASE_E_COPIED_DC_V2.json": (
        "010a5b8439fd75fc779b49d12b4c87a4db96e68db09a72133f922602e4a09abe"
    ),
    "PHASE_G_CANDIDATE_AC_V1.json": (
        "c096f9fe6392886f114480c1da11e06a21d21ef3521c52388075b331fa782779"
    ),
    "PHASE_H_AC_SCALARS_V1.json": (
        "e521105da86124be05e26ffdb7372e6cf3ada9e2b18065b9b03edfca96d4c5ff"
    ),
    "PHASE_I_AC_SCALARS_V2.json": (
        "b9e48b62cda8d0b354a97d86c8dbe7f2cdeb4c7cfe02edc890666d4fa019922e"
    ),
    "PHASE_L_DC_MIDPOINT_SCALAR_V1.json": (
        "3611730a8e20ea679f9ddcf3e5c3a814245b37e5beac8160146ad5a697abc15e"
    ),
    "PHASE_M_AC_TWO_POINT_V1.json": (
        "1b5ba47186f11f42d42217de0a69ba201e62b883d303588bbca989ec9f99e375"
    ),
    "PHASE_N_AC_TWO_POINT_SCALARS_V1.json": (
        "95881250a68414cfeef9f27cd00df874f2fe9d765456c9b8b027dc520a42319d"
    ),
    "PHASE_O_CANDIDATE_WIDEBAND_AC_V1.json": (
        "1c49ae5721fab85933151e161d6e8bd18f3f6a5c917359363faba7c88e9eb63a"
    ),
    "PHASE_P_CANDIDATE_WIDEBAND_SCALARS_V1.json": (
        "33fe4ca5e3127ce59b4ebdcabea6a6023d984a4c36b9217ff41681a2d0a20009"
    ),
    "PHASE_Q_DIFFERENTIAL_DC_V1.json": (
        "1773043f2351e78872fbc4f903a966084395ee48267fcad3127c63554dde16c3"
    ),
    "PHASE_R_DIFFERENTIAL_DC_SCALARS_V1.json": (
        "3b6dfa5fad1a8ce2aa76ddd2acfda0e2868373760fd3cb80e65d61377fb399fc"
    ),
}


def phase_parent(path: Path, public_digest: str) -> str:
    """Check both the archived file mapping and the public canonicalization."""
    assert path.parent == ROOT / "docs/policy" and not path.is_symlink()
    checks = runpy.run_path(str(ROOT / "scripts/check-operator-locations.py"))
    records, _ = checks["public_policy"](
        checks["POLICY"].read_bytes(), checks["REDACTIONS"].read_bytes()
    )
    data = path.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(data).hexdigest() == records[path.relative_to(ROOT).as_posix()]
    canonical = json.dumps(
        json.loads(data), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    assert public_digest == hashlib.sha256(canonical.encode()).hexdigest()
    return _HISTORICAL[path.name]
