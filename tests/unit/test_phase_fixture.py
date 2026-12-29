"""A public example must never stand in for a different campaign record."""

import hashlib
import json
from pathlib import Path

import pytest
from phase_fixture import phase_parent
from reference_fixture import ROOT


def test_archived_parent_binds_reviewed_file_and_canonical_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = ROOT / "docs/policy/PHASE_CAMPAIGN_V1.json"
    raw = path.read_bytes()
    canonical = json.dumps(json.loads(raw), sort_keys=True, separators=(",", ":")).encode()
    public = hashlib.sha256(canonical).hexdigest()
    archived = phase_parent(path, public)
    assert archived != public
    with pytest.raises(AssertionError):
        phase_parent(path, archived)
    other = tmp_path / path.name
    other.write_bytes(raw)
    with pytest.raises(AssertionError):
        phase_parent(other, public)

    # Equivalent JSON with different reviewed bytes must still fail.
    read = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda p: raw + b" " if p == path else read(p))
    with pytest.raises(AssertionError):
        phase_parent(path, public)
