"""Exchange bounded requests with the fixed schematic receiver selected by a site operator."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid5

from pydantic import Field

from cadence_mcp_bridge.operator_locations import DesignLibrary
from cadence_mcp_bridge.operator_transport import run_fixed
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


class SchematicSiteConfig(VariableModel):
    schema_version: Literal[1]
    evidence_root: Path
    receiver: ReportLeaf
    bindings: tuple[ReportLeaf, ...] = Field(min_length=1, max_length=32)
    model_include: str = Field(min_length=1, max_length=512)
    runtime_sha256: Digest
    design_library: DesignLibrary | None = None


class SchematicSite:
    def __init__(self, configuration: Path):
        data = configuration.read_bytes()
        if len(data) > 65536:
            raise ValueError("schematic site configuration is too large")
        self.config = SchematicSiteConfig.model_validate_json(data)
        self.identity_sha256 = hashlib.sha256(data).hexdigest()
        self.evidence_root = self.config.evidence_root.resolve(strict=True)
        self.model_include = self.config.model_include
        if not self.config.evidence_root.is_absolute() or not self.evidence_root.is_dir():
            raise ValueError("schematic site evidence directory is unavailable")
        # Completed stages verify the original evidence from the journal. Historical
        # receiver bytes are needed only when exchange actually invokes that receiver.

    @property
    def design_library(self) -> str:
        # A custom, pinned site can declare its own readback identity. The stock
        # receiver independently checks the library against its resolved context.
        if self.config.design_library is not None:
            return self.config.design_library
        from cadence_mcp_bridge.generic_schematic_operator import OperatorRelease

        leaf = self.config.bindings[0]
        if not leaf.path.is_absolute():
            raise ValueError("schematic site assets require absolute paths")
        try:
            release = OperatorRelease.model_validate_json(leaf_bytes(leaf))
        except ValueError as exc:
            raise ValueError("design_library or pinned operator release required") from exc
        if release.runtime_sha256 != self.config.runtime_sha256:
            raise ValueError("schematic site and operator runtime disagree")
        return release.location().design_library

    def _program(self) -> bytes:
        for leaf in (self.config.receiver, *self.config.bindings):
            if not leaf.path.is_absolute():
                raise ValueError("schematic site assets require absolute paths")
        for leaf in self.config.bindings:
            leaf_bytes(leaf)
        return leaf_bytes(self.config.receiver)

    def exchange(self, action: str, request: dict[str, Any]) -> dict[str, Any]:
        if action not in {"status", "run"} or request.get("site_sha256") != self.identity_sha256:
            raise ValueError("schematic site or action mismatch")
        stage = request["stage"]
        if stage not in {"save", "reopen", "netlist", "solve_dc", "solve_ac", "solve_tran"}:
            raise ValueError("unsupported schematic site stage")
        if str(uuid5(UUID(request["case"]["operation_id"]), stage)) != request["operation_id"]:
            raise ValueError("schematic stage operation does not match its case")
        # Send verified receiver bytes directly. The case supplies neither a Python file
        # nor a command. Only the bounded request below crosses into the receiver.
        envelope = {
            "action": action,
            "request": request,
            "evidence_root": str(self.evidence_root),
            "model_include": self.model_include,
            "runtime_sha256": self.config.runtime_sha256,
            "design_library": self.design_library,
            "bindings": [leaf.model_dump(mode="json") for leaf in self.config.bindings],
        }
        payload = json.dumps(
            {"program": base64.b64encode(self._program()).decode("ascii"), "envelope": envelope},
            separators=(",", ":"),
        ).encode()
        if len(payload) > 1024 * 1024:
            raise ValueError("schematic request exceeds transport bounds")
        launch = (
            "import base64,json,sys; packet=json.load(sys.stdin.buffer); "
            "fn=sys.argv[1]; ns={'__name__':'__main__','__file__':fn,"
            "'__package__':None,'envelope':packet['envelope']}; "
            "exec(compile(base64.b64decode(packet['program'],validate=True),fn,'exec'),ns)"
        )
        code, raw, err = run_fixed(
            [sys.executable, "-I", "-B", "-c", launch, str(self.config.receiver.path)],
            payload,
            dict(os.environ),
            timeout=60,
            limit=1048576,
        )
        if code or err:
            raise ValueError("schematic receiver stopped; reconcile the original operation")
        reply = json.loads(raw)
        if not isinstance(reply, dict) or reply.get("status") not in {
            "absent",
            "running",
            "failed",
            "unknown",
            "blocked",
            "succeeded",
        }:
            raise ValueError("invalid schematic site response")
        for key in ("case_sha256", "site_sha256", "stage", "operation_id", "predecessor_sha256"):
            if key not in reply or reply[key] != request[key]:
                raise ValueError(f"schematic receiver returned another {key}")
        return reply


def load_site(config_path: Path) -> SchematicSite:
    """Load the operator-provided site configuration and verify its installed assets."""
    return SchematicSite(config_path)
