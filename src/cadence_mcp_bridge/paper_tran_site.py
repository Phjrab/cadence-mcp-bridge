"""Use only transient capsule adapters enrolled in an administrator-installed data wheel."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import sysconfig
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.operator_transport import run_fixed
from cadence_mcp_bridge.paper_tran_trace import span
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel

if TYPE_CHECKING:
    from cadence_mcp_bridge.paper_tran_workflow import Acquisition

CATALOG = "cadence_paper_tran_site/profiles.json"


class CapsuleProfile(VariableModel):
    operation_id: OperationId
    plan_sha256: Digest
    execution_input_sha256: Digest
    grant_sha256: Digest
    artifacts_directory: Path
    control: ReportLeaf
    transfer: ReportLeaf
    prerequisites: tuple[ReportLeaf, ...] = Field(min_length=1, max_length=24)


class SiteCatalog(VariableModel):
    schema_version: Literal[1]
    profiles: tuple[CapsuleProfile, ...] = Field(min_length=1, max_length=48)


class Capsule:
    def __init__(self, profile: CapsuleProfile):
        self.profile = profile
        for leaf in (profile.control, profile.transfer, *profile.prerequisites):
            leaf_bytes(leaf)

    def _invoke(self, program: ReportLeaf, args: list[str]) -> bytes:
        # Only the isolated interpreter and reviewed, installed operator profile select
        # executables. Case documents supply neither commands nor script locations.
        payload = leaf_bytes(program)
        for leaf in self.profile.prerequisites:
            leaf_bytes(leaf)
        # Execute the exact bytes we just verified. Reopening the script by filename
        # would leave a replacement window between the digest check and execution.
        launch = (
            "import sys; sys.argv=sys.argv[1:]; fn=sys.argv[0]; "
            "exec(compile(sys.stdin.buffer.read(),fn,'exec'),"
            "{'__name__':'__main__','__file__':fn,'__package__':None})"
        )
        with span("capsule_" + args[0], self.profile.operation_id) as timing:
            rc, raw, error = run_fixed(
                [sys.executable, "-I", "-B", "-c", launch, str(program.path), *args],
                payload,
                dict(os.environ),
                timeout=60,
                limit=65536,
            )
            if rc or error:
                raise ValueError("enrolled transient transport stopped; reconcile its existing job")
            timing.update(script_bytes=len(payload), response_bytes=len(raw))
            if args[0] == "status":
                timing["phase"] = json.loads(raw).get("phase")
        return raw

    def status(self) -> str:
        progress = json.loads(self._invoke(self.profile.transfer, ["status"]))
        phase = progress.get("phase")
        if not isinstance(phase, str) or not phase or len(phase) > 40:
            raise ValueError("invalid capsule progress")
        return phase

    def previously_attempted(self) -> bool:
        return (self.profile.control.path.parent / "submit-intent.json").exists()

    def confirmed(self) -> None:
        root = self.profile.control.path.parent
        grant = ReportLeaf(path=root / "grant.private.json", sha256=self.profile.grant_sha256)
        leaf_bytes(grant)
        with (root / "grant-confirmed.private.json").open("rb") as stream:
            receipt = stream.read(8193)
        if len(receipt) > 8192:
            raise ValueError("oversize operator confirmation")
        evidence = json.loads(receipt)
        if (
            evidence.get("grant_sha256") != grant.sha256
            or evidence.get("operator_confirmed") is not True
        ):
            raise ValueError("capsule requires prior operator confirmation")

    def submit_once(self) -> str:
        raw = self._invoke(
            self.profile.control,
            ["submit", "--authority", "confirmed:" + self.profile.grant_sha256],
        )
        state = json.loads(raw)
        item: dict[str, Any] = state["result"]
        if (state["action"], item["operation_id"], item["plan_sha256"]) != (
            "submit",
            self.profile.operation_id,
            self.profile.plan_sha256,
        ):
            raise ValueError("capsule returned a different submission")
        phase = item["progress"]["phase"]
        if not isinstance(phase, str):
            raise ValueError("invalid submission progress")
        return phase

    def fetch(self) -> None:
        self._invoke(self.profile.transfer, ["fetch"])


def enrolled_site(case: Acquisition) -> Capsule:
    if not case.site_catalog_sha256:
        raise ValueError("case has no enrolled site capsule")
    try:
        dist = metadata.distribution("cadence-paper-tran-site")
    except metadata.PackageNotFoundError:
        raise ValueError(
            "the reviewed cadence-paper-tran-site data wheel is not installed"
        ) from None
    leaves = [f for f in (dist.files or ()) if str(f).replace("\\", "/") == CATALOG]
    if len(leaves) != 1:
        raise ValueError("missing installed transient site catalog")
    catalog_path = Path(str(dist.locate_file(leaves[0]))).absolute()
    if catalog_path != Path(sysconfig.get_path("purelib")) / CATALOG:
        raise ValueError("site enrollment must belong to the operator interpreter installation")
    if any(p.is_symlink() or p.is_junction() for p in (catalog_path, *catalog_path.parents)):
        raise ValueError("linked installation directory for site catalog")
    # uv may hard-link legitimate installed wheel data to its content-addressed
    # cache. Both the caller's enrolled SHA and wheel RECORD authenticate these bytes.
    with catalog_path.open("rb") as stream:
        raw = stream.read((1 << 20) + 1)
    if len(raw) > 1 << 20 or hashlib.sha256(raw).hexdigest() != case.site_catalog_sha256:
        raise ValueError("installed transient site catalog differs from enrollment")
    # Installation metadata and the request pin independently identify the reviewed data.
    import base64

    expected = leaves[0].hash
    wire_hash = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
    if not expected or expected.mode != "sha256" or expected.value != wire_hash:
        raise ValueError("installed site catalog differs from its wheel")
    catalog = SiteCatalog.model_validate_json(raw)
    matches = [p for p in catalog.profiles if p.operation_id == case.operation_id]
    if len(matches) != 1:
        raise ValueError("single enrolled capsule required")
    profile = matches[0]
    if (profile.plan_sha256, profile.execution_input_sha256, profile.artifacts_directory) != (
        case.plan_sha256,
        case.execution_input_sha256,
        case.artifacts_directory,
    ):
        raise ValueError("case differs from its installed operator enrollment")
    return Capsule(profile)
