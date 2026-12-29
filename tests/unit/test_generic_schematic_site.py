import hashlib
import json
from uuid import UUID, uuid5

import pytest

from cadence_mcp_bridge.generic_schematic_site import load_site
from cadence_mcp_bridge.operator_operations import OperationRejected


def test_receiver_is_pinned_and_cannot_substitute_a_case_or_predecessor(tmp_path):
    def leaf(p):
        return {"path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}

    receiver = tmp_path / "receiver.py"
    dependency = tmp_path / "profile.json"
    dep = b'{"site":"test"}'
    dependency.write_bytes(dep)
    receiver.write_bytes(
        b'import json\nr=envelope["request"]\n'
        b'x={k:r[k] for k in ("stage","operation_id","site_sha256",'
        b'"case_sha256","predecessor_sha256")}\n'
        b'x.update(status="blocked",detail="no enrollments",artifacts={})\nprint(json.dumps(x))\n'
    )
    config = tmp_path / "site.json"
    config.write_text(
        json.dumps(
            dict(
                schema_version=1,
                receiver=leaf(receiver),
                bindings=[leaf(dependency)],
                design_library="LIB",
                evidence_root=str(tmp_path),
                runtime_sha256="a" * 64,
                model_include="/site/model.scs",
            )
        )
    )
    site = load_site(config)
    case = "9b034130-3ee4-4580-9808-5290aaef8b7f"
    q = dict(
        case={"operation_id": case},
        stage="solve_dc",
        operation_id=str(uuid5(UUID(case), "solve_dc")),
        site_sha256=site.identity_sha256,
        case_sha256="a" * 64,
        predecessor_sha256="c" * 64,
    )
    result = site.exchange("status", q)
    assert result["status"] == "blocked" and result["predecessor_sha256"] == q["predecessor_sha256"]
    with pytest.raises(ValueError, match="stage operation"):
        site.exchange("run", q | {"operation_id": case})
    dependency.write_bytes(b"changed")
    with pytest.raises(OperationRejected):
        site.exchange("run", q)
