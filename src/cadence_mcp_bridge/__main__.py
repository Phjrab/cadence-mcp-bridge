"""Safe command-line entry point for local validation."""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from cadence_mcp_bridge import __version__
from cadence_mcp_bridge.config import BridgeConfig
from cadence_mcp_bridge.designs import (
    DesignAnalysisRegistry,
    DesignContractRegistry,
    DesignMeasurementRegistry,
    DesignRegistry,
    RegistryBase,
    load_design_registry,
    register_designs,
)
from cadence_mcp_bridge.environments import (
    EnvironmentProfile,
    EnvironmentRejected,
    load_environment,
    prepare_environment,
    profile_path_reason,
    qualify_environment,
)
from cadence_mcp_bridge.errors import ConfigurationError, InvalidInputError
from cadence_mcp_bridge.onboarding import (
    OnboardingRejected,
    configured_registries_valid,
    export_client_config,
    export_starter,
    verify_contracts,
)
from cadence_mcp_bridge.pdk_adapters import PdkRegistry, load_pdk_registry, register_pdk_adapters
from cadence_mcp_bridge.stdio import run_stdio_server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cadence-mcp-bridge",
        description="Validate the local Cadence MCP bridge installation.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command")
    from cadence_mcp_bridge.generic_schematic_cli import add_parser as add_schematic_parser
    from cadence_mcp_bridge.paper_tran_options import add_parser as add_paper_tran_parser
    from cadence_mcp_bridge.prelayout_options import add_parser as add_prelayout_parser
    from cadence_mcp_bridge.prelayout_options import add_workflow_parser

    add_paper_tran_parser(subparsers)
    add_schematic_parser(subparsers)
    add_prelayout_parser(subparsers)
    add_workflow_parser(subparsers)
    subparsers.add_parser(
        "config-check",
        help="Validate configuration without connecting to Cadence.",
    )
    subparsers.add_parser(
        "serve",
        help="Run the explicit legacy compatibility stdio launch.",
    )
    operator_server = subparsers.add_parser(
        "serve-operator", help="Serve an explicit operator context; no legacy fallback.",
        # Never select an experimental or dedicated profile from a partial option.
        allow_abbrev=False,
    )
    dedicated_server = operator_server.add_mutually_exclusive_group()
    dedicated_server.add_argument(
        "--registered-research-generation", nargs=2, metavar=("FILE", "SHA256"),
        help="Serve one host-registered research generation.",
    )
    dedicated_server.add_argument(
        "--fixed-research-analysis", nargs=2, metavar=("FILE", "SHA256"),
        help="Serve host-enrolled analyses of one verified saved revision.",
    )
    dedicated_server.add_argument(
        "--layout-v2", action="store_true",
        help="Opt in to the experimental layout profile with v1 and v2 tools. "
        "Execution requires a registered layout provider.",
    )
    dedicated_server.add_argument(
        "--registered-mos-edit", action="store_true",
        help="Serve the exact MOS edit selected in the operator context.",
    )
    dedicated_server.add_argument(
        "--fixed-amp-pm0", action="store_true",
        help="Serve only the exact registered amplifier PM0 apply and replay tool.",
    )
    dedicated_server.add_argument(
        "--retained-device-op", action="store_true",
        help="Serve only the registered retained DC and device operating-point lookup.",
    )
    operator_server.add_argument(
        "--retained-amp-comparison", nargs=2, metavar=("FILE", "SHA256"),
        help="Expose one host-pinned, already saved amplifier comparison.",
    )
    operator_server.add_argument(
        "--retained-amp-pm0", nargs=2, metavar=("FILE", "SHA256"),
        help="Expose one host-pinned historical PM0 plan, outcome and saved observation.",
    )
    generation = subparsers.add_parser(
        "operator-research-generation", help="Prepare or use a research generation.",
    )
    generation.add_argument("--registration", nargs=2, metavar=("FILE", "SHA256"))
    generation_actions = generation.add_subparsers(dest="generation_action", required=True)
    prepare = generation_actions.add_parser(
        "prepare",
        help="Prepare canonical generation inputs offline without authorizing execution.",
    )
    prepare.add_argument("--request", nargs=2, metavar=("FILE", "SHA256"), required=True)
    prepare.add_argument(
        "--evidence", action="append", nargs=2, metavar=("FILE", "SHA256"), required=True,
        help="Supply one trusted raw evidence file and its digest; repeat for each evidence pin.",
    )
    prepare.add_argument("--output-directory", type=Path, required=True)
    for action in ("plan", "apply", "status", "handoff"):
        command = generation_actions.add_parser(action)
        command.add_argument("--request", nargs=2, metavar=("FILE", "SHA256"), required=True)
        if action == "handoff":
            command.add_argument("--output", type=Path, required=True)
            source = command.add_argument_group("verified analysis source export")
            mode = source.add_mutually_exclusive_group()
            mode.add_argument(
                "--analysis-source", action="store_true",
                help="Export the verified generated bench/ADE source to --output.",
            )
            mode.add_argument(
                "--recover-retained-source", action="store_true",
                help="Export independently pinned retained source evidence for an UNKNOWN run.",
            )
            source.add_argument("--settings", type=Path)
            source.add_argument("--context")
            for name in ("phase-record", "completion", "runtime-manifest", "runtime-registration"):
                source.add_argument(f"--{name}", nargs=2, metavar=("FILE", "SHA256"))
            for name in (
                "recovery-enrollment", "locked-witness", "nominal-input", "retained-input",
            ):
                source.add_argument(f"--{name}", nargs=2, metavar=("FILE", "SHA256"))
    mos_edit = subparsers.add_parser(
        "operator-mos-edit", help="Use one host-registered MOS edit.",
    )
    mos_edit.add_argument("--settings", type=Path, required=True)
    mos_edit.add_argument("--context", required=True)
    mos_actions = mos_edit.add_subparsers(dest="mos_edit_action", required=True)
    mos_actions.add_parser(
        "inspect-sizing", help="Read the exact registered W/L target and limits.",
    )
    for action in (
        "plan", "apply", "lookup", "plan-sizing", "apply-sizing", "lookup-sizing", "compare-sizing",
    ):
        command = mos_actions.add_parser(action)
        command.add_argument("--request", nargs=2, metavar=("FILE", "SHA256"), required=True)
    starter = subparsers.add_parser(
        "operator-starter", help="Export packaged fictional templates and guide."
    )
    starter.add_argument("--output", type=Path, required=True)
    from cadence_mcp_bridge.operator_setup import add_setup_parser

    add_setup_parser(subparsers)
    from cadence_mcp_bridge.design_cli import add_design_plan_parser

    add_design_plan_parser(subparsers)
    from cadence_mcp_bridge.layout_cli import add_layout_parser

    add_layout_parser(subparsers)
    from cadence_mcp_bridge.cmos_delay_adapters import add_cmos_delay_parser

    add_cmos_delay_parser(subparsers)
    from cadence_mcp_bridge.feature_guidance import add_features_parser

    add_features_parser(subparsers)
    from cadence_mcp_bridge.result_reports import add_results_parser

    add_results_parser(subparsers)
    from cadence_mcp_bridge.candidate_cli import add_candidates_parser

    add_candidates_parser(subparsers)
    from cadence_mcp_bridge.extraction_recovery import add_recovery_parser

    add_recovery_parser(subparsers)
    from cadence_mcp_bridge.generic_analog import add_analog_parser

    add_analog_parser(subparsers)
    runtime = subparsers.add_parser(
        "runtime", help="Operator-only local immutable context inspection."
    )
    runtime_actions = runtime.add_subparsers(dest="runtime_action", required=True)
    runtime_actions.add_parser("schema")
    for action in ("verify", "resolve"):
        command = runtime_actions.add_parser(action)
        command.add_argument("--settings", type=Path)
        command.add_argument("--context")
        if action == "resolve":
            command.add_argument("--design-id", required=True)
    domain = subparsers.add_parser("domain", help="Existing-domain operator provisioning only.")
    domain_actions = domain.add_subparsers(dest="domain_action", required=True)
    domain_export = domain_actions.add_parser("export-helper-bundle")
    domain_export.add_argument("--output", type=Path, required=True)
    domain_plan = domain_actions.add_parser(
        "plan-existing",
        aliases=[
            "plan-legacy-seal", "plan-result-limit-v6",
            "plan-result-limit-v7", "plan-result-limit-v8", "plan-result-limit-v9",
            "plan-result-limit-v10",
            "plan-result-limit-v11",
            "plan-result-limit-v12",
            "plan-result-limit-v13",
            "plan-result-limit-v14",
            "plan-result-limit-v15",
            "plan-result-limit-v16",
            "plan-result-limit-v17",
            "plan-result-limit-v18",
            "plan-result-limit-v19",
            "plan-result-limit-v20",
        ],
    )
    domain_plan.add_argument("--profile", type=Path, required=True)
    domain_plan.add_argument("--output", type=Path, required=True)
    domain_plan.add_argument("--expected-helper-sha256", required=True)
    setup_export = domain_actions.add_parser("export-setup-helper-bundle")
    setup_export.add_argument("--output", type=Path, required=True)
    setup_stage = domain_actions.add_parser("stage-setup-helper", aliases=["stage-helper"])
    setup_stage.add_argument("--profile", type=Path, required=True)
    setup_stage.add_argument("--expected-helper-sha256", required=True)
    setup_plan = domain_actions.add_parser("plan-fresh")
    for name in ("profile", "output"):
        setup_plan.add_argument("--" + name, type=Path, required=True)
    setup_plan.add_argument("--expected-helper-sha256", required=True)
    setup_apply = domain_actions.add_parser("apply-fresh")
    for name in ("profile", "plan", "output"):
        setup_apply.add_argument("--" + name, type=Path, required=True)
    setup_apply.add_argument("--expected-plan-sha256", required=True)
    setup_apply.add_argument("--expected-helper-sha256", required=True)
    setup_apply.add_argument("--operator-authority", required=True)
    setup_existing = domain_actions.add_parser("register-existing")
    for name in ("profile", "output"):
        setup_existing.add_argument("--" + name, type=Path, required=True)
    setup_existing.add_argument("--expected-helper-sha256", required=True)
    setup_existing.add_argument("--identity-manifest-sha256", required=True)
    setup_existing.add_argument("--operator-authority", required=True)
    domain_apply = domain_actions.add_parser(
        "apply-existing",
        aliases=[
            "seal-existing", "apply-result-limit-v6",
            "apply-result-limit-v7", "apply-result-limit-v8", "apply-result-limit-v9",
            "apply-result-limit-v10",
            "apply-result-limit-v11",
            "apply-result-limit-v12",
            "apply-result-limit-v13",
            "apply-result-limit-v14",
            "apply-result-limit-v15",
            "apply-result-limit-v16",
            "apply-result-limit-v17",
            "apply-result-limit-v18",
            "apply-result-limit-v19",
            "apply-result-limit-v20",
        ],
    )
    for name in ("profile", "plan", "output"):
        domain_apply.add_argument("--" + name, type=Path, required=True)
    domain_apply.add_argument("--expected-plan-sha256", required=True)
    domain_apply.add_argument("--expected-helper-sha256", required=True)
    domain_apply.add_argument("--operator-authority", required=True)
    operation = subparsers.add_parser(
        "operation", help="Operator authority/plan and fixed native lifecycle."
    )
    operation_actions = operation.add_subparsers(dest="operation_action", required=True)
    operation_actions.add_parser("grant-schema")
    operation_actions.add_parser("request-schema")
    journal_status = operation_actions.add_parser("journal-status")
    journal_status.add_argument("--settings", type=Path, required=True)
    journal_status.add_argument("--context", required=True)
    journal_status.add_argument("--operation-id", required=True)
    journal_status.add_argument("--expected-plan-sha256", required=True)
    for name in ("check-authority", "plan"):
        command = operation_actions.add_parser(name)
        command.add_argument("--settings", type=Path, required=True)
        command.add_argument("--context", required=True)
        command.add_argument("--grant", type=Path, required=True)
        command.add_argument("--expected-grant-sha256", required=True)
        if name == "plan":
            command.add_argument("--request", type=Path, required=True)
    for name in ("submit", "reconcile", "cancel-pending", "result"):
        command = operation_actions.add_parser(name)
        for field in ("settings", "provider-binding"):
            command.add_argument("--" + field, type=Path, required=True)
        for field in (
            "context",
            "operation-id",
            "expected-plan-sha256",
            "expected-provider-sha256",
        ):
            command.add_argument("--" + field, required=True)
        if name not in ("reconcile", "result"):
            command.add_argument("--grant", type=Path, required=True)
            command.add_argument("--expected-grant-sha256", required=True)
        if name == "submit":
            command.add_argument("--request", type=Path, required=True)
    authority = subparsers.add_parser(
        "operator-authority", help="Explicit authenticated OS-operator confirmation; no EDA."
    )
    authority_actions = authority.add_subparsers(dest="authority_action", required=True)
    authority_export = authority_actions.add_parser("export-helper")
    authority_export.add_argument("--output", type=Path, required=True)
    authority_stage = authority_actions.add_parser("stage")
    authority_stage.add_argument("--profile", type=Path, required=True)
    authority_stage.add_argument("--expected-helper-sha256", required=True)
    for name in ("confirm", "inspect", "revoke"):
        command = authority_actions.add_parser(name)
        for field in ("settings", "grant", "output"):
            command.add_argument("--" + field, type=Path, required=True)
        for field in (
            "context",
            "expected-grant-sha256",
            "identity-manifest-sha256",
            "expected-helper-sha256",
        ):
            command.add_argument("--" + field, required=True)
        if name != "inspect":
            command.add_argument("--operator-authority", required=True)
    specification = subparsers.add_parser("native-specification", help="Registered native targets.")
    spec_actions = specification.add_subparsers(dest="spec_action", required=True)
    spec_actions.add_parser("schema")
    for name in ("list", "evaluate"):
        command = spec_actions.add_parser(name)
        command.add_argument("--settings", type=Path, required=True)
        command.add_argument("--context", required=True)
        if name == "evaluate":
            command.add_argument("--spec-id", required=True)
            command.add_argument("--expected-contract-sha256", required=True)
            command.add_argument("--operation-id")
            command.add_argument("--expected-plan-sha256")
    sweep = subparsers.add_parser("native-sweep", help="Bounded registered native1D lifecycle.")
    sweep_actions = sweep.add_subparsers(dest="sweep_action", required=True)
    sweep_actions.add_parser("schema")
    for name in ("plan", "submit", "advance", "status", "result"):
        command = sweep_actions.add_parser(name)
        command.add_argument("--settings", type=Path, required=True)
        command.add_argument("--context", required=True)
        if name in ("plan", "submit"):
            command.add_argument("--request", type=Path, required=True)
        if name != "plan":
            command.add_argument("--sweep-id", required=True)
            command.add_argument("--expected-plan-sha256", required=True)
    enrollment = subparsers.add_parser(
        "native-registration", help="Operator-only read-only OA/ADE/dependency fingerprints."
    )
    enrollment_actions = enrollment.add_subparsers(dest="enrollment_action", required=True)
    enrollment_actions.add_parser("schema")
    enrollment_observe = enrollment_actions.add_parser("observe")
    for field in ("settings", "request", "output"):
        enrollment_observe.add_argument("--" + field, type=Path, required=True)
    enrollment_observe.add_argument("--context", required=True)
    enrollment_assemble = enrollment_actions.add_parser("assemble")
    enrollment_assemble.add_argument("--settings", type=Path, required=True)
    enrollment_assemble.add_argument("--context", required=True)
    enrollment_assemble.add_argument("--identity-manifest-sha256", required=True)
    enrollment_assemble.add_argument("--output", type=Path, required=True)
    for field in ("request", "record", "reader-definition"):
        enrollment_assemble.add_argument("--" + field, type=Path, required=True, action="append")
    enrollment_actions.add_parser("reader-schema")
    native = subparsers.add_parser(
        "native-runtime", help="Explicit operator fixed native runtime export/setup; no grant."
    )
    native_actions = native.add_subparsers(dest="native_action", required=True)
    native_actions.add_parser("schema")
    native_bundle = native_actions.add_parser("bundle")
    native_bundle.add_argument("--tran-summary", action="store_true")
    native_bundle.add_argument("--prelayout-geometry", action="store_true")
    for field in ("settings", "registration", "output"):
        native_bundle.add_argument("--" + field, type=Path, required=True)
    native_bundle.add_argument("--context", required=True)
    for name in ("stage", "activate", "inspect", "revoke", "update", "preflight"):
        command = native_actions.add_parser(name)
        command.add_argument("--tran-summary", action="store_true")
        command.add_argument("--prelayout-geometry", action="store_true")
        command.add_argument("--bundle", type=Path, required=True)
        command.add_argument("--expected-manifest-sha256", required=True)
        if name not in ("inspect", "preflight"):
            command.add_argument("--operator-authority", required=True)
        if name == "update":
            command.add_argument("--previous-manifest-sha256", required=True)
    ade = subparsers.add_parser("ade-input", help="Local ADE L artifacts; no native execution.")
    ade_actions = ade.add_subparsers(dest="ade_action", required=True)
    ade_actions.add_parser("schema")
    for name in ("compile", "verify-input"):
        command = ade_actions.add_parser(name)
        command.add_argument("--settings", type=Path, required=True)
        command.add_argument("--context", required=True)
        command.add_argument("--grant", type=Path, required=True)
        command.add_argument("--expected-grant-sha256", required=True)
        command.add_argument("--request", type=Path, required=True)
        command.add_argument("--registration", type=Path, required=True)
        command.add_argument("--expected-registration-sha256", required=True)
        command.add_argument("--operation-id", required=True)
        command.add_argument("--expected-plan-sha256", required=True)
        if name == "compile":
            command.add_argument("--output", type=Path, required=True)
        else:
            command.add_argument("--native-input", type=Path, required=True)
    reader = subparsers.add_parser(
        "result-reader", help="Local generic reader artifacts and unattested frame validation."
    )
    reader_actions = reader.add_subparsers(dest="reader_action", required=True)
    reader_actions.add_parser("schema")
    for name in ("compile", "project-frame"):
        command = reader_actions.add_parser(name)
        command.add_argument("--settings", type=Path, required=True)
        command.add_argument("--context", required=True)
        command.add_argument("--plan", type=Path, required=True)
        command.add_argument("--expected-plan-sha256", required=True)
        command.add_argument("--ade-registration", type=Path, required=True)
        command.add_argument("--expected-ade-sha256", required=True)
        command.add_argument("--reader-registration", type=Path, required=True)
        command.add_argument("--expected-reader-sha256", required=True)
        command.add_argument("--operation-id", required=True)
        command.add_argument("--execution-input-sha256", required=True)
        if name == "compile":
            command.add_argument("--output", type=Path, required=True)
        else:
            command.add_argument("--frame", type=Path, required=True)
    runner = subparsers.add_parser(
        "runner", help="Fixed installed runner content workflow; no simulation."
    )
    actions = runner.add_subparsers(dest="runner_action", required=True)
    trust = actions.add_parser("trust")
    trust.add_argument("--profile", type=Path, required=True)
    trust.add_argument("--output", type=Path, required=True)
    prepare = actions.add_parser("bundle")
    prepare.add_argument("--profile", type=Path, required=True)
    prepare.add_argument("--output", type=Path, required=True)
    export = actions.add_parser("export-installer")
    export.add_argument("--output", type=Path, required=True)
    repair_plan = actions.add_parser("repair-plan")
    repair_plan.add_argument("--profile", type=Path, required=True)
    repair_plan.add_argument("--output", type=Path, required=True)
    repair_plan.add_argument("--model-include", type=Path)
    repair_export = actions.add_parser("export-repair-helper")
    repair_export.add_argument("--output", type=Path, required=True)
    preflight = actions.add_parser("preflight")
    preflight.add_argument("--bundle", type=Path, required=True)
    preflight.add_argument("--expected-plan-sha256", required=True)
    for name in ("install", "verify"):
        command = actions.add_parser(name)
        command.add_argument("--target", type=Path, required=True)
        command.add_argument("--expected-plan-sha256", required=True)
        if name == "install":
            command.add_argument("--bundle", type=Path, required=True)
    subparsers.add_parser("doctor", help="Inspect local prerequisites without remote contact.")
    for name in ("verify", "client-config"):
        onboarding = subparsers.add_parser(name, help="Operator-only integrated onboarding.")
        onboarding.add_argument("--profile", type=Path, required=True)
        onboarding.add_argument("--design-registry", type=Path, required=True)
        onboarding.add_argument("--pdk-registry", type=Path, required=True)
        if name == "verify":
            onboarding.add_argument("--remote-preflight", action="store_true")
        else:
            onboarding.add_argument("--runtime-settings", type=Path)
            onboarding.add_argument("--context")
            onboarding.add_argument("--journal", type=Path, required=True)
            onboarding.add_argument("--sweep-journal", type=Path)
            onboarding.add_argument("--output", type=Path, required=True)
            onboarding.add_argument(
                "--format", choices=("codex", "mcp-json", "claude-desktop"), required=True
            )
    environment = subparsers.add_parser(
        "environment", help="Operator-only environment contracts; does not activate MCP execution."
    )
    actions = environment.add_subparsers(dest="environment_action", required=True)
    actions.add_parser("schema", help="Print the versioned environment JSON schema.")
    for action in ("validate", "prepare", "qualify"):
        command = actions.add_parser(action)
        command.add_argument("--profile", type=Path, required=True)
        if action == "prepare":
            command.add_argument("--output", type=Path, required=True)
    design = subparsers.add_parser("design", help="Operator-only local design registry contracts.")
    design_actions = design.add_subparsers(dest="design_action", required=True)
    schema = design_actions.add_parser(
        "schema", help="Print the versioned design registry JSON schema."
    )
    schema.add_argument("--schema-version", type=int, choices=(1, 2, 3, 4, 5, 6, 7, 8), default=1)
    for action in ("validate", "register"):
        command = design_actions.add_parser(action)
        command.add_argument("--registry", type=Path, required=True)
        if action == "register":
            command.add_argument("--output", type=Path, required=True)
    pdk = subparsers.add_parser("pdk", help="Operator-only local PDK capability contracts.")
    pdk_actions = pdk.add_subparsers(dest="pdk_action", required=True)
    pdk_actions.add_parser("schema", help="Print runtime PDK registry schema v2.")
    for action in ("validate", "register"):
        command = pdk_actions.add_parser(action)
        command.add_argument("--registry", type=Path, required=True)
        if action == "register":
            command.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    if arguments.command == "schematic":
        from cadence_mcp_bridge.generic_schematic_cli import run_cli as run_schematic

        return run_schematic(arguments)
    if arguments.command == "paper-tran":
        from cadence_mcp_bridge.paper_tran import run_cli as run_tran

        return run_tran(arguments)
    if arguments.command == "prelayout-workflow":
        from cadence_mcp_bridge.prelayout_workflow_cli import run_cli as run_workflow

        return run_workflow(arguments)
    if arguments.command == "prelayout":
        from cadence_mcp_bridge.prelayout_cli import run_cli

        return run_cli(arguments)
    if arguments.command == "operator-research-generation":
        if arguments.generation_action == "prepare":
            if arguments.registration is not None:
                parser.error("research generation prepare does not accept --registration")
            from cadence_mcp_bridge.research_generation_prepare_cli import (
                run_prepare_research_generation,
            )

            return run_prepare_research_generation(arguments)
        if arguments.registration is None:
            parser.error("registered generation actions require --registration FILE SHA256")
        from cadence_mcp_bridge.research_generation_adapter import run_registered_generation

        return run_registered_generation(arguments)
    if arguments.command == "operator-mos-edit":
        from cadence_mcp_bridge.registered_mos_edit_server import run_registered_mos_edit

        return run_registered_mos_edit(arguments)
    if arguments.command == "cmos-delay":
        from cadence_mcp_bridge.cmos_delay_adapters import cmos_delay_cli

        return cmos_delay_cli(arguments)
    if arguments.command == "layout":
        from cadence_mcp_bridge.layout_cli import layout_cli

        return layout_cli(arguments)
    if arguments.command == "operator-design":
        from cadence_mcp_bridge.design_cli import run_design_plan

        return run_design_plan(arguments)
    if arguments.command == "operator-recovery":
        from cadence_mcp_bridge.extraction_recovery import recovery_cli

        return recovery_cli(arguments)
    if arguments.command == "operator-analog":
        from cadence_mcp_bridge.generic_analog import analog_cli

        return analog_cli(arguments)
    if arguments.command == "operator-results":
        from cadence_mcp_bridge.result_reports import results_cli

        return results_cli(arguments)
    if arguments.command == "operator-candidates":
        from cadence_mcp_bridge.candidate_cli import candidates_cli

        return candidates_cli(arguments)
    if arguments.command == "operator-features":
        from cadence_mcp_bridge.feature_guidance import features_cli

        return features_cli(arguments)
    if arguments.command == "operator-setup":
        from cadence_mcp_bridge.operator_setup import run_setup

        return run_setup(arguments)
    if arguments.command == "operator-starter":
        try:
            result = export_starter(arguments.output)
        except (OSError, ValueError):
            print(json.dumps(dict(status="rejected", reason="starter_output_invalid")))
            return 1
        print(json.dumps(result, sort_keys=True))
        return 0
    if arguments.command == "native-registration":
        from cadence_mcp_bridge.native_registration import (
            ReaderDefinition,
            RegistrationProbeRequest,
            assemble,
            operator_observe,
        )
        from cadence_mcp_bridge.operator_operations import OperationRejected
        from cadence_mcp_bridge.runtime_context import load_runtime

        try:
            if arguments.enrollment_action == "schema":
                enrollment_result = RegistrationProbeRequest.model_json_schema()
            elif arguments.enrollment_action == "reader-schema":
                enrollment_result = ReaderDefinition.model_json_schema()
            else:
                contexts = load_runtime(arguments.settings.resolve())
                context = next(
                    (c for c in contexts if c.binding.context_id == arguments.context), None
                )
                if context is None:
                    raise OperationRejected("unknown_context_id")
                if arguments.enrollment_action == "assemble":
                    enrollment_result = assemble(
                        context,
                        arguments.request,
                        arguments.record,
                        arguments.reader_definition,
                        arguments.identity_manifest_sha256,
                        arguments.output.resolve(),
                    )
                else:
                    enrollment_result = operator_observe(
                        context, arguments.request.resolve(), arguments.output.resolve()
                    )
        except (OSError, ValueError, KeyError) as failure:
            reason = "native_registration_invalid"
            if isinstance(failure, OperationRejected) and failure.reason in {
                "registration_source_cell_scope", "registration_source_state_scope",
            }:
                reason = failure.reason
            print(json.dumps({"status": "blocked", "reason": reason}))
            return 1
        print(json.dumps(enrollment_result, sort_keys=True))
        return 0
    if arguments.command == "ade-input":
        from cadence_mcp_bridge.generic_ade import AdeExecutionRegistration, operator_inputs
        from cadence_mcp_bridge.operator_operations import OperationRejected

        try:
            if arguments.ade_action == "schema":
                ade_result = AdeExecutionRegistration.model_json_schema()
            else:
                ade_result = operator_inputs(
                    arguments.settings,
                    arguments.context,
                    arguments.grant,
                    arguments.expected_grant_sha256,
                    arguments.request,
                    arguments.registration,
                    arguments.expected_registration_sha256,
                    arguments.operation_id,
                    arguments.expected_plan_sha256,
                    getattr(arguments, "output", None),
                    getattr(arguments, "native_input", None),
                )
        except (
            OSError,
            ValueError,
            ConfigurationError,
            InvalidInputError,
            RecursionError,
        ) as failure:
            print(
                json.dumps(
                    {
                        "status": "ADE_INPUT_REJECTED",
                        "reason": failure.reason
                        if isinstance(failure, OperationRejected)
                        else "ade_document_invalid",
                        "execution_authorized": False,
                        "remote_contact": False,
                    }
                )
            )
            return 1
        print(json.dumps(ade_result, sort_keys=True))
        return 0
    if arguments.command == "result-reader":
        from cadence_mcp_bridge.generic_measurements import (
            GenericReaderRegistration,
            operator_reader,
        )
        from cadence_mcp_bridge.operator_operations import OperationRejected

        try:
            if arguments.reader_action == "schema":
                reader_result = GenericReaderRegistration.model_json_schema()
            else:
                reader_result = operator_reader(
                    arguments.settings,
                    arguments.context,
                    arguments.plan,
                    arguments.expected_plan_sha256,
                    arguments.ade_registration,
                    arguments.expected_ade_sha256,
                    arguments.reader_registration,
                    arguments.expected_reader_sha256,
                    arguments.operation_id,
                    arguments.execution_input_sha256,
                    getattr(arguments, "output", None),
                    getattr(arguments, "frame", None),
                )
        except (
            OSError,
            ValueError,
            ConfigurationError,
            InvalidInputError,
            RecursionError,
        ) as failure:
            print(
                json.dumps(
                    {
                        "status": "RESULT_READER_REJECTED",
                        "reason": failure.reason
                        if isinstance(failure, OperationRejected)
                        else "reader_document_invalid",
                        "execution_authorized": False,
                        "remote_contact": False,
                    }
                )
            )
            return 1
        print(json.dumps(reader_result, sort_keys=True, allow_nan=False))
        return 0
    if arguments.command == "native-specification":
        import asyncio

        from cadence_mcp_bridge.errors import BridgeError
        from cadence_mcp_bridge.native_service import NativeOperationService
        from cadence_mcp_bridge.native_specifications import (
            NativeSpecificationCatalog,
            NativeSpecificationQuery,
            NativeSpecificationSupervisor,
        )
        from cadence_mcp_bridge.runtime_context import load_runtime

        try:
            if arguments.spec_action == "schema":
                spec_result = NativeSpecificationCatalog.model_json_schema()
            else:
                context = next(
                    (
                        c
                        for c in load_runtime(arguments.settings.resolve())
                        if c.binding.context_id == arguments.context
                    ),
                    None,
                )
                if context is None:
                    raise ValueError("unknown_context")
                specifications = NativeSpecificationSupervisor(NativeOperationService(context))
                if arguments.spec_action == "list":
                    spec_result = specifications.listing()
                else:
                    spec_result = asyncio.run(
                        specifications.result(
                            NativeSpecificationQuery(
                                spec_id=arguments.spec_id,
                                expected_contract_sha256=arguments.expected_contract_sha256,
                                operation_id=arguments.operation_id,
                                expected_plan_sha256=arguments.expected_plan_sha256,
                            )
                        )
                    ).model_dump(mode="json")
        except (BridgeError, ValueError, OSError):
            print(
                json.dumps(
                    {"status": "NATIVE_SPECIFICATION_REJECTED", "execution_authorized": False}
                )
            )
            return 1
        print(json.dumps(spec_result, sort_keys=True, allow_nan=False))
        return 0
    if arguments.command == "native-sweep":
        import asyncio

        from cadence_mcp_bridge.errors import BridgeError
        from cadence_mcp_bridge.native_service import NativeOperationService
        from cadence_mcp_bridge.native_sweeps import (
            NativeSweepQuery,
            NativeSweepRequest,
            NativeSweepSubmission,
            NativeSweepSupervisor,
        )
        from cadence_mcp_bridge.operator_operations import bounded_document
        from cadence_mcp_bridge.runtime_context import load_runtime

        async def run_sweep() -> dict[str, object]:
            if arguments.sweep_action == "schema":
                return NativeSweepRequest.model_json_schema()
            context = next(
                (
                    c
                    for c in load_runtime(arguments.settings.resolve())
                    if c.binding.context_id == arguments.context
                ),
                None,
            )
            if context is None:
                raise ValueError("unknown_context")
            native = NativeOperationService(context)
            supervisor = NativeSweepSupervisor(native)
            if arguments.sweep_action in ("plan", "submit"):
                request = NativeSweepRequest.model_validate_json(
                    bounded_document(arguments.request)
                )
            if arguments.sweep_action == "plan":
                return (await supervisor.plan(request)).model_dump(mode="json")
            query = NativeSweepQuery(
                sweep_id=arguments.sweep_id, expected_plan_sha256=arguments.expected_plan_sha256
            )
            if arguments.sweep_action == "submit":
                result = await supervisor.submit(
                    NativeSweepSubmission(**query.model_dump(), request=request)
                )
            elif arguments.sweep_action == "advance":
                result = await supervisor.advance(query)
            elif arguments.sweep_action == "status":
                result = await supervisor.status(query)
            else:
                return (await supervisor.result(query)).model_dump(mode="json")
            return result.model_dump(mode="json")

        try:
            result = asyncio.run(run_sweep())
        except (BridgeError, ValueError, OSError):
            print(json.dumps({"status": "NATIVE_SWEEP_REJECTED", "execution_authorized": False}))
            return 1
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return 0
    if arguments.command == "native-runtime":
        from cadence_mcp_bridge.native_runtime import NativeRegistration, bundle, setup_runtime
        from cadence_mcp_bridge.operator_operations import OperationRejected
        from cadence_mcp_bridge.runtime_context import load_runtime

        try:
            if arguments.native_action == "schema":
                native_result = NativeRegistration.model_json_schema()
            elif arguments.native_action != "bundle":
                native_result = setup_runtime(
                    arguments.bundle,
                    arguments.expected_manifest_sha256,
                    arguments.native_action,
                    getattr(arguments, "operator_authority", None),
                    getattr(arguments, "previous_manifest_sha256", None),
                    tran_summary=arguments.tran_summary,
                    prelayout_geometry=arguments.prelayout_geometry,
                )
            else:
                context = next(
                    (
                        c
                        for c in load_runtime(arguments.settings.resolve())
                        if c.binding.context_id == arguments.context
                    ),
                    None,
                )
                if context is None:
                    raise OperationRejected("native_runtime_unknown_context")
                native_result = bundle(
                    context, arguments.registration, arguments.output,
                    tran_summary=arguments.tran_summary,
                    prelayout_geometry=arguments.prelayout_geometry,
                )
        except (
            OSError,
            ValueError,
            ConfigurationError,
            InvalidInputError,
            RecursionError,
        ) as failure:
            print(
                json.dumps(
                    {
                        "status": "NATIVE_RUNTIME_REJECTED",
                        "reason": failure.reason
                        if isinstance(failure, OperationRejected)
                        else "native_registration_invalid",
                        "execution_authorized": False,
                        "remote_contact": getattr(failure, "remote_contact", False),
                    }
                )
            )
            return 1
        print(json.dumps(native_result, sort_keys=True))
        return 0
    if arguments.command == "operator-authority":
        from cadence_mcp_bridge import operator_confirmation
        from cadence_mcp_bridge.operator_operations import OperationRejected
        from cadence_mcp_bridge.runtime_context import load_runtime

        try:
            if arguments.authority_action == "export-helper":
                authority_result = operator_confirmation.export(arguments.output)
            elif arguments.authority_action == "stage":
                authority_result = operator_confirmation.stage(
                    arguments.profile, arguments.expected_helper_sha256
                )
            else:
                context = next(
                    (
                        c
                        for c in load_runtime(arguments.settings.resolve())
                        if c.binding.context_id == arguments.context
                    ),
                    None,
                )
                if context is None:
                    raise OperationRejected("unknown_context_id")
                authority_result = operator_confirmation.perform(
                    context,
                    arguments.grant,
                    arguments.expected_grant_sha256,
                    arguments.identity_manifest_sha256,
                    arguments.expected_helper_sha256,
                    arguments.authority_action,
                    arguments.output,
                    getattr(arguments, "operator_authority", None),
                )
        except (OSError, ValueError, ConfigurationError, RecursionError) as failure:
            print(
                json.dumps(
                    {
                        "status": "OPERATOR_CONFIRMATION_REJECTED",
                        "reason": failure.reason
                        if isinstance(failure, OperationRejected)
                        else "operator_document_invalid",
                        "execution_authorized": False,
                    }
                )
            )
            return 1
        print(json.dumps(authority_result, sort_keys=True))
        return 0
    if arguments.command == "operation":
        from cadence_mcp_bridge import operator_operations as operations
        from cadence_mcp_bridge.runtime_context import load_runtime

        try:
            if arguments.operation_action in ("grant-schema", "request-schema"):
                operation_result = (
                    operations.GRANT_DOCUMENT.json_schema()
                    if arguments.operation_action == "grant-schema"
                    else operations.OperationRequest.model_json_schema()
                )
            else:
                contexts = load_runtime(arguments.settings.resolve())
                context = next(
                    (c for c in contexts if c.binding.context_id == arguments.context), None
                )
                if context is None:
                    raise operations.OperationRejected("unknown_context_id")
                if arguments.operation_action == "journal-status":
                    from cadence_mcp_bridge.analysis_store import AnalysisStore
                    from cadence_mcp_bridge.operator_lifecycle import OperatorLifecycle

                    record = OperatorLifecycle(
                        context, AnalysisStore(context.binding.analysis_journal)
                    ).read(arguments.operation_id, arguments.expected_plan_sha256)
                    operation_result = {
                        "status": "LOCAL_DURABLE_OPERATION_OBSERVED",
                        "operation_id": record.operation_id,
                        "plan_sha256": record.plan.plan_sha256,
                        "progress": record.progress.model_dump(mode="json"),
                        "event_count": record.event_count,
                        "observation_scope": "LOCAL_LAST_OBSERVATION_NOT_CURRENT_REMOTE_STATUS",
                        "remote_contact": False,
                        "execution_authorized": False,
                    }
                elif arguments.operation_action in (
                    "submit",
                    "reconcile",
                    "cancel-pending",
                    "result",
                ):
                    import asyncio

                    from cadence_mcp_bridge.authenticated_provider import operator_action

                    operation_result = asyncio.run(
                        operator_action(
                            context,
                            arguments.provider_binding,
                            arguments.expected_provider_sha256,
                            arguments.operation_action,
                            arguments.operation_id,
                            arguments.expected_plan_sha256,
                            getattr(arguments, "grant", None),
                            getattr(arguments, "expected_grant_sha256", None),
                            getattr(arguments, "request", None),
                        )
                    )
                elif arguments.operation_action == "plan":
                    operation_result = operations.inspect_plan(
                        context, arguments.grant, arguments.expected_grant_sha256, arguments.request
                    )
                else:
                    operation_result = operations.inspect_authority(
                        context, arguments.grant, arguments.expected_grant_sha256
                    )
        except (
            OSError,
            ValueError,
            ConfigurationError,
            InvalidInputError,
            RecursionError,
        ) as failure:
            print(
                json.dumps(
                    {
                        "status": "OPERATOR_OPERATION_REJECTED",
                        "reason": failure.reason
                        if isinstance(failure, operations.OperationRejected)
                        else "operator_document_invalid",
                        "execution_authorized": False,
                        "remote_contact": False,
                    }
                )
            )
            return 1
        print(json.dumps(operation_result, sort_keys=True))
        return 0
    if arguments.command == "domain":
        from cadence_mcp_bridge import domain_provisioning

        try:
            if arguments.domain_action in {"export-helper-bundle", "export-setup-helper-bundle"}:
                report = domain_provisioning.export(
                    arguments.output, arguments.domain_action == "export-setup-helper-bundle"
                )
            elif arguments.domain_action in {"stage-setup-helper", "stage-helper"}:
                report = domain_provisioning.stage_setup(
                    arguments.profile,
                    arguments.expected_helper_sha256,
                    arguments.domain_action == "stage-helper",
                )
            elif arguments.domain_action == "plan-fresh":
                report = domain_provisioning.prepare_fresh(
                    arguments.profile, arguments.output, arguments.expected_helper_sha256
                )
            elif arguments.domain_action == "apply-fresh":
                report = domain_provisioning.apply_fresh(
                    arguments.profile,
                    arguments.plan,
                    arguments.output,
                    arguments.expected_plan_sha256,
                    arguments.expected_helper_sha256,
                    arguments.operator_authority,
                )
            elif arguments.domain_action == "register-existing":
                report = domain_provisioning.setup_existing(
                    arguments.profile,
                    arguments.output,
                    arguments.expected_helper_sha256,
                    arguments.identity_manifest_sha256,
                    arguments.operator_authority,
                )
            elif arguments.domain_action in {
                "apply-existing",
                "seal-existing",
                "apply-result-limit-v6",
                "apply-result-limit-v7",
                "apply-result-limit-v8",
                "apply-result-limit-v9",
                "apply-result-limit-v10",
                "apply-result-limit-v11",
                "apply-result-limit-v12",
                "apply-result-limit-v13",
                "apply-result-limit-v14",
                "apply-result-limit-v15",
                "apply-result-limit-v16",
                "apply-result-limit-v17",
                "apply-result-limit-v18",
                "apply-result-limit-v19",
                "apply-result-limit-v20",
            }:
                report = domain_provisioning.apply_existing(
                    arguments.profile,
                    arguments.plan,
                    arguments.output,
                    arguments.expected_plan_sha256,
                    arguments.expected_helper_sha256,
                    arguments.operator_authority,
                    arguments.domain_action == "seal-existing",
                    arguments.domain_action == "apply-result-limit-v6",
                    result_limit_v7=arguments.domain_action == "apply-result-limit-v7",
                    result_limit_v8=arguments.domain_action == "apply-result-limit-v8",
                    result_limit_v9=arguments.domain_action == "apply-result-limit-v9",
                    result_limit_v10=arguments.domain_action == "apply-result-limit-v10",
                    result_limit_v11=arguments.domain_action == "apply-result-limit-v11",
                    result_limit_v12=arguments.domain_action == "apply-result-limit-v12",
                    result_limit_v13=arguments.domain_action == "apply-result-limit-v13",
                    result_limit_v14=arguments.domain_action == "apply-result-limit-v14",
                    result_limit_v15=arguments.domain_action == "apply-result-limit-v15",
                    result_limit_v16=arguments.domain_action == "apply-result-limit-v16",
                    result_limit_v17=arguments.domain_action == "apply-result-limit-v17",
                    result_limit_v18=arguments.domain_action == "apply-result-limit-v18",
                    result_limit_v19=arguments.domain_action == "apply-result-limit-v19",
                    result_limit_v20=arguments.domain_action == "apply-result-limit-v20",
                )
            else:
                report = domain_provisioning.prepare(
                    arguments.profile,
                    arguments.output,
                    arguments.expected_helper_sha256,
                    arguments.domain_action == "plan-legacy-seal",
                    arguments.domain_action == "plan-result-limit-v6",
                    result_limit_v7=arguments.domain_action == "plan-result-limit-v7",
                    result_limit_v8=arguments.domain_action == "plan-result-limit-v8",
                    result_limit_v9=arguments.domain_action == "plan-result-limit-v9",
                    result_limit_v10=arguments.domain_action == "plan-result-limit-v10",
                    result_limit_v11=arguments.domain_action == "plan-result-limit-v11",
                    result_limit_v12=arguments.domain_action == "plan-result-limit-v12",
                    result_limit_v13=arguments.domain_action == "plan-result-limit-v13",
                    result_limit_v14=arguments.domain_action == "plan-result-limit-v14",
                    result_limit_v15=arguments.domain_action == "plan-result-limit-v15",
                    result_limit_v16=arguments.domain_action == "plan-result-limit-v16",
                    result_limit_v17=arguments.domain_action == "plan-result-limit-v17",
                    result_limit_v18=arguments.domain_action == "plan-result-limit-v18",
                    result_limit_v19=arguments.domain_action == "plan-result-limit-v19",
                    result_limit_v20=arguments.domain_action == "plan-result-limit-v20",
                )
        except (OSError, ValueError) as failure:
            detail = {"action": "verify helper hashes, host, retained ledger and current lock"}
            if isinstance(failure, domain_provisioning.FreshPlanRejected):
                detail = {"reason": failure.reason, "action": failure.action}
            print(
                json.dumps(
                    {
                        "status": "OPERATOR_DOMAIN_SETUP_REJECTED",
                        "execution_authorized": False,
                        **detail,
                    }
                )
            )
            return 1
        print(json.dumps(report, sort_keys=True))
        return 0
    if arguments.command == "runner":
        from cadence_mcp_bridge import bootstrap

        try:
            if arguments.runner_action == "trust":
                report = bootstrap.diagnose_trust(arguments.profile, arguments.output)
            elif arguments.runner_action == "bundle":
                report = bootstrap.bundle(arguments.profile, arguments.output)
            elif arguments.runner_action == "export-installer":
                report = bootstrap.export_installer(arguments.output)
            elif arguments.runner_action == "repair-plan":
                report = bootstrap.prepare_repair(
                    arguments.profile, arguments.output, arguments.model_include
                )
            elif arguments.runner_action == "export-repair-helper":
                report = bootstrap.export_repair_helper(arguments.output)
            elif arguments.runner_action == "preflight":
                report = bootstrap.preflight(arguments.bundle, arguments.expected_plan_sha256)
            elif arguments.runner_action == "install":
                report = bootstrap.install(
                    arguments.bundle, arguments.target, arguments.expected_plan_sha256
                )
            else:
                report = bootstrap.verify(arguments.target, arguments.expected_plan_sha256)
        except (OSError, ValueError) as failure:
            print(
                json.dumps(
                    {
                        "status": "RUNNER_INSTALL_REJECTED",
                        "reason": failure.reason
                        if isinstance(failure, EnvironmentRejected)
                        else "runner_setup_invalid",
                        "execution_authorized": False,
                        "action": (
                            "administrator must verify executable and dependency trust; "
                            "no permission bypass"
                        )
                        if isinstance(failure, EnvironmentRejected)
                        and failure.reason == "executable_permissions"
                        else "verify reviewed hash, owner, paths and retained partial install",
                    }
                )
            )
            return 1
        print(json.dumps(report, sort_keys=True))
        return 0
    if arguments.command == "runtime":
        from cadence_mcp_bridge.runtime_context import (
            RuntimeRejected,
            RuntimeSettings,
            runtime_observation,
            select_context,
        )

        try:
            if arguments.runtime_action == "schema":
                observation = RuntimeSettings.model_json_schema()
            else:
                config = BridgeConfig(
                    **{
                        k: f.default
                        for k, f in BridgeConfig.model_fields.items()
                        if k not in ("runtime_mode", "runtime_settings_path", "runtime_context_id")
                    },
                    runtime_mode="operator",
                    runtime_settings_path=arguments.settings,
                    runtime_context_id=arguments.context,
                )
                if arguments.runtime_action == "resolve":
                    context = select_context(config)
                    if context is None:
                        raise RuntimeRejected("setup_required")
                    context.resolve(arguments.design_id)
                    observation = context.observation()
                else:
                    observation = runtime_observation(config)
        except (OSError, ValueError, ConfigurationError, InvalidInputError) as failure:
            print(
                json.dumps(
                    {
                        "status": "BLOCKED",
                        "execution_authorized": False,
                        "remote_contact": False,
                        "reason": failure.reason
                        if isinstance(failure, RuntimeRejected)
                        else "runtime_invalid",
                    }
                )
            )
            return 1
        print(json.dumps(observation, sort_keys=True))
        return 0
    if arguments.command in ("verify", "client-config"):
        try:
            paths = (arguments.profile, arguments.design_registry, arguments.pdk_registry)
            if arguments.command == "verify":
                onboarding_result = verify_contracts(
                    *paths, remote_preflight=arguments.remote_preflight
                )
            else:
                onboarding_result = export_client_config(
                    *paths,
                    arguments.journal,
                    arguments.output,
                    format=arguments.format,
                    sweep_journal=arguments.sweep_journal,
                    runtime_settings=arguments.runtime_settings,
                    context_id=arguments.context,
                )
        except (
            OSError,
            ConfigurationError,
            ValueError,
            RecursionError,
            TimeoutError,
            subprocess.SubprocessError,
        ) as failure:
            print(
                json.dumps(
                    {
                        "status": "blocked",
                        "execution_authorized": False,
                        "reason": failure.reason
                        if isinstance(failure, (OnboardingRejected, EnvironmentRejected))
                        else "onboarding_operation_failed",
                    }
                )
            )
            return 1
        print(json.dumps(onboarding_result, sort_keys=True))
        return 0
    if arguments.command == "pdk":
        try:
            if arguments.pdk_action == "schema":
                pdk_result = PdkRegistry.model_json_schema()
            elif arguments.pdk_action == "register":
                pdk_result = register_pdk_adapters(arguments.registry, arguments.output)
            else:
                registry_pdks, _ = load_pdk_registry(arguments.registry)
                pdk_result = {
                    "status": "valid_description",
                    "adapter_count": len(registry_pdks.adapters),
                    "execution_authorized": False,
                }
        except (OSError, ValueError):
            print(json.dumps({"status": "blocked", "reason": "pdk_registry_invalid"}))
            return 1
        print(json.dumps(pdk_result, sort_keys=True))
        return 0
    if arguments.command == "doctor":
        config_valid = True
        try:
            config_valid = configured_registries_valid(BridgeConfig())
        except ValueError:
            config_valid = False
        print(
            json.dumps(
                {
                    "python": platform.python_version(),
                    "host_os": {"win32": "Windows", "linux": "Linux", "darwin": "Darwin"}.get(
                        sys.platform, "unknown"
                    ),
                    "ssh_available": shutil.which("ssh.exe") is not None,
                    "legacy_config_valid": config_valid,
                    "configured_registries_valid": config_valid,
                    "remote_contact": False,
                    "execution_authorized": False,
                }
            )
        )
        return 0 if config_valid and shutil.which("ssh.exe") is not None else 1
    if arguments.command == "environment":
        try:
            action = arguments.environment_action
            if action == "schema":
                result = EnvironmentProfile.model_json_schema()
            elif action == "validate":
                profile, _ = load_environment(arguments.profile)
                result = {
                    "environment_id": profile.environment_id,
                    "status": "valid_description",
                    "execution_authorized": False,
                }
            elif action == "prepare":
                result = prepare_environment(arguments.profile, arguments.output)
            else:
                result = qualify_environment(arguments.profile)
        except (OSError, ValueError, TimeoutError, subprocess.SubprocessError) as failure:
            # Validation/transport messages may contain private operator configuration.
            print(
                json.dumps(
                    {
                        "status": "blocked",
                        "reason": failure.reason
                        if isinstance(failure, EnvironmentRejected)
                        else profile_path_reason(failure) or "environment_contract_or_probe_failed",
                        "execution_authorized": False,
                    }
                )
            )
            return 1
        print(json.dumps(result, sort_keys=True))
        return 0
    if arguments.command == "design":
        try:
            if arguments.design_action == "schema":
                from cadence_mcp_bridge.analog_registry import DesignAnalogRegistry
                from cadence_mcp_bridge.measurement_bindings import DesignPowerSpecificationRegistry
                from cadence_mcp_bridge.specification_registry import DesignSpecificationRegistry
                from cadence_mcp_bridge.sweep_registry import DesignSweepRegistry

                registry_models: dict[int, type[RegistryBase]] = {
                    1: DesignRegistry,
                    2: DesignContractRegistry,
                    3: DesignAnalysisRegistry,
                    4: DesignMeasurementRegistry,
                    5: DesignSweepRegistry,
                    6: DesignAnalogRegistry,
                    7: DesignSpecificationRegistry,
                    8: DesignPowerSpecificationRegistry,
                }
                design_result = registry_models[arguments.schema_version].model_json_schema()
            elif arguments.design_action == "register":
                design_result = register_designs(arguments.registry, arguments.output)
            else:
                registry, _ = load_design_registry(arguments.registry)
                design_result = {
                    "status": "valid_description",
                    "design_count": len(registry.designs),
                    "execution_authorized": False,
                }
        except (OSError, ValueError):
            print(json.dumps({"status": "blocked", "reason": "design_registry_invalid"}))
            return 1
        print(json.dumps(design_result, sort_keys=True))
        return 0
    if arguments.command == "config-check":
        try:
            config = BridgeConfig()
            if config.runtime_mode == "operator":
                from cadence_mcp_bridge.runtime_context import runtime_observation

                print(json.dumps(runtime_observation(config), sort_keys=True))
                return 0
        except (ValueError, ConfigurationError):
            print("configuration: invalid operator runtime")
            return 1
        if config.pdk_registry_path is not None:
            try:
                load_pdk_registry(config.pdk_registry_path)
            except ValueError:
                print("configuration: invalid PDK registry")
                return 1
        if config.design_registry_path is not None:
            try:
                load_design_registry(config.design_registry_path)
            except ValueError:
                print("configuration: invalid design registry")
                return 1
        print("configuration: valid")
        return 0

    retained_amp_comparison = getattr(arguments, "retained_amp_comparison", None)
    retained_amp_pm0 = getattr(arguments, "retained_amp_pm0", None)
    fixed_amp_pm0 = getattr(arguments, "fixed_amp_pm0", False)
    retained_device_op = getattr(arguments, "retained_device_op", False)
    fixed_research = getattr(arguments, "fixed_research_analysis", None)
    registered_generation = getattr(arguments, "registered_research_generation", None)
    layout_v2 = getattr(arguments, "layout_v2", False)
    registered_mos_edit = getattr(arguments, "registered_mos_edit", False)
    if not (
        retained_amp_comparison or retained_amp_pm0 or fixed_amp_pm0 or retained_device_op
        or fixed_research or registered_generation or registered_mos_edit or layout_v2
    ):
        run_stdio_server(operator_mode=arguments.command in (None, "serve-operator"))
    else:
        try:
            run_stdio_server(
                operator_mode=True,
                registered_mos_edit=registered_mos_edit,
                **({"layout_v2": True} if layout_v2 else {}),
                fixed_amp_pm0=fixed_amp_pm0,
                retained_device_op=retained_device_op,
                fixed_research_analysis=(
                    (Path(fixed_research[0]), fixed_research[1]) if fixed_research else None
                ),
                registered_research_generation=(
                    (Path(registered_generation[0]), registered_generation[1])
                    if registered_generation else None
                ),
                retained_amp_comparison=(
                    (Path(retained_amp_comparison[0]), retained_amp_comparison[1])
                    if retained_amp_comparison else None
                ),
                retained_amp_pm0=(
                    (Path(retained_amp_pm0[0]), retained_amp_pm0[1]) if retained_amp_pm0 else None
                ),
            )
        except ConfigurationError:
            print("configuration: invalid operator runtime or retained AMP setup", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
