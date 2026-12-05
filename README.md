# Cadence MCP Bridge

A Windows-side [Model Context Protocol](https://modelcontextprotocol.io) server that lets an
AI agent (tested with the Codex app) run **bounded, auditable Cadence simulations** on your own
CentOS/Cadence/PDK virtual machine.

You register your own schematic and saved ADE state once. The agent can then plan, submit and
query DC/AC/TRAN analyses and 1D sweeps through typed MCP tools, without a shell, SKILL, OCEAN or
netlist interface. Every job has a stable ID, a resource ledger and verified provenance, so a
lost response or app restart never runs the same work twice.

| Build | Status | Start here |
| --- | --- | --- |
| **2.1.0** | Published [release](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.1.0) at `36f7583`. Use this version. | [Installation](docs/releases/2.1.0/INSTALL.md) · [Release notes](docs/releases/2.1.0/RELEASE_NOTES.md) · [Qualification limits](docs/releases/2.1.0/QUALIFICATION.md) |
| **2.2.0.dev0** | Development on `main`. Experimental features, each with its own evidence. | [Research guide](docs/examples/research/README.md) · [Candidate workflow](docs/EXPLICIT_CANDIDATES_01.md) |
| Guided Windows EXE | Development only. | Use the manual installation below. |

## What it does

- **Register your circuit.** Your schematic, ADE L state, PDK models and result signals are
  recorded with hashes. A common execution template serves any supported circuit, with no
  circuit-specific patch or extractor.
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

## What is new on `main` (2.2.0.dev0)

These are development results. They are not in the published 2.1.0 files.

- **Device width edit.** A verified PM0 width change on one owned AMP copy (20 µm → 120 nm,
  L = 1 µm), with Cadence save, independent reopen and netlist checks
  ([PR #174](https://github.com/Phjrab/cadence-mcp-bridge/pull/174)). General W/L editing and
  performance measurement on that copy are not covered.
- **Retained DC and device operating points.** The registered AMP and inverter results can be
  read back through MCP without new execution authority
  ([PR #175](https://github.com/Phjrab/cadence-mcp-bridge/pull/175)).
- **Owned layout editing (MVP).** Inspect, fork, plan, apply, diff and same-ID replay for an
  owned layout revision through MCP and CLI. One operator-registered batch of eight
  `connect_terminal` edits has been verified on the VM. DRC, LVS and PEX are not available yet.
  See [layout MCP and CLI](docs/LAYOUT_MCP_CLI.md).

## Supported environment

| Part | Observed and supported |
| --- | --- |
| Host | Windows, Python 3.12.10 (package accepts 3.12–3.13; 3.13 is not qualified) |
| VM | Professor-provided CentOS 6.5 / i686 / Python 2.6.6 in personal VMware |
| Cadence | Virtuoso IC6.1.5.500.15, Spectre 12.1.0.347.isr3, ordinary OCEAN execution |
| Client | Codex app (qualified with 2.0.0). See [client compatibility](docs/CLIENT_COMPATIBILITY_V1.md) for others |

Preflight checks your actual installation instead of assuming these values. Each operator
supplies their own SSH alias and host key, ordinary guest account, workspace,
library/cell/view/ADE state, registries, journals, result paths and approved resource limits.
Other host operating systems, Cadence versions, PDKs and cloud or multi-user setups are
untested. No VM, Cadence executable, PDK, license or proprietary circuit is bundled; your own
software entitlement is required.

## Install 2.1.0

Have Python 3.12 ready and enable the Windows OpenSSH Client. Download the wheel, the locked
runtime file and `SHA256SUMS` from the same release, and compare every file's hash before
installing.

```powershell
Get-FileHash -Algorithm SHA256 .\cadence_mcp_bridge-2.1.0-py3-none-any.whl
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r locked-runtime-2.1.0.txt
.\.venv\Scripts\python.exe -m pip install --no-deps .\cadence_mcp_bridge-2.1.0-py3-none-any.whl
.\.venv\Scripts\python.exe -m cadence_mcp_bridge --version
.\.venv\Scripts\python.exe -m cadence_mcp_bridge doctor
.\.venv\Scripts\python.exe -m cadence_mcp_bridge operator-starter --output .\my-operator-setup
```

The starter export contains the complete setup guide and fictional environment, design and PDK
templates. It needs no developer checkout, private journal or past job. Keep your settings and
journals outside the package. Import, `doctor` and MCP startup do not initialize accounting,
repair permissions or run EDA tools.

## First setup

Follow `my-operator-setup/README.md` in order. Every command has `--help` and closed JSON
schemas.

1. **Plan.** Run `operator-setup guide --mode fresh` for a new installation, or
   `--mode existing` to keep an existing resource domain. The guide is local only.
2. **Describe your setup.** Register your environment, design and PDK, then run `check`,
   `export-runtime` and `check --settings RUNTIME --context ID`. Set job and result roots to
   `<managed_root>/native-mcp-v1-jobs`. Never import another operator's credentials, UUIDs,
   policy, grant or journal.
3. **Check the VM.** Run the read-only environment and trust checks. If a correction is needed,
   export the fixed repair helper and its exact plan; the VM owner applies only the necessary
   metadata changes through normal administrator access, and you recheck as the ordinary
   account.
4. **Choose the history.** Either initialize a genuinely new domain or register the existing
   one. Keep the actual counter, shared lock, identity, history and results; a different host
   journal cannot reset remote consumption.
5. **Register a circuit.** Use `native-registration observe` and `assemble` on your source
   schematic and saved ADE L state, with protected source/model baselines and registered result
   signals. The collector is read-only; execution uses owned work copies.
6. **Activate.** Export and stage the immutable native bundle, confirm a bounded operator grant,
   activate, run preflight and bind the exact hashes to your context. A valid configuration or
   plan alone does not authorize execution.
7. **Connect the client.** Run `operator-setup export-client` and add its `serve-operator`
   fragment to your MCP client. Exports never overwrite an existing file or create journals.

See the [step-by-step setup guide](docs/POST_01_OPERATOR_SETUP.md) for required inputs,
retained state and error recovery, and the [Codex setup](docs/CODEX_DESKTOP.md) for the client
side.

## Run, query and repeat

1. `operation plan` → review the registered analysis and its inputs.
2. `operation submit` with that plan hash and one UUID you choose.
3. `operation status` and `operation result` until the job finishes.

The MCP equivalents are `cadence_plan_operation`, `cadence_submit_operation`,
`cadence_operation_status` and `cadence_operation_result`. They accept registered logical
inputs only. `native-sweep` runs registered bounded 1D points under the same ledger.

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
| `physical-assess` and physical metadata collection | Assess typed physical metadata; collect it only with a separate finite authorization | File presence does not prove a layout/DRC/LVS/PEX backend. [Status](docs/M2_PHYSICAL_METADATA_01_STATUS.md) · [Runbook](docs/M2_PHYSICAL_READINESS_01.md) · [Recovery](docs/PHYSICAL_METADATA_RECOVERY_OPERATOR_V1.md) |

None of these tools runs automatically on import, `doctor`, reporting or same-ID retry.

## Update, rollback and legacy clients

Since 2.0.0, a bare launch without settings returns `SETUP_REQUIRED` and never contacts a
developer VM. New operators use `serve-operator` with their own context. To keep the historical
fixed-circuit behavior, select `serve` explicitly:

```toml
args = ["-m", "cadence_mcp_bridge", "serve"]
```

Host package updates and native runtime activation are separate, integrity-checked steps.
Keep old wheels, client settings, native bundles, grants and external journals when you
upgrade; uninstalling keeps every journal and remote result, ledger and history. See the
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
- General transistor W/L, finger and multiplicity editing, multidimensional search and
  automatic candidates are not supplied.
- Layout generation, DRC, LVS and PEX backends are not supplied.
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

## Development and license

Hosted Windows and Linux CI uses synthetic data and locked dependencies for lint, type,
security, contract, package and installation checks. It has no Cadence, PDK or license access;
actual VM and app evidence is recorded separately. See [contribution guidance](CONTRIBUTING.md).

Apache-2.0 covers the original bridge code within its licensing rights. Dependencies, Cadence,
the PDK and MCP clients keep their own terms. Imported planning material is marked
LEGAL_REVIEW_REQUIRED and excluded from curated packages and new Git archives; see
[third-party scope](THIRD_PARTY_NOTICES.md) and the
[archive boundary](docs/AGENT_PLAN_EXPORT_BOUNDARY_V1.md).

Every release needs its own exact commit, files, hashes and final owner approval before a tag
or upload. PyPI, MCPB and marketplace publication are separate decisions.
