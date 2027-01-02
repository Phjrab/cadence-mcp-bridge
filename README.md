# Cadence MCP Bridge

A Windows-side [Model Context Protocol](https://modelcontextprotocol.io) server that lets an
AI agent (tested with the Codex app) run **bounded, auditable Cadence simulations** on your own
CentOS/Cadence/PDK virtual machine.

Register a schematic, its saved ADE state and the supported analyses and result signals. With
an active finite grant, the client can plan and submit the registered operations and query
their results. Run IDs, plan hashes, receipts and resource accounting let the operator recover
the status of a submitted job after a lost response.

| Build | Status | Start here |
| --- | --- | --- |
| **2.4.0** | Unreleased candidate for review. | [Isolated installation and rollback](docs/releases/2.4.0/INSTALL.md) · [Release notes](docs/releases/2.4.0/RELEASE_NOTES.md) · [Qualification limits](docs/releases/2.4.0/QUALIFICATION.md) |
| **2.3.0** | [Release assets and checksums](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.3.0). See the qualification record for tested environments. | [Installation and rollback](docs/releases/2.3.0/INSTALL.md) · [Changelog](CHANGELOG.md) · [Release notes](docs/releases/2.3.0/RELEASE_NOTES.md) · [Qualification limits](docs/releases/2.3.0/QUALIFICATION.md) |
| **2.2.0** | Published [release](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.2.0). Use its own assets. | [Install and roll back](docs/releases/2.2.0/INSTALL.md) · [Release notes](docs/releases/2.2.0/RELEASE_NOTES.md) · [Qualification limits](docs/releases/2.2.0/QUALIFICATION.md) |
| **2.1.0** | Published [release](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.1.0) at `36f7583`. Install the release assets for this version. | [Installation](docs/releases/2.1.0/INSTALL.md) · [Release notes](docs/releases/2.1.0/RELEASE_NOTES.md) · [Qualification limits](docs/releases/2.1.0/QUALIFICATION.md) |
| Guided Windows EXE | Development only. | Use the manual installation below. |

## Planning in 2.4.0 (unreleased)

Read the [design rules and migration notes](docs/DESIGN_DEFAULTS.md) before
preparing a new schematic or drawing. The installed MCP server exposes
`cadence://rules/schematic`, `cadence://rules/layout` and `cadence://rules/power-ground`.
Existing registrations retain their original operation identities.

## What it does

- **Register your circuit.** Your schematic, ADE L state, PDK models and result signals are
  recorded with hashes. Each execution route requires the corresponding registration,
  supported analysis and result reader.
- **Run bounded analyses.** DC operating point, AC on typed frequency grids, TRAN with typed
  stop/max-step settings, and bounded 1D sweeps. All of them run on owned work copies. Your
  original OA/ADE and PDK files are not modified.
- **Read results with provenance.** DC voltages and signed power, registered AC transfer samples
  and TRAN summaries carry their run ID, input hashes and units. Specifications need explicit
  targets: a missing target gives `NOT_EVALUATED`, and mismatched conditions cannot become
  `PASS`.
- **Retry safely.** Retrying the same UUID and plan returns the retained result instead of
  dispatching again. Failed or unknown attempts stay recorded and charged.
- **Stay within limits.** Spectre runs, result storage, disk floors and per-job limits are
  enforced by a ledger on the VM. Installing or updating the package never resets or enlarges
  them.

There is no unlimited search, automatic optimization, generic shell, SSH command tool,
unrestricted OA/PSF access or license bypass.

## What changes in 2.3.0

- **Operator setup.** Bind a workspace and design library locally. Check the
  provider and grant against the registered runtime manifest before starting
  the client. See [setup and migration](docs/INSTALL.md) and the
  [issue #214 setup notes](docs/INSTALL.md#setup-checks-for-issue-214).
- **Experimental layout tools are off by default.** A separate personal VM
  process with an approved site adapter can preview a registered plan, draw a
  fresh copy, reopen it independently and run DRC and LVS. Supported reports
  identify violation types and locations or name connectivity mismatches.
  A person or agent reviews the findings, decides how to revise the plan and
  submits the complete plan for a new copy. The ordinary server does not
  expose these tools. See [opt-in and limits](docs/PERSONAL_VM.md),
  [drawing plans](docs/EXPERIMENTAL_DRAWING_PLAN.md) and the
  [synthetic adapter](examples/personal_vm/README.md).
- **Verification.** A saved layout still needs DRC and LVS, both repeated on
  the same revision, and all mandatory placement checks. See the
  [qualification record](docs/releases/2.3.0/QUALIFICATION.md) for the
  checks run with a site adapter and the limits of that evidence.

## Workflows carried forward from 2.2.0

- **Versioned storage reports.** Existing clients keep the 2.1.0 declaration for
  `cadence_storage_summary`. Use `cadence_storage_summary_v2` for extended policy limits.
  Both are read-only.
- **Registered device edits and analysis.** Apply an approved MOS change to an owned schematic
  revision, then check the independently reopened design and netlist. An analysis of that saved
  revision needs its own registered case. The research guide covers the setup, reads of retained
  DC and device operating points, and how to resume a recorded operation.
  [Research workflows](docs/examples/research/README.md)
- **Declared schematics.** Describe the circuit, testbench, sources and units in a typed case.
  Validate it locally, then use operator registration and a finite grant for the approved native
  generation or solve. [Schematic workflow](docs/generic-schematic-workflow.md)
- **Retained measurements.** Read frequency crossings from eligible registered AC results, or
  re-read a completed transient study using its original capture and receipt. Nonperiodic
  samples require the explicit acquisition path; the guide describes the supported sample
  representation and the journal used on reconnect. [Research guide](docs/examples/research/README.md)
  · [Transient workflow](docs/paper-transient-workflow.md)
- **Prelayout candidate workflow.** A site operator can bind an owned design and its approved
  analyses to a candidate manifest. The journal records each step so the operator can resume
  that candidate and inspect its retained results. [Prelayout workflow](docs/prelayout-workflow.md)
- **Owned layout edits.** Inspect and fork a layout revision, plan and apply a registered edit,
  then compare revisions or replay the same operation ID. The acceptance record identifies the
  verified connection edits and the scope of the check.
  [Layout MCP and CLI](docs/LAYOUT_MCP_CLI.md) · [Acceptance record](docs/LAYOUT_EDIT_ACCEPTANCE.md)

## Previously observed environment

| Part | Observed and supported |
| --- | --- |
| Host | Windows, Python 3.12.10 (package accepts 3.12–3.13; 3.13 is not qualified) |
| VM | Qualified site configuration: CentOS 6.5 / i686 / Python 2.6.6 on VMware |
| Cadence | Virtuoso IC6.1.5.500.15, Spectre 12.1.0.347.isr3, ordinary OCEAN execution |
| Client | Codex app (qualified with 2.0.0). See [client compatibility](docs/CLIENT_COMPATIBILITY_V1.md) for others |

Preflight checks your actual installation instead of assuming these values. Each operator
supplies their own SSH alias and host key, ordinary guest account, workspace,
library/cell/view/ADE state, registries, journals, result paths and approved resource limits.
Other host operating systems, Cadence versions, PDKs and cloud or multi-user setups are
untested. No VM, Cadence executable, PDK, license or proprietary circuit is bundled; your own
software entitlement is required.

## Install on Windows

Use Python 3.12 and the Windows OpenSSH Client. Download the
[2.3.0 release assets](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.3.0)
and follow the [manifest and installation steps](docs/releases/2.3.0/INSTALL.md).
Verify the manifest digest and all eight entries before installing in a
separate environment. Keep your previous interpreter, matching wheel,
dependency lock, settings and journals available for rollback.

The starter export contains a setup guide and fictional environment, design and PDK
templates. It needs no developer checkout, private journal or past job. Keep your settings and
journals outside the package. Import, `doctor` and MCP startup do not initialize accounting,
repair permissions or run EDA tools.

## First setup

For 2.3.0, see [workspace and library setup](docs/INSTALL.md)
for `<VM_WORK_ROOT>` and `<DESIGN_LIBRARY>`, including how to migrate an
existing configuration while preserving its journals.

From the selected environment, run
`python -m cadence_mcp_bridge operator-starter --output my-operator-setup` once.
Follow `my-operator-setup/README.md` in order. Run the relevant subcommand with `--help`
for its required inputs. The exported templates contain fictional values.

1. **Plan.** Run `operator-setup guide --mode fresh` for a new installation, or
   `--mode existing` to keep an existing resource domain. The guide is local only.
2. **Describe your setup.** Register your environment, design and PDK, then run `check`,
   `export-runtime` and `check --settings RUNTIME --context ID`. Set job and result roots to
   `<managed_root>/native-mcp-v1-jobs`. Never import another operator's credentials, UUIDs,
   policy, grant or journal.
3. **Check prerequisites.** Review free space and run read-only `runner trust`. Set
   `managed_root` to `<workspace_root>/.cadence_mcp`, disjoint from `protected_roots`.
   Leave it absent for fresh planning. Defer permission changes and installed preflight.
4. **Establish the domain before repair.** For a verified empty installation, run
   `domain plan-fresh` and obtain explicit approval for `domain apply-fresh`. This creates
   `<managed_root>/run.lock`. For an existing domain preserve its actual lock, counter,
   identity, journals and results. Only then apply any owner-approved exact repair plan
   with the fixed helper and recheck trust as the ordinary account.
5. **Register a circuit.** Use `native-registration observe` and `assemble` on your source
   schematic and saved ADE L state, with protected source/model baselines and registered result
   signals. The collector is read-only; execution uses owned work copies.
6. **Activate.** Export and stage the immutable native bundle, confirm a bounded operator grant,
   activate and run preflight. For native bindings use the native bundle's `manifest_sha256`
   for both `--runner-sha256` and the grant's `runner_sha256`. Check the new settings locally.
7. **Connect the client.** Run `operator-setup export-client` and add its `serve-operator`
   fragment to your MCP client. Restart the server connection or relaunch the client if it
   keeps the old process. Exports never overwrite an existing file or create journals.

See the [step-by-step setup guide](docs/POST_01_OPERATOR_SETUP.md) for required inputs,
retained state and error recovery, and the [Codex setup](docs/CODEX_DESKTOP.md) for the client
side.

## Run, query and repeat

The CLI steps below identify subcommands. Use their `--help` output and the registered inputs
from the operator guide when constructing a request.

1. `operation plan` prepares the registered analysis and its inputs for review.
2. `operation submit` submits the plan hash with a caller-chosen UUID.
3. `operation journal-status` reads the local record. Use `operation reconcile` to reconcile
   the submitted job, and `operation result` to retrieve its retained result.

After native operations are bound to the operator context, the server exposes
`cadence_plan_operation`, `cadence_submit_operation`, `cadence_operation_status` and
`cadence_operation_result`. They accept registered logical inputs only. `native-sweep` runs registered bounded 1D points under the same ledger.

After a lost response or restart, query and retry with the **same UUID and plan**. Do not mint
a new ID, delete journals or reset accounting to hide uncertainty.

## Other operator tools

| Tool | Purpose | Notes |
| --- | --- | --- |
| `operator-features`, `cadence://feature-guidance` | Shows which features are available, blocked or synthetic, and why | Not permission to execute. [Details](docs/POST_02_FEATURE_GUIDANCE.md) |
| `operator-results` | Browse retained jobs, capture a verified result, then `find`, `show` and `compare` offline | Runs no simulation. `compare` needs identical complete conditions. [Details](docs/POST_03_RESULT_REPORTS.md) |
| `operator-analog` | Experimental readers for sampled bandwidth, input nulling, step averages and an ideal loop margin | Not general performance guarantees. [Qualification](docs/releases/2.1.0/QUALIFICATION.md) |
| `operator-recovery` | Explicit extraction-only recovery that keeps the original failure | Qualified only on one registered inverter DC route |
| `operator-design` | Local immutable design revisions with a bounded CMOS inverter plan | Local only, synthetic values. [Foundation](docs/M2_FOUNDATION_01.md) · [Owned inverter result](docs/M2_OWNED_INVERTER_01.md) |
| `operator-design physical-assess` and physical metadata collection | Assess typed physical metadata; collect it only with a separate finite authorization | File presence does not prove a layout/DRC/LVS/PEX backend. [Status](docs/M2_PHYSICAL_METADATA_01_STATUS.md) · [Runbook](docs/M2_PHYSICAL_READINESS_01.md) · [Recovery](docs/PHYSICAL_METADATA_RECOVERY_OPERATOR_V1.md) |

None of these tools runs automatically on import, `doctor`, reporting or same-ID retry.

## Update, rollback and legacy clients

A bare launch starts the default stdio MCP server. A client can initialize it and list its
tools before configuration. A call requiring an operator context returns `SETUP_REQUIRED`
until you supply one. New operators use `serve-operator` with their own context. Existing
clients can select the historical fixed-circuit mode explicitly:

```toml
args = ["-m", "cadence_mcp_bridge", "serve"]
```

Host package updates and native runtime activation are separate, integrity-checked steps.
Keep old wheels, client settings, native bundles, grants and external journals when you
upgrade; uninstalling keeps every journal and remote result, ledger and history. See the
[2.3.0 rollback guide](docs/releases/2.3.0/INSTALL.md#rollback), the
[2.2.0 guide](docs/releases/2.2.0/INSTALL.md), the
[2.1.0 upgrade and rollback guide](docs/releases/2.1.0/INSTALL.md) and the
[2.0.0 recovery notes](docs/generic_release/INSTALL_DRAFT_2_0_0.md).

## Troubleshooting

| Message | What to do |
| --- | --- |
| `SETUP_REQUIRED` | Export the starter and configure your own context. |
| `executable_permissions` | Keep the read-only plan; have the VM owner apply the exact authorized repair, then recheck. |
| `authority_inactive` | Check the loaded grant, its expiry and confirmation. Spent scope stays spent. |
| Busy, lock or recovery rejection | Find the live owner; keep evidence and unrelated jobs. |
| Budget or disk rejection | Read consumption and the job's requirements. Failures stay charged; keep disk checks on. |
| Input or extraction failure | Keep the UUID and artifacts; check the registration and reader bindings. |

## Limits

- Cancellation works only for pending jobs; running simulators are not terminated.
- Device changes on `main` are limited to the registered editable fields and the owned copy.
  General transistor editing and unconstrained multidimensional search remain outside that scope.
- **2.3.0 does not support** automatic DRC/LVS repair (including shorts,
  via errors, opens and spacing violations), wire current-capacity verification,
  parasitic extraction (PEX) or post-layout simulation. The package supplies
  no site backend or process data.
- General phase margin, offset, slew, arbitrary PVT, other PDKs and cloud or multi-user EDA are
  not claimed.
- Claude app use is not qualified. A read-only check in the Claude Desktop Code tab is recorded
  in [client compatibility](docs/CLIENT_COMPATIBILITY_V1.md).
- MCP, SSH, Cadence and extraction run without root. No public `sudo`, `chmod` or `chown` is
  exposed.

## Documentation

| Topic | Document |
| --- | --- |
| Architecture and client boundary | [ARCHITECTURE](docs/ARCHITECTURE.md) |
| Security model | [SECURITY](SECURITY.md) |
| Client compatibility | [CLIENT_COMPATIBILITY_V1](docs/CLIENT_COMPATIBILITY_V1.md) |
| Physical capability observations | [M2_PHYSICAL_OBSERVATIONS](docs/M2_PHYSICAL_OBSERVATIONS.md) |
| Earlier 2.0.0 acceptance record | [GENERIC_ACCEPTANCE_CURRENT](docs/generic_release/GENERIC_ACCEPTANCE_CURRENT.json) |

## Repository and development

| Directory | Contents |
| --- | --- |
| `src/cadence_mcp_bridge/` | Windows host package, CLI and MCP server |
| `remote/` | Guest-side helpers and runtime files |
| `scripts/` | Build, verification and release checks |
| `tests/` | Synthetic tests and separately configured integration checks |
| `docs/` | Operator guides, contracts, qualification and release records |

From a checkout of `main`, use the repository lockfile to install the development version and
inspect a local command:

```sh
uv sync --locked --all-groups --python 3.12.10
uv run --no-sync python -m cadence_mcp_bridge --version
uv run --no-sync python -m cadence_mcp_bridge schematic validate --help
```

`main` is the default branch. Submit changes from a task branch through a pull request. Hosted
Windows and Linux CI exercises synthetic inputs, packaging and installation. Live Cadence and
client qualification are recorded separately. [Contribution guide](CONTRIBUTING.md)

## License and distribution

Apache-2.0 covers the original bridge code within its licensing rights. Dependencies, Cadence,
the PDK and MCP clients keep their own terms. Imported planning material is marked
LEGAL_REVIEW_REQUIRED and excluded from curated packages and new Git archives; see
[third-party scope](THIRD_PARTY_NOTICES.md) and the
[archive boundary](docs/AGENT_PLAN_EXPORT_BOUNDARY_V1.md).

Every release needs its own exact commit, files, hashes and final owner approval before a tag
or upload. PyPI, MCPB and marketplace publication are separate decisions.
