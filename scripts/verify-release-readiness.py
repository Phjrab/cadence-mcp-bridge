"""Local contract audit. Passing never authorizes publication or qualifies a Desktop app."""

from __future__ import annotations

import argparse
import ast
import asyncio
import copy
import hashlib
import json
import tomllib
from pathlib import Path
from typing import Any, cast

from cadence_mcp_bridge import __version__
from cadence_mcp_bridge.analog_registry import DesignAnalogRegistry
from cadence_mcp_bridge.designs import (
    DesignAnalysisRegistry,
    DesignContractRegistry,
    DesignMeasurementRegistry,
    DesignRegistry,
)
from cadence_mcp_bridge.measurement_bindings import DesignPowerSpecificationRegistry
from cadence_mcp_bridge.paper_tran_workflow import PaperWorkflow
from cadence_mcp_bridge.server import create_server
from cadence_mcp_bridge.service import CadenceService
from cadence_mcp_bridge.specification_registry import DesignSpecificationRegistry
from cadence_mcp_bridge.sweep_registry import DesignSweepRegistry

ROOT = Path(__file__).resolve().parents[1]
TAG_COMMIT = "8a0d44fab90e2095cc39322baef60fc09d741cd6"
SNAPSHOT_COMMIT = "4ea17e2641f316ec0899c9c91f8bea97c6b4086f"
RUNTIME_CONFIG_COMMIT = "b015b7151239e5613f8960fa896b8422b0b680aa"
FRESH_CONSUMER_SNAPSHOT_SHA256 = "2c4beca566fc4d12ff155a0a73ddc69cdbde2d972da36817480cae1db821d728"
STANDARD_VM_CONSUMER_SNAPSHOT_SHA256 = (
    "6e25c9863bc2787748c8d1aaf79396291474555b57f16ee41d2113f9e288a154"
)
RETAINED_V7_STORAGE_SUMMARY_SHA256 = (
    "72145497117bd1f3ca17ae4c00d3a17d22736d07856ef9cbd29ad0e09030f7fb"
)
RETAINED_V8_STORAGE_SUMMARY_SHA256 = (
    "c4afb9d9e67399c888d10af855ad96e4b22051de7330884a3e932bbfef092519"
)
RETAINED_V9_STORAGE_SUMMARY_SHA256 = (
    "b501c3a4ef76272bb91b9d79f5f70774dd84f71f2e5ade79c0e4907f7468d5ac"
)
RETAINED_V10_STORAGE_SUMMARY_SHA256 = (
    "647a55be8534fb191986c887e2d66fc008067bc9f74b40d010c91f55a13e81c0"
)
RETAINED_V11_STORAGE_SUMMARY_SHA256 = (
    "d2a0490a5af1cb6960b541abd41b7a5f9b4a11496ba9a918225c070a914f61b7"
)
RETAINED_V12_STORAGE_SUMMARY_SHA256 = (
    "996aab52c1144e361d20fc468b469fa2e3b569ab8b5112dfe2845dc4c7af3537"
)
RETAINED_V13_STORAGE_SUMMARY_SHA256 = (
    "978960623f58a3e3393fd0bd58afc62f0aafe5e1216445a6ab6367538f3ac2e8"
)
RETAINED_V14_STORAGE_SUMMARY_SHA256 = (
    "22407cfa3cadc7a2029ec5d67a6d0b2d7a277a70150141306c4698ecc4198955"
)
RETAINED_V15_STORAGE_SUMMARY_SHA256 = (
    "2c5e83b7b0df6fb8da9fab82c2982fdc85f966bf2894aea77070ce08c795ac8b"
)
RETAINED_V16_STORAGE_SUMMARY_SHA256 = (
    "5beda97134f8663635db89de489450d962ee11d9d3335fcb8b1db1287d8914a0"
)
RETAINED_V17_STORAGE_SUMMARY_SHA256 = (
    "6a9c415d41647f444f836347c58d7d391db95d0e52a33daa43968888355c8a3f"
)
RETAINED_V18_STORAGE_SUMMARY_SHA256 = (
    "92f5adc0566d5088f59f75646603adc9bbbc6633a34fbf117e5b6cfa5efc1cb5"
)
RETAINED_V19_STORAGE_SUMMARY_SHA256 = (
    "a3d741b782d19077922095169f253df75e27ac5c14f13aceb3ddf42a12c2d7d8"
)
RETAINED_V20_STORAGE_SUMMARY_SHA256 = (
    "1ba8c494058243fcbfed8b6b5d121811e29b68455dbfed38a63f548ddce71559"
)
STORAGE_SUMMARY_V2_SHA256 = "dd6cb883d283b1d7d89c9c1e0c2d8171141e4171a34b60b165ea0269c02fa456"
FRESH_CONSUMER_TOOLS = {
    "cadence_amplifier_sweep_result",
    "cadence_bandwidth_study_result",
    "cadence_evaluate_amplifier_specifications",
    "cadence_offset_study_result",
    "cadence_slew_study_result",
    "cadence_storage_summary",
}
APACHE_SHA256 = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"


def read_json(path: Path) -> dict[str, Any]:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate audit field")
            result[key] = value
        return result

    def constant(_: str) -> None:
        raise ValueError("nonfinite audit data")

    if path.is_symlink() or not path.is_file():
        raise ValueError("regular audit file required")
    with path.open("rb") as stream:
        data = stream.read(2 * 1024**2 + 1)
    if len(data) > 2 * 1024**2:
        raise ValueError("audit file exceeds bound")
    value = json.loads(data, object_pairs_hook=pairs, parse_constant=constant)
    if not isinstance(value, dict):
        raise ValueError("audit object required")
    return value


def schema_digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    ).hexdigest()


def declarations(source: str) -> dict[str, dict[str, str]]:
    """Parse declarations without evaluating project source or expressions."""
    result = {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if (
                not isinstance(decorator, ast.Call)
                or not isinstance(decorator.func, ast.Attribute)
                or not isinstance(decorator.func.value, ast.Name)
                or decorator.func.value.id != "server"
                or decorator.func.attr != "tool"
            ):
                continue
            name = next((k.value for k in decorator.keywords if k.arg == "name"), None)
            if not isinstance(name, ast.Constant) or not isinstance(name.value, str):
                raise ValueError("literal tool identity required")
            if name.value in result or node.returns is None:
                raise ValueError("duplicate or untyped tool declaration")
            result[name.value] = {
                "parameters": ast.unparse(node.args),
                "returns": ast.unparse(node.returns),
            }
    return result


class _NoServiceCalls:
    def __getattr__(self, _: str) -> Any:
        raise AssertionError("Contract audit must not call service or transport")


async def inventory() -> dict[str, dict[str, Any]]:
    # Register typed closures only. No service constructor, SweepStore, backend,
    # tool call or Cadence transport is needed to reflect SDK schemas.
    server = create_server(cast(CadenceService, _NoServiceCalls()))
    tools = await server.list_tools()
    result = {t.name: t.model_dump(mode="json", by_alias=True) for t in tools}
    if len(result) != len(tools):
        raise ValueError("duplicate MCP tool identity")
    return result


def inspect(project: Path, schemas: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Check current contracts, not live app/remote/legal or publication authority."""
    fresh = read_json(project / "docs/contracts/MCP_FRESH_POLICY_CONSUMER_V1_SNAPSHOT.json")
    if (
        schema_digest(fresh) != FRESH_CONSUMER_SNAPSHOT_SHA256
        or type(fresh.get("schema_version")) is not int
        or fresh.get("schema_version") != 1
        or fresh.get("source_before") != "96370fdd778cb9c39e5df560a4c1d873f4a50ad1"
        or fresh.get("scope") != "registered_fresh_policy_output_consumers_only"
        or set(fresh.get("tools", {})) != FRESH_CONSUMER_TOOLS
        or set(fresh.get("historical_tool_sha256", {})) != FRESH_CONSUMER_TOOLS
    ):
        raise ValueError("unreviewed fresh policy consumer schema drift")

    standard = read_json(
        project / "docs/contracts/MCP_STANDARD_VM_RESOURCE_CONSUMER_V2_SNAPSHOT.json"
    )
    if (
        schema_digest(standard) != STANDARD_VM_CONSUMER_SNAPSHOT_SHA256
        or type(standard.get("schema_version")) is not int
        or standard.get("schema_version") != 2
        or standard.get("source_before") != "7808aa8041a9ceeba872ff94a199f63b5cbfbf0a"
        or standard.get("prior_snapshot_sha256") != FRESH_CONSUMER_SNAPSHOT_SHA256
        or standard.get("scope")
        != "registered_fresh_and_retained_v6_policy_output_consumers_only"
        or set(standard.get("tools", {})) != FRESH_CONSUMER_TOOLS
        or set(standard.get("previous_tool_sha256", {})) != FRESH_CONSUMER_TOOLS
        or any(
            standard["previous_tool_sha256"][name] != schema_digest(fresh["tools"][name])
            or {key: value for key, value in fresh["tools"][name].items() if key != "outputSchema"}
            != {
                key: value for key, value in standard["tools"][name].items()
                if key != "outputSchema"
            }
            for name in FRESH_CONSUMER_TOOLS
        )
    ):
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")

    # Each retained ceiling transition changes only this output bound. Keep
    # the v7 evidence pin and review v8 from the exact schema in 18f12768d70c.
    current_tools = standard["tools"].copy()
    storage_summary = copy.deepcopy(current_tools["cadence_storage_summary"])
    ceiling = storage_summary["outputSchema"]["properties"]["result_ceiling_bytes"]
    ceiling["maximum"] = 17381195776
    if schema_digest(storage_summary) != RETAINED_V7_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    ceiling["maximum"] = 17632854016
    if schema_digest(storage_summary) != RETAINED_V8_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    # The reviewed v9 source (02ea8b8969c4) changes the same bound.
    ceiling["maximum"] = 17767071744
    if schema_digest(storage_summary) != RETAINED_V9_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    # v10 extends the accepted output range. The active VM policy is set separately.
    ceiling["maximum"] = 18169724928
    if schema_digest(storage_summary) != RETAINED_V10_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    # v11 (c9768facc81f) changes only this field's maximum.
    ceiling["maximum"] = 18183356416
    if schema_digest(storage_summary) != RETAINED_V11_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    # v12 adds a retained successor. This schema bound does not activate it.
    ceiling["maximum"] = 18200133632
    if schema_digest(storage_summary) != RETAINED_V12_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    ceiling["maximum"] = 18222153728
    if schema_digest(storage_summary) != RETAINED_V13_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    ceiling["maximum"] = 18289262592
    if schema_digest(storage_summary) != RETAINED_V14_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    ceiling["maximum"] = 18293456896
    if schema_digest(storage_summary) != RETAINED_V15_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    ceiling["maximum"] = 18302894080
    if schema_digest(storage_summary) != RETAINED_V16_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    ceiling["maximum"] = 18312331264
    if schema_digest(storage_summary) != RETAINED_V17_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    ceiling["maximum"] = 18316525568
    if schema_digest(storage_summary) != RETAINED_V18_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    ceiling["maximum"] = 18337497088
    if schema_digest(storage_summary) != RETAINED_V19_STORAGE_SUMMARY_SHA256:
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")
    ceiling["maximum"] = 18341691392
    if (
        schema_digest(storage_summary) != RETAINED_V20_STORAGE_SUMMARY_SHA256
        or any(schemas.get(name) != current_tools[name] for name in FRESH_CONSUMER_TOOLS)
    ):
        raise ValueError("unreviewed standard-VM fresh policy consumer schema drift")

    # Retain the exact published output on the original tool. Only the explicitly
    # versioned tool exposes the wider reviewed range. Pin the complete declaration
    # independently of the range so neither signature nor description can drift.
    extended = schemas.get("cadence_storage_summary_v2", {})
    expected_output = storage_summary["outputSchema"]
    expected_output["title"] = "StorageSummaryV2"
    if (
        schema_digest(extended) != STORAGE_SUMMARY_V2_SHA256
        or extended.get("outputSchema") != expected_output
    ):
        raise ValueError("unreviewed versioned storage summary schema drift")

    def reviewed_schema(name: str, tool: dict[str, Any]) -> bool:
        if name in current_tools:
            return (
                schema_digest(tool) == fresh["historical_tool_sha256"][name]
                and {key: value for key, value in tool.items() if key != "outputSchema"}
                == {
                    key: value for key, value in current_tools[name].items()
                    if key != "outputSchema"
                }
            )
        return schemas.get(name) == tool

    legacy = read_json(project / "docs/contracts/MCP_V1_COMPATIBILITY_SNAPSHOT.json")
    snapshot = read_json(project / "docs/contracts/MCP_RELEASE_READINESS_V2_SNAPSHOT.json")
    addition = read_json(project / "docs/contracts/MCP_RUNTIME_CONFIG_V1_SNAPSHOT.json")
    power_addition = read_json(project / "docs/contracts/MCP_POWER_V1_SNAPSHOT.json")
    binding_addition = read_json(project / "docs/contracts/MCP_MEAS_CONTRACT_V2_SNAPSHOT.json")
    bandwidth_addition = read_json(project / "docs/contracts/MCP_BANDWIDTH_STUDY_V1_SNAPSHOT.json")
    offset_addition = read_json(project / "docs/contracts/MCP_OFFSET_STUDY_V1_SNAPSHOT.json")
    amplifier_addition = read_json(project / "docs/contracts/MCP_AMPLIFIER_SWEEP_V1_SNAPSHOT.json")
    spec_addition = read_json(project / "docs/contracts/MCP_AMPLIFIER_SPEC_V1_SNAPSHOT.json")
    layout_addition = read_json(project / "docs/contracts/MCP_LAYOUT_EDIT_V1_SNAPSHOT.json")
    delay_addition = read_json(project / "docs/contracts/MCP_CMOS_DELAY_V1_SNAPSHOT.json")
    if (
        type(delay_addition.get("schema_version")) is not int
        or delay_addition.get("schema_version") != 1
        or delay_addition.get("source_commit") != "cb47abde5907609ebff765cf2e5b78c763383d81"
        or set(delay_addition.get("tools", {})) != {"cadence_cmos_delay_result"}
        or any(not reviewed_schema(n, t) for n, t in delay_addition["tools"].items())
    ):
        raise ValueError("unreviewed CMOS delay schema drift")
    if (
        type(layout_addition.get("schema_version")) is not int
        or layout_addition.get("schema_version") != 1
        or layout_addition.get("source_main") != "a713eb6b1db2a90652501bb71a3dacbe75c65460"
        or set(layout_addition.get("tools", {})) != {
            "cadence_layout_inspect", "cadence_layout_fork", "cadence_layout_plan",
            "cadence_layout_apply", "cadence_layout_diff", "cadence_layout_select",
        }
        or any(not reviewed_schema(n, t) for n, t in layout_addition["tools"].items())
    ):
        raise ValueError("unreviewed layout edit schema drift")
    if (
        type(spec_addition.get("schema_version")) is not int
        or spec_addition.get("schema_version") != 1
        or spec_addition.get("source_main") != "f6206ced0a593104450663d6bfe05ce8a97983b9"
        or set(spec_addition.get("tools", {})) != {
            "cadence_amplifier_specification_catalog", "cadence_evaluate_amplifier_specifications",
        }
        or any(not reviewed_schema(n, t) for n, t in spec_addition["tools"].items())
    ):
        raise ValueError("unreviewed amplifier specification schema drift")
    if (
        type(amplifier_addition.get("schema_version")) is not int
        or amplifier_addition.get("schema_version") != 1
        or amplifier_addition.get("source_main") != "a809b5e19a61eadd747a8beca0da3ae2ee67a023"
        or set(amplifier_addition.get("tools", {})) != {
            "cadence_prepare_amplifier_sweep", "cadence_submit_amplifier_sweep",
            "cadence_amplifier_sweep_status", "cadence_amplifier_sweep_result",
            "cadence_cancel_amplifier_sweep",
        }
        or any(not reviewed_schema(n, t) for n, t in amplifier_addition["tools"].items())
    ):
        raise ValueError("unreviewed amplifier sweep schema drift")
    if (
        type(offset_addition.get("schema_version")) is not int
        or offset_addition.get("schema_version") != 1
        or offset_addition.get("source_main") != "09339c48c692f6e00e53b36adc725516b54b4daf"
        or set(offset_addition.get("tools", {})) != {"cadence_offset_study_result"}
        or any(not reviewed_schema(n, t) for n, t in offset_addition["tools"].items())
    ):
        raise ValueError("unreviewed offset study schema drift")
    slew_addition = read_json(project / "docs/contracts/MCP_SLEW_STUDY_V1_SNAPSHOT.json")
    if (
        type(slew_addition.get("schema_version")) is not int
        or slew_addition.get("schema_version") != 1
        or slew_addition.get("source_main") != "b49d826448c1ddab2a2b3d4e176d07db3462412d"
        or set(slew_addition.get("tools", {})) != {"cadence_slew_study_result"}
        or any(not reviewed_schema(n, t) for n, t in slew_addition["tools"].items())
    ):
        raise ValueError("unreviewed step study schema drift")
    if (
        type(bandwidth_addition.get("schema_version")) is not int
        or bandwidth_addition.get("schema_version") != 1
        or bandwidth_addition.get("source_main") != "d97d9934341d382c1131ee1f5d61ab8cc75ace38"
        or set(bandwidth_addition.get("tools", {})) != {"cadence_bandwidth_study_result"}
        or any(not reviewed_schema(n, t) for n, t in bandwidth_addition["tools"].items())
    ):
        raise ValueError("unreviewed bandwidth study schema drift")
    if (
        type(binding_addition.get("schema_version")) is not int
        or binding_addition.get("schema_version") != 1
        or binding_addition.get("source_main") != "0e85a12804d550279a9da0c5ebe9f92acabcc62e"
        or set(binding_addition.get("tools", {}))
        != {
            "cadence_measurement_catalog",
            "cadence_evaluate_specification_v2",
            "cadence_runtime_info_v2",
        }
        or any(not reviewed_schema(n, t) for n, t in binding_addition["tools"].items())
    ):
        raise ValueError("unreviewed versioned measurement binding schema drift")
    if (
        type(power_addition.get("schema_version")) is not int
        or power_addition.get("schema_version") != 1
        or power_addition.get("source_main") != "8009060edc076ccacb371c45d8f8fb3a335b150f"
        or set(power_addition.get("tools", {}))
        != {"cadence_describe_power_measurement", "cadence_power_measurement_result"}
        or any(not reviewed_schema(n, t) for n, t in power_addition["tools"].items())
    ):
        raise ValueError("unreviewed power schema drift")
    if (
        type(legacy.get("schema_version")) is not int
        or legacy["schema_version"] != 1
        or legacy.get("release_tag") != "v1.0.0"
        or legacy.get("tag_commit") != TAG_COMMIT
        or not isinstance(legacy.get("tools"), dict)
        or len(legacy["tools"]) != 22
    ):
        raise ValueError("historical baseline is empty, substituted or invalid")
    if (
        type(snapshot.get("schema_version")) is not int
        or snapshot["schema_version"] != 1
        or snapshot.get("source_main") != SNAPSHOT_COMMIT
        or not isinstance(snapshot.get("tools"), dict)
        or len(snapshot["tools"]) != 69
        or any(not reviewed_schema(name, tool) for name, tool in snapshot["tools"].items())
    ):
        raise ValueError("current full tool schema inventory differs from reviewed snapshot")
    if (
        type(addition.get("schema_version")) is not int
        or addition["schema_version"] != 1
        or addition.get("source_main") != RUNTIME_CONFIG_COMMIT
        or not isinstance(addition.get("tools"), dict)
        or set(addition["tools"]) != {"cadence_runtime_info"}
        or set(schemas)
        != (
            set(snapshot["tools"])
            | set(addition["tools"])
            | set(power_addition["tools"])
            | set(binding_addition["tools"])
            | set(bandwidth_addition["tools"])
            | set(slew_addition["tools"])
            | set(offset_addition["tools"])
            | set(amplifier_addition["tools"])
            | set(spec_addition["tools"])
            | set(layout_addition["tools"])
            | set(delay_addition["tools"])
            | {"cadence_storage_summary_v2"}
        )
        or any(not reviewed_schema(name, tool) for name, tool in addition["tools"].items())
    ):
        raise ValueError("unreviewed additive tool or runtime metadata schema drift")
    source = (project / "src/cadence_mcp_bridge/server.py").read_text(encoding="utf-8")
    current = declarations(source)
    layout_declarations = declarations(
        (project / "src/cadence_mcp_bridge/layout_server.py").read_text(encoding="utf-8")
    )
    if set(current) & set(layout_declarations):
        raise ValueError("duplicate layout tool declaration")
    current.update(layout_declarations)
    delay_declarations = declarations(
        (project / "src/cadence_mcp_bridge/cmos_delay_adapters.py").read_text(encoding="utf-8")
    )
    if set(delay_declarations) != {"cadence_cmos_delay_result"} or set(current) & set(
        delay_declarations
    ):
        raise ValueError("duplicate or unexpected CMOS delay tool declaration")
    current.update(delay_declarations)
    if set(current) != set(schemas) or any(current.get(n) != d for n, d in legacy["tools"].items()):
        raise ValueError("legacy tool declaration changed or was removed")
    expected_models = snapshot.get("legacy_model_canonical_lf_sha256")
    if not isinstance(expected_models, dict) or set(expected_models) != {
        "models.py",
        "measurement_models.py",
    }:
        raise ValueError("legacy shared model baseline is invalid")
    for name, expected in expected_models.items():
        data = (project / "src/cadence_mcp_bridge" / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("legacy shared model content changed")
    registry_models = (
        DesignRegistry,
        DesignContractRegistry,
        DesignAnalysisRegistry,
        DesignMeasurementRegistry,
        DesignSweepRegistry,
        DesignAnalogRegistry,
        DesignSpecificationRegistry,
        DesignPowerSpecificationRegistry,
    )
    for version, model in enumerate(registry_models, 1):
        if read_json(project / f"docs/schemas/design-registry-v{version}.schema.json") != (
            model.model_json_schema()
        ):
            raise ValueError("published registry schema changed")
    if read_json(project / "docs/schemas/paper-tran-workflow-v1.schema.json") != (
        PaperWorkflow.model_json_schema()
    ):
        raise ValueError("published transient workflow schema changed")
    metadata = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((project / "uv.lock").read_text(encoding="utf-8"))
    versions = [p["version"] for p in lock["package"] if p["name"] == "cadence-mcp-bridge"]
    runtime = ast.parse(
        (project / "src/cadence_mcp_bridge/__init__.py").read_text(encoding="utf-8")
    )
    runtime_versions = [
        n.value.value
        for n in runtime.body
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "__version__" for t in n.targets)
        and isinstance(n.value, ast.Constant)
    ]
    if (
        versions != [metadata["project"]["version"]]
        or runtime_versions != versions
        or versions != [__version__]
    ):
        raise ValueError("source, runtime, imported package and lock versions differ")
    if metadata["project"].get("license") != "Apache-2.0" or set(
        metadata["project"].get("license-files", [])
    ) != {"LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md"}:
        raise ValueError("modern license metadata differs")
    if hashlib.sha256((project / "LICENSE").read_bytes()).hexdigest() != APACHE_SHA256:
        raise ValueError("canonical Apache license differs")
    for notice in ("NOTICE", "THIRD_PARTY_NOTICES.md"):
        if not (project / notice).read_bytes().strip():
            raise ValueError("required notice is absent or empty")
    return {
        "audit_version": 1,
        "technical_contract_audit": "PASS",
        "mcp_tools": len(schemas),
        "legacy_declarations_preserved": 22,
        "legacy_models_preserved": 2,
        "registry_schemas_preserved": 7,
        "registry_schemas": 8,
        "package_version": __version__,
        "license": "Apache-2.0",
        "conditional_semver_recommendation": "requires_behavior_and_migration_review",
        "reviewed_fresh_policy_output_transitions": sorted(FRESH_CONSUMER_TOOLS),
        "resource_consumer_transition_version": 2,
        "comparison_scope": "declarations_shared_models_current_schemas_not_universal_behavior",
        "publication_authorized": False,
        "unverified_external_gates": [
            "exact_release_candidate_and_version_qualification",
            "CLAUDE_REAL_CLIENT_UNVERIFIED",
            "complete_Codex_loaded_identity_graceful_shutdown_new_lifecycle_NOT_VERIFIED",
            "imported_planning_LEGAL_REVIEW_REQUIRED_for_repository_bundle",
            "explicit_exact_publication_authority",
        ],
        "runtime_service_calls": 0,
        "remote_contact": False,
        "new_simulations": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        result = inspect(ROOT, asyncio.run(inventory()))
    except (OSError, ValueError, KeyError, TypeError):
        print(json.dumps({"technical_contract_audit": "FAIL", "publication_authorized": False}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
