# Experimental personal VM mode

This profile is off by default. It serves one registered transmission gate, one
operator and one approved campaign. The normal bridge continues to use its own
settings, tool list and protection requirements. The personal server has a
separate process, private directory, journal and installation. Do not use this
profile on a shared host or where kernel-enforced isolation is required.

## Local setup

1. Use a dedicated, non-editable installation of the reviewed wheel with its
   locked dependencies. Install the independently reviewed site adapter into
   the same environment as a single source module named `cadence_personal_site`.
   Use private copies of files. Hard-linked modules and redirected local
   registration files are refused. Keep site data out of the repository.
2. Ask the operator to provision the private site registration described below.
   Confirm source identity, copy destinations, reviewed rules, permissions,
   current-capacity exclusion, controls and cumulative budgets together.
3. Create a separate `personal.toml` next to the local `registration.json`.
   The only permitted key is `experimental_personal_vm`. Leave it false until
   the user explicitly enables this campaign. Neither MCP nor an environment
   variable can turn it on.

```toml
experimental_personal_vm = false
```

4. After the user changes the boolean to `true`, configure a dedicated stdio
   client to start the installed interpreter with the arguments below.
   Replace the placeholder locally. Keep Python optimization off.

```text
-I -B -m cadence_mcp_bridge.personal_server --settings <private-settings-file>
```

5. Disable the setting when finished. Keep all receipts, backups and copies.
   A new registration must use a fresh campaign name and destinations.

## Operator contract

The wheel supplies the MCP protocol, placement and OA generation, independent
readback checks, guest backup and space helpers, Assura parsing, solver and
transition logic. A site adapter is trusted executable code. It supplies
machine-specific transport and enforces preconditions at the point of use.
No universal site adapter, PDK, deck, rule values, credentials or VM settings
are bundled. Missing registration or missing adapter prevents startup.

The local JSON object must have exactly the fields of
[`Grant`](../src/cadence_mcp_bridge/personal_registration.py).

| Fields | Local meaning |
| --- | --- |
| `campaign` | Fresh identifier for the private append-only journal |
| `adapter_sha256`, `site_sha256` | Lowercase SHA-256 of installed module bytes and canonical JSON of the approved site |
| `max_revisions`, `max_checks`, `max_edits` | All saved copies, all verification starts including repeats, and repairs per case |
| `seconds`, `check_seconds` | Non-renewing wall time from first submission and engine time per verification |
| `max_bytes` | Cumulative storage ceiling including previous retained work |
| `controls` | `none` for ordinary operation or `blind_and_limit` for approved negative controls |
| `current_capacity` | Only `UNVERIFIED` is supported |

The adapter exports two functions.

- `site()` returns the fixed, JSON-compatible mapping hashed by
  `personal_registration.sha`. It binds one schematic fingerprint and cell,
  ordered new destinations, DRC and LVS closure and runset hashes, device
  observations, directions, sensitive and control nets, and the reviewed pack.
  See [geometry](../src/cadence_mcp_bridge/personal_geometry.py) and
  [report registration](../src/cadence_mcp_bridge/personal_reports.py).
- `execute(request)` accepts only the internal operation produced by
  [Campaign](../src/cadence_mcp_bridge/personal_campaign.py). Validate the
  operation, immutable registration and prior history under exclusive
  coordination. Recompute the generated OA programs from the bound plan.
  Reject source aliases, existing targets, changed parents or prior copies,
  unknown fields and budget overruns before launch. Use only fixed entry
  points and registered inputs. The operator must enforce these conditions
  independently even if the server exits.

Before writing, verify capacity and other reservations, back up the source cell
and library definitions in a new private location and verify the backup.
Compare source, library definitions, included files, technology and tool inputs
before and after each action. Recheck the backup and all prior revisions.
Run checks only in fresh job directories with fixed decks and options and
without waivers. Do not change licensing, schematic, device dimensions or
shared settings. Monitor elapsed time, space and output during execution.
Reserve headroom for shutdown and evidence. Stop and reap children before
exhaustion. A sampled disk guard cannot guarantee a hard quota. Count only
dedicated growth as usage and use the larger of that and volume decline as
the stop signal. See the [guest helpers](../src/cadence_mcp_bridge/_personal_guard.py).

Return authenticated observations matching `Campaign._verify` and the paired
reader, including independently reopened inventory, input bindings, monitor
samples, original file hashes and complete supported report projections.
Preserve native evidence privately. License failure, unknown output, incomplete
execution or uncertain preservation invalidates the job. The server cannot
independently attest a dishonest adapter. Use only a trusted single-user VM.
The [synthetic workflow test](../tests/unit/test_personal_campaign.py)
illustrates the protocol with a simulated site and simulated report verdicts.
It cannot qualify a real adapter.

## MCP workflow

| Tool | Arguments | Purpose |
| --- | --- | --- |
| `cadence_personal_inspect` | none | Read scope, target token, phase, commitments, limits, counts and stop reason |
| `cadence_personal_apply` | `operation`, `target` | Place, create an authorized control or save one proposed repair to a fresh copy |
| `cadence_personal_verify` | `operation`, `target` | Start the next fixed check for the current reopened revision |
| `cadence_personal_status` | `operation` | Poll an existing job |
| `cadence_personal_result` | `operation` | Fetch its measured result and evidence digests |
| `cadence_personal_stop` | `operation`, `target` | Stop between jobs and retain all work |

Use a fresh lowercase UUIDv4 and the exact inspected target for each new action.
Replay of the same request returns its status. Stale targets and conflicting
IDs are refused. Inspect after every result. A pending intent without a receipt
requires operator reconciliation. Do not start a replacement job.

Placement uses an empty layout, fixed device dimensions, R0 and MY placement,
real terminal figures and labels. The reopened inventory must agree with the
plan. Mandatory checks cover rail position, well and body contacts, signal and
control separation, route length, width, spacing, area and connectivity.
The two signal wires stay straight with the minimum supported span. DRC runs
before LVS and again after every edit. Both must pass twice on the same
revision and mandatory findings must be empty for qualification.

For controls the journal commits two independent random seeds before placement.
Each control starts from the qualified first revision. It introduces a spacing
defect and a disconnected control wire, which may produce a terminal-area
marker. An isolated solver receives only current anonymous geometry, schematic
connectivity, reviewed rule inputs and current findings. Each proposal changes
one rectangular edge. A new marker, pin or mandatory failure, a non-decreasing
finding set, a changed final result, persistent findings or a spent limit
stops progress. Keep the rejected trial and the previous accepted copy.
The last negative control permits one repair followed by measurement. An
`edit_limit` stop with a residual finding is a successful stop test and a
failing layout. Never mark it clean.

The [paired reader](LAYOUT_ASSURA_REPORTS.md) documents the offline grammar.
The personal reader also checks repeated rows and supported reflected device
terminals. Its LVS repair input is restricted to a supported named unbound
pin. Other mismatch forms stop for review. Review the
[candidate scope](RELEASE_NOTES_2_3_0_RC.md) before use.
