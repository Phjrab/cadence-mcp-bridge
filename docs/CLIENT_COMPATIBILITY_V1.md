# CLIENT-COMPAT-01: MCP clients, protocol and qualification

## Actual Claude Code CLI qualification, 2026-12-16

Claude Code CLI 2.1.347 (Windows, native install) was registered with
`claude mcp add -s local`, copying the command, arguments and all 15
environment variables of the existing Codex `cadence-mcp-bridge` entry
(bridge 1.0.0, `serve`). The stored entry equals the Codex entry field by field.
It lives only in the operator's local Claude config for that checkout; no
`.mcp.json`, project scope, Claude Desktop registration, remote MCP or HTTP
exposure was created. The same analysis/sweep journals were used; no journal or
ledger was created, moved or reset. Codex was closed during the run.
See [run report](validation/claude-code-cli/20261216T0337Z/REPORT.md).

Verified in this scope:

- local registration, `claude mcp list` / `get` Connected, tool calls from both
  headless (`claude -p`) and interactive sessions;
  re-running the same add is refused (`already exists`), so no duplicate
- all 85 server tool names visible unchanged; the 26 Codex read names are a
  subset; no schema rejected (including `$ref`/`anyOf` in `cadence_submit_profile`)
- read calls: runtime v2, health, design list/describe/PDK status, analysis and
  measurement lists, measurement and specification catalogs, and status of the two
  existing amplifier Sweeps; byte-equal results after a new CLI/server process
- permissions: the 26 Codex read names in `permissions.allow`, 17 submit/prepare/
  cancel/execute names in `permissions.ask`; headless calls to ask-listed tools
  are denied even with `--allowedTools`, and the interactive confirmation prompt
  appears for `cadence_submit_profile`
- one approved new execution of `fixture-rc-transient`/`nominal` with its reviewed
  default variables: submit, status, result (succeeded, exit 0, 6 artifacts),
  same-ID status/result re-request and re-query after a new CLI process, all
  byte-equal; no additional job from re-reads

Observed differences from Codex: Claude Code has no per-server tool filter, so
all 85 tools are exposed (Codex: 26); MCP tools load on demand through tool
search; the startup limit is 30 s (Codex 20 s) and the tool-call limit defaults
to about 28 h (Codex 180 s). Bridge calls stay bounded by the 120 s SSH operation
limit and the submit/status/result pattern; setting `MCP_TOOL_TIMEOUT=180000`
matches Codex.

Not verified: existing Sweep result payloads and `cadence_storage_summary`. Both
return `remote_failure` identically from Claude Code and from a direct MCP SDK
stdio client (same response hashes), so this is server/VM state, not a
client difference; Codex read both successfully on 2026-10-07. Also not verified:
`cadence_layout_inspect` (not in bridge 1.0.0; no Codex baseline), the operator
`serve-operator` path and `operator-setup export-client` (unsupported by 1.0.0;
`client-config` rejected the available profile), cancel/crash lifecycle,
graceful shutdown/EOF, shared-ledger accounting for the run, Claude Desktop chat
surface and Claude Desktop registration. One earlier submit with empty
variables was rejected as `invalid_input` before any job was created.
`CLAUDE_REAL_CLIENT_UNVERIFIED` is narrowed for the Claude Code CLI scope above,
not cleared.

## Actual Codex protocol investigation, 2026-10-07

[CLIENT-LIFECYCLE-QUAL-01](CLIENT_LIFECYCLE_QUAL_01.md) captured actual app
initialize (protocol2025-06-18) and all85 complete wire schemas with exact
normalized SDK equality. Installed Codex product26.1002.6548.0 is supported by
its executable's AppxManifest; the Electron file version is separate. The fixed
observer fingerprints61 public inputs at child launch, not imported memory.
Actual app graceful EOF/child-exit remains NOT_VERIFIED: both app traces end at
server_response. Recorded observer PIDs were absent at a later bounded check;
absence does not prove graceful shutdown. Original direct launch and26 read tools
are restored and preserved runtime/Sweep/no-target facts match after reconnect.
SDK EOF and synthetic tests remain separate evidence. Complete client lifecycle,
new execution and exact release-candidate qualification are still incomplete.
Publication and imported-planning legal-review status are unchanged. Dated
statements below describe their original checkpoints.


## Actual Codex Storage reads, 2026-10-07

[Storage app report](CLIENT_STORAGE_QUAL_01.md) verifies26 configured read names
after user restart and actual summary/list/describe/plan calls. All16 complete
artifact records and stable plan match SDK/native post-delete evidence.
Stale/unknown/path/over-limit requests fail closed. Original22 tools and
amplifier catalogs/journals remain selected; execute is excluded. No new
simulation, consent or deletion. Full85 schemas remain SDK evidence; actual app
source/build/version/full lifecycle remain unverified. Earlier reports below
retain their dated scope.

## Operator-bound Codex read checkpoint, 2026-10-07

[Operator report](CLIENT_REAL_QUAL_CODEX_OPERATOR_03.md) verifies actual
operator-v8 runtime and preserved Gain/Power/DC/AC/TRAN/no-target goal results
through22 explicitly filtered read tools; full historical payload/repeat equality.
Pinned finite-grid runtime, two complete Sweep payloads and six no-target facts
also match historical evidence after reconnect propagation; the final installed
profile selects that distinct context. Sequential shared-lock reads pass after
three preserved concurrent-read failures. Full85 schemas/read annotations are
SDK evidence, not app schema
capture or new lifecycle qualification. Below are dated preceding observations.


## Current actual Codex checkpoint, 2026-10-07

[Current report](CLIENT_REAL_QUAL_CODEX_CURRENT_02.md) observes85 names after
the user restart and stable native DC reads. Built-inv4/default journals remain;
new operator-bound amplifier catalog correctly rejects this configuration.
Names-only and bounded-read evidence does not establish full schema, exact
loaded source identity, app version, shutdown/protocol or new lifecycle.
PR127 Claude Code-tab reads/restart below remain verified in their dated scope.


## Actual Claude Desktop (Code tab) reads, 2026-10-06

The user lifted the Claude deferral for this run only. Direct tool calls from the
Claude Desktop app's Code tab (package 2.19675.1.0, using the bridge registered
in the Desktop configuration) verified the following:

- runtime v2 observation
- design list/describe/PDK status
- catalog and analog/power definitions
- reads of existing user-supplied admitted native DC/AC/TRAN results
- registered measurement results
- analog gain (QUALIFIED, 10 Hz) and bandwidth (PARTIALLY_QUALIFIED)
- the dedicated DC power reader (QUALIFIED; legacy analog power v1 stays UNQUALIFIED)
- targetless v2 specification evaluation (NOT_EVALUATED)
- storage summary/list
- repeated reads
- two bounded unregistered-ID rejections followed by recovery
- equal re-reads after a Claude Desktop restart (process start times observed)

The sweep read was BLOCKED by the default sweep-journal selection; the
configuration was left unchanged.

Not tested:

- full schema, protocol and stderr/EOF
- the Desktop chat surface
- new job lifecycle

The tested server was an unreviewed local working tree with one tool outside the
reviewed 75-name inventory. See [run report](validation/claude-desktop/20261006T0407Z/REPORT.md).
`CLAUDE_REAL_CLIENT_UNVERIFIED` is narrowed only for these reads, not cleared.
The dated sections below preserve the earlier deferral and qualification history;
the Code-tab evidence above supersedes their blanket deferral for this run only.
The public originating-agent report is reviewed independently by Codex; its
private tool cards and exact tested working tree are not independently replayed
or attested by that review. Current main has77 source tools, which is distinct
from this historical76-name app observation.

## ANALOG-POWER-01 continuation, 2026-10-06

Current server has 72 tools; the two additional power readers preserve all 70
preceding complete schemas. Qualification uses Codex-exported SDK stdio settings
with the same package, no separate client execution semantics. It is not actual
application E2E for the new tools. Historical actual Codex 69-name/five-read
evidence stays valid in its original scope; full current app schema/version/
lifecycle remains unverified. Claude actual app remains DEFERRED_BY_USER /
CLAUDE_REAL_CLIENT_UNVERIFIED; its adapter and previous evidence are preserved.
See [power workflow](ANALOG_POWER_V1.md). Older overlays below retain their
dated catalog counts as history.

## RUNTIME-CONFIG-01 / Claude deferral, 2026-10-06

The user defers Claude actual-app work while development continues. Its status
remains **CLAUDE_REAL_CLIENT_UNVERIFIED / DEFERRED_BY_USER**. Existing adapter and
historical SDK/config evidence remain intact. No installation or human Claude
action is required for this phase. Current server has 70 tools: one local runtime
observation preserves all 69 prior schemas. Historical actual Codex evidence
covers the preceding 69 names and five reads; it does not yet prove actual app
exposure of the new tool. Full Codex app schema/version/lifecycle remains pending.
Local SDK/installed protocol checks are separately scoped. See
[runtime metadata](RUNTIME_CONFIGURATION_V1.md).

## Actual Codex read-only evidence, 2026-10-06

[Direct application calls](CLIENT_REAL_QUAL_CODEX_READS_V1.md) now verify design
list/describe/PDK and preserved native DC status/result through the active Codex
host. Its 69 exposed names match the reviewed names. This supersedes the missing
bridge tool observation below for Codex only. Full application schema dump,
app version/negotiation/lifecycle and Claude remain unverified; SDK rows below
stay separately scoped. No new simulation or generic execution qualification.

## CLIENT-REAL-QUAL-01 current application checkpoint

See [actual availability and human handoff](CLIENT_REAL_QUAL_01_CHECKPOINT_V1.md).
The Windows helper is now observed callable; the returned Codex surface is
ChatGPT, whose UI the applicable Computer Use skill prohibits automating. No
targetable Claude app is returned. Current global Codex config lacks the bridge
entry. Actual app calls/inventory remain NOT_TESTED, not a server failure.
The phase is BLOCKED, not complete; earlier protocol evidence stays separate.

## RELEASE-READINESS-02 qualification boundary

The current 69-tool snapshot and manual procedure below identify the exact
allowlist for future app verification. Registry/SDK probes do not prove absence
or qualification of a Desktop app. Current controls cannot operate native
applications; no new Desktop PASS is claimed. See
[readiness v2](RELEASE_READINESS_V2.md) for remaining gates.

## Current SPEC-CONTRACT-01 overlay

Current inventory is 69 tools; three read-only specification interfaces use the
same server and operator registry v7. All previous 66 complete schemas remain
equal. Exported Codex/Claude SDK stdio reads preserved native/analog/sweep results
and empty reference specifications, rejects unknown goals and verifies restart
without simulation. Isolated installed acceptance exercises all three spec tools
with a fictional targetless declaration: NOT_EVALUATED, no journal/transport.
Use 69 tools for future manual qualification. Desktop evidence states remain
CLAUDE_REAL_CLIENT_UNVERIFIED and fresh Codex app NOT_TESTED. See
[specification workflow](SPECIFICATION_CONTRACTS_V1.md).

## Current ANALOG-MEAS-01 overlay

Current inventory is 66 tools; three read-only analog interfaces use the same
server and typed operator registry v6. Every previous 63 full tool schema is
preserved. Exported Codex/Claude stdio SDK qualification is separate from Desktop
application evidence; CLAUDE_REAL_CLIENT_UNVERIFIED remains. No guest deployment,
simulation or client-specific execution path is introduced. See
[analog workflow](ANALOG_MEASUREMENTS_V1.md) for definitions and qualification limits.

## Current STORAGE-MGMT-01 overlay

The current interface has 63 tools. The five path-free storage interfaces
preserve all preceding 58 full schemas, including registered sweep lifecycle.
Both exported client settings pass actual SDK stdio inventory/plan/dry-run and
preserved native/RC results/restart regression against the same server/guards.
All six registered result groups are observed; real-host deletion is NOT_RUN.
Use 63 tools for future manual qualification. The 48/51/53-tool overlays below
remain dated history. CLAUDE_REAL_CLIENT_UNVERIFIED and fresh Codex application
NOT_TESTED are unchanged. See [storage evidence](STORAGE_MGMT_01_RESULT_V1.md).

## Current GENERIC-SWEEP-01 preparation overlay

Current inventory is 53 tools: two local registered 1D description/planning
interfaces preserve all preceding 51 schemas. They add no execution/transport
or per-client configuration. Desktop evidence states remain unchanged.
Older 48/51-tool tables below remain dated evidence. Use 53 tools for a new
manual qualification; see [sweep preparation](GENERIC_DESIGN_SWEEP_V1.md).

## Current GENERIC-MEAS-01 overlay

Current inventory is 51 tools: three additive registered measurement readers
preserve all 48 starting-main schemas. Independent JSON-RPC/installed-client
gates remain, and actual SDK stdio with both exported settings verifies bounded
DC/AC/TRAN measurement/provenance/restart equality without new simulation.
Desktop application evidence states below are unchanged; no real desktop E2E
is claimed. The original 48-tool audit below remains dated phase evidence.
Use the current 51-tool inventory for future manual qualification. See
[measurement contracts](GENERIC_MEASUREMENTS_V1.md).

## Scope and evidence states

Cadence MCP Bridge is one local stdio MCP server. Codex and Claude Desktop
configuration only launches that server. Environment/design/PDK catalogs,
journals, allowlists, UUID admission, resource guards and protected fingerprints
are bridge configuration. Clients cannot override them through tool arguments.
No client whitelist, second server, arbitrary execution or remote listener exists.

Version: bridge 1.0.0, locked MCP Python SDK 2.1.1 (`>=2,<3`). The existing
isolated wheel installation resolved SDK 2.3.0 and passed the same adapter gate.
These observations do not qualify every version in the declared range. The
48 tools and 22 v1 declarations are retained. Current qualification uses
independent JSON-RPC and SDK subprocess clients, not desktop impersonation.

| Client/evidence scope | Registration | tools/list | tools/call | Real Cadence E2E through that application |
| --- | --- | --- | --- | --- |
| Codex launch adapter, SDK subprocess regression | CONFIG_PREPARED | PROTOCOL_VERIFIED | PROTOCOL_VERIFIED | NOT_TESTED in this phase; prior native stdio evidence is separate |
| Claude Desktop launch adapter, SDK subprocess regression | CONFIG_PREPARED | PROTOCOL_VERIFIED | PROTOCOL_VERIFIED | NOT_TESTED: CLAUDE_REAL_CLIENT_UNVERIFIED |
| Independent JSON-RPC test clients | PROTOCOL_VERIFIED | PROTOCOL_VERIFIED | PROTOCOL_VERIFIED | NOT_TESTED; local discovery only |
| Other MCP applications | NOT_TESTED | NOT_TESTED | NOT_TESTED | NOT_TESTED |

`VERIFIED` requires direct evidence for the named application/action.
`CONFIG_PREPARED` is a reviewed export, not installed-client verification.
`PROTOCOL_VERIFIED` identifies subprocess protocol evidence. `BLOCKED` names an
actual precondition failure; `UNSUPPORTED` means no qualified implementation.
`SERVER_PROTOCOL_QUALIFIED`, `CLAUDE_CONFIG_PREPARED` and
`CLAUDE_REAL_CLIENT_UNVERIFIED` summarize this phase. Installed/config/process
checks did not establish Claude availability. Windows Appx enumeration was
unavailable in this shell; absence is not asserted for every installation format.
Native desktop automation and a Cadence MCP binding in this agent's tools are
unavailable, so neither application is newly qualified from this chat.

## Client reference audit

The audit covers tracked source, scripts, tests and public documents. The
private occurrence inventory records file/line/category without copying secrets.
The following rules account for all audited client references; old documents
and journals are retained rather than silently renamed.

| Occurrence/family | Classification | Disposition |
| --- | --- | --- |
| `onboarding.py` Codex TOML/approval settings; `__main__.py` client format selection | CLIENT_ADAPTER | Only serialization/launch configuration; shared execution path |
| `scripts/install-codex-mcp.ps1`, its `CODEX_HOME` and user config path | CLIENT_ADAPTER | Retained Codex registration; not imported by the server |
| Package verification of Codex exports | TEST_ONLY | Tests adapter launch and retained approval settings |
| Unit fixtures/assertions mentioning Codex or project `.codex` paths | TEST_ONLY | Regression/security evidence |
| README, current architecture/operations/onboarding/client guides | DOCUMENTATION_ONLY | Current product/client separation documented |
| Archived master/roadmap/release/WP history, project-local private campaign `.codex` evidence paths in operator scripts | HISTORICAL | Existing authority/accounting locations remain active where applicable; no dependency on Codex software or CODEX_HOME |
| `service.py` package-relative `.codex/sweeps-v1.sqlite3` storage assumption | CORE_DEPENDENCY (project layout), with HISTORICAL fallback | Removed as a requirement for explicitly configured installations via operator sweep setting; exact old default retained to preserve replay |

No core dependency on a Codex executable, Codex request context, CODEX_HOME,
Codex configuration parsing, hidden prompts, brand-specific result formatting
or lifecycle was found. One unnecessary project-layout requirement is now
configurable; the historical fallback remains visible and is not claimed removed.
No MCP tool name/schema is renamed. The whole tool-schema inventory is compared
to starting main, not just counted. Structured JSON text and structuredContent
remain equivalent on successful discovery; bridge failures carry stable codes.

## Operator registration

Follow [onboarding](ONBOARDING_CLI_V1.md) using approved local profiles. Use an
absolute Python executable from the installed bridge environment, not a shell
wrapper printing banners. Python 3.12/3.13 and package dependencies are required;
Node.js in the official filesystem-server tutorial is not required by this server.

```powershell
uv run cadence-mcp-bridge client-config --profile C:\private\environment.json --design-registry C:\private\designs.json --pdk-registry C:\private\pdks.json --journal C:\private\analyses-v1.sqlite3 --sweep-journal C:\private\sweeps-v1.sqlite3 --format claude-desktop --output C:\private\claude-fragment.json
```

`claude-desktop` and `mcp-json` produce identical JSON bytes for identical inputs.
`codex` retains TOML and write/prompt approval settings. Export creates a new
private fragment exclusively; it does not modify live client configuration,
create/reset journals or grant execution. Source/PDK paths remain operator local.
Launch uses the same `python -m cadence_mcp_bridge serve` for all clients.

Fictional shape only (replace with the reviewed exporter output):

```json
{
  "mcpServers": {
    "cadence-mcp-bridge": {
      "command": "C:\\approved-bridge\\.venv\\Scripts\\python.exe",
      "args": ["-m", "cadence_mcp_bridge", "serve"],
      "env": {
        "PYTHONUTF8": "1",
        "CADENCE_MCP_DESIGN_REGISTRY_PATH": "C:\\private\\designs.json",
        "CADENCE_MCP_PDK_REGISTRY_PATH": "C:\\private\\pdks.json",
        "CADENCE_MCP_ANALYSIS_JOURNAL_PATH": "C:\\private\\analyses-v1.sqlite3",
        "CADENCE_MCP_SWEEP_JOURNAL_PATH": "C:\\private\\sweeps-v1.sqlite3"
      }
    }
  }
}
```

Official MCP local-server documentation, read 2026-10-05, identifies Claude
Desktop Settings → Developer → Edit Config, Windows
`%APPDATA%\Claude\claude_desktop_config.json`, macOS
`~/Library/Application Support/Claude/claude_desktop_config.json`, the
`mcpServers`/`command`/`args` structure and a full quit/restart after editing.
Merge only the bridge entry into existing configuration; do not replace unrelated
servers. Use concrete absolute paths in JSON strings. Keep the client's own
approval controls enabled. An operator's phase delegation is not a reason to
disable client security prompts.

Both clients must reference the same approved registries and journals. Existing
users must supply the actual historical sweep ledger, not invent a fresh path
to bypass replay/accounting. If the sweep setting is omitted, the exact old
package-relative `.codex/sweeps-v1.sqlite3` path remains the compatibility default.
Installed-package users should configure it explicitly in writable operator
storage. Existing eager SweepStore initialization can create a local schema on
server startup; it does not reserve remote simulations. No ledger migration or
purge is performed by this phase. Keep one active EDA worker across clients;
the remote guards and durable admissions remain authoritative, not tool hints.

## Exact remaining real-client qualification

1. Install the same reviewed bridge build in an isolated local environment;
   run doctor and joined local verify. Generic execution remains unqualified
   until separately qualified contracts/bindings exist.
2. Export Codex TOML and Claude JSON from the same profiles and existing
   journals. Record config digests privately; install the reviewed bridge entry
   using each application's registration UI/config without unrelated edits.
3. Fully restart each application. Record app version, time, server version,
   registration status and observed tool inventory. Verify **72** names and complete schemas
   against the preserved [69-tool snapshot](contracts/MCP_RELEASE_READINESS_V2_SNAPSHOT.json)
   plus the [additive runtime schema](contracts/MCP_RUNTIME_CONFIG_V1_SNAPSHOT.json). App UI availability alone is not tools/list.
4. In each app request `cadence_list_designs`, then `cadence_describe_design`
   for a listed ID and `cadence_design_pdk_status` for that ID. Compare structured
   results for the same configuration; they must not grant execution. Ask for
   no shell, paths, scripts, simulation, source mutation or PDK content.
5. If a real Cadence read is needed and approved evidence is available, call
   status/result for an already completed native UUID only. Compare preserved
   results and fresh protected/accounting checks. Do not submit a new job just
   to establish client compatibility. Record blocked/unavailable facts precisely.
6. Verify protocol stderr/log separation and normal app-owned process shutdown.
   Preserve evidence privately. Upgrade matrix fields to VERIFIED only for
   directly observed named app operations; remaining fields stay NOT_TESTED.

## Protocol audit and regression

- SDK owns stdio framing, initialization/version negotiation, capabilities,
  tools/list/tools/call and method errors. Test clients advertise no special
  host capabilities and use unrelated clientInfo names.
  Independent wire tests exercise legacy 2025-11-25 initialization; the locked
  SDK native replay negotiated 2026-07-28. Both paths are observed separately.
- Every stdout line is parsed as JSON-RPC; no banner/progress/shell output.
  Application logging uses stderr. A deliberate registered-ID error exercises
  code-only warning logging and stable structured error envelopes.
- All 48 tools have names/descriptions and object input/output schemas; none
  includes Codex context. SDK schema validation and existing stricter registered
  input hooks reject extra paths. Method-not-found returns -32601; ping and calls
  continue afterward.
- Two simultaneous read requests correlate independently by ID and return equal
  bounded results. This does not claim arbitrary concurrent EDA execution.
  Original locks/reservations/UUID journals protect stateful operations.
- Stdin EOF exits normally. Historical Cadence jobs are remotely durable; a
  client exit is not interpreted as permission to reset or blindly resubmit them.
- Installed-wheel gates launch TOML, generic JSON and Claude JSON from another
  cwd and deny fictional admission. Closed inputs and legacy declarations are
  unchanged. Private reference E2E reads completed DC/AC/TRAN IDs, with restart
  lookup and fresh protected checks, without new simulations.

## MCPB: PACKAGING_INVESTIGATION

Official Anthropic article confirms `.mcpb` replaces `.dxt`, ZIP bundles,
`manifest.json`, server/config/runtime metadata, OS secret storage and managed
extension updates. Its old 0.1 examples are historical. The linked current
official manifest repository redirects to `modelcontextprotocol/mcpb`.
The inspected MANIFEST file at `a5d9ae8ed28786a6bb7cddb114553bdf8a808dd6`
has a 0.3 header and a newer 0.4+ `uv` section: required metadata includes
manifest_version/name/version/description/author/server; user_config can collect
file/directory/string fields, and platform overrides support win32.

For `python`, dependencies are bundled and a compatible Python runtime is
specified. The 0.4+ `uv` type declares pyproject dependencies and says the host
installs/runtime-manages them without user Python; it must not bundle lib/venv.
This requires qualification against an actual host version and controlled
dependency/update provenance. Current plain JSON installation still requires
external Python/dependencies (uv is an installation convenience). Windows
OpenSSH, known hosts and keys remain external in every proposal. Bundles must
exclude SSH keys/credentials, private profiles/hosts, journals, evidence, PDK,
Cadence binaries and licensed content. Updates must preserve existing ledgers
and reviewed contracts. Secret storage does not qualify arbitrary config values.

Decision: defer packaging until real Claude qualification and generic execution
onboarding improve. Packaging can simplify runtime installation, but cannot
qualify a Cadence environment or settle owner licensing. No bundle, directory
submission, release, port, tunnel or firewall change is implemented here.

## Official sources

- [MCP local servers / Claude Desktop registration](https://modelcontextprotocol.io/docs/2026-07-28/develop/connect-local-servers)
- [Anthropic desktop extensions article](https://www.anthropic.com/engineering/desktop-extensions)
- [Current official MCPB manifest](https://github.com/modelcontextprotocol/mcpb/blob/a5d9ae8ed28786a6bb7cddb114553bdf8a808dd6/MANIFEST.md)
- [Codex local MCP configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)
