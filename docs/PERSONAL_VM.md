# Experimental personal VM mode

This profile is off by default. It serves one registered circuit, one
operator and one approved campaign. The normal bridge continues to use its own
settings, tool list and protection requirements. The personal server has a
separate process, private directory, journal and installation. Do not use this
profile on a shared host or where kernel-enforced isolation is required.

## Supported workflow in 2.3.0

Drawing a registered plan, running DRC and LVS, and reporting violations are
experimental and **off by default**. When a supported report identifies a
violation, a person or agent reviews the type and location, decides on a
change and submits a complete revised plan for a fresh copy. Retain both
revisions and their reports. See the [drawing workflow](EXPERIMENTAL_DRAWING_PLAN.md).

**Unsupported** features include automatic DRC/LVS repair (including shorts,
via errors, opens and spacing violations), wire current-capacity verification,
parasitic extraction (PEX) and post-layout simulation. Earlier trials and
planning documents do not extend this support boundary.

The [candidate qualification record](releases/2.3.0/QUALIFICATION.md)
describes a Linux VM with a locally registered Cadence generic CMOS
teaching process. The site supplied the adapter, technology bindings and
verification rules. Other processes are unsupported in this release.

## Local setup

1. Use a dedicated, non-editable installation of the reviewed wheel with its
   locked dependencies. Install the independently reviewed site adapter into
   the same environment as a single source module named `cadence_personal_site`.
   Use private copies of files. Hard-linked modules and redirected local
   registration files are refused. Keep site data out of the repository.
2. Ask the operator to provision the private site registration described below.
   Confirm source identity, copy destinations, reviewed rules, permissions,
   current-capacity exclusion and cumulative budgets together.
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
readback checks, guest backup and space helpers, Assura parsing and campaign
transition logic. A site adapter is trusted executable code. It supplies
machine-specific transport and enforces preconditions at the point of use.
No universal site adapter, PDK, deck, rule values, credentials or VM settings
are bundled. Missing registration or missing adapter prevents startup.

The local JSON object must have exactly the fields of
[`Grant`](../src/cadence_mcp_bridge/personal_registration.py). The table
summarizes selected fields. Registration cannot enable automatic correction.

| Fields | Local meaning |
| --- | --- |
| `campaign` | Fresh identifier for the private append-only journal |
| `adapter_sha256`, `site_sha256` | Lowercase SHA-256 of installed module bytes and canonical JSON of the approved site |
| `max_revisions`, `max_checks` | Limits on saved copies and verification starts, including repeats |
| `max_edits` | Limit on caller-supplied revisions after the first drawing |
| `controls` | Must be `none` for the MCP drawing tools |
| `seconds`, `check_seconds` | Non-renewing wall time from first submission and engine time per verification |
| `max_bytes` | Cumulative storage ceiling including previous retained work |
| `current_capacity` | `UNVERIFIED` records that no capacity check is available |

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

The personal server always lists inspect, status, result, verify and stop.
It adds drawing inputs, preview and draw only when the site has a validated
`drawing` registration and the grant has `controls` set to `none`. Check
discovery and the inspected phase before proceeding. Seeing `place` alone
does not establish that the campaign can draw.

| Tool | Arguments | Purpose |
| --- | --- | --- |
| `cadence_personal_inspect` | none | Read scope, target token, phase, commitments, limits, counts and stop reason |
| `cadence_personal_drawing_inputs` | none | Read the registered drawing specification and digests |
| `cadence_personal_preview` | `target`, `plan` | Check the proposed plan locally |
| `cadence_personal_draw` | `operation`, `target`, `plan` | Draw the supplied plan on a fresh copy and check independent readback |
| `cadence_personal_verify` | `operation`, `target` | Start the next fixed check for the current reopened revision |
| `cadence_personal_status` | `operation` | Poll an existing job |
| `cadence_personal_result` | `operation` | Fetch its measured result and evidence digests |
| `cadence_personal_stop` | `operation`, `target` | Stop between jobs and retain all work |

Use a fresh lowercase UUIDv4 for each new operation and the exact inspected
target wherever required.
Replay of the same request returns its status. Stale targets and conflicting
IDs are refused. Inspect after every result. A pending intent without a receipt
requires operator reconciliation. Do not start a replacement job.

In `place`, read the drawing inputs and preview a complete
[drawing plan](EXPERIMENTAL_DRAWING_PLAN.md). Even the first copy requires
`cadence_personal_draw(operation, target, plan)`. Pass the reviewed plan
itself. The preview digest alone is insufficient. If drawing tools are
absent, stop and review registration with the operator.

Check the independent reopen. Use `cadence_personal_verify` once per check.
Only a clean DRC permits LVS. After a match, repeat both checks on the same
revision. Unresolved mandatory findings prevent qualification.

If inspection returns `repair`, the campaign is waiting for a person or
agent to supply a complete revised plan. Review the report, preview the
changes and call the same draw tool for a fresh copy. Restart checks at DRC.
If the campaign stopped, retain the evidence and respect the stop reason.

`accepted_revision` identifies the working revision. It can point to a copy
with findings. Check the mandatory placement results and the completed DRC
and LVS reports for the same saved layout, including both repeated checks.
A revision number on its own gives no verification verdict.

## Background on registered geometry and reports

The following planner details describe existing adapter data and report
formats. They provide no separate MCP action for initial placement. For
caller-supplied drawings, use the [plan and site registration requirements](EXPERIMENTAL_DRAWING_PLAN.md#operator-registration-and-evidence).

For a detached body contact, the operator may register a device-local
`bulk` record containing an implant `layer`, measured `box` and reviewed
free `window`. Keep that window inside the device bounds and the applicable
well, away from every other active region and incompatible implant. Set
`geometry.rules.bulk_areas` to the reviewed minimum area in square database
units per implant layer. Bind each matching report row as `area` locally.
The planner adds a grid-aligned drawing rectangle only where needed, checks
it on both reads, and leaves the MOS parameters and all pins unchanged.
Missing clearance or insufficient room stops placement.

For a device with a registered body implant, an optional `well` specifies the
measured rectangular `box`, layer and independently checked growth `window`
in the same local coordinates. Register `geometry.rules.well_widths` in
database units and bind the corresponding local rows as `width`. The window
must fit inside the device bounds. The original well must enclose the
completed body implant. An undersized well grows only along the deficient
axes, inside the window. The same readback checks apply to this rectangle.

Some reports give one child error shared by several placements. The
experimental reader expands that case only for registered body or well
geometry, with one environment, a matching total and a unique transform
for every placement of the reported master. It verifies the representative
world box and each local box and parameter set before returning one marker
per instance. An ambiguous grouping stops the campaign.

For a child implant marker, the reader checks the reported local and world
boxes against the independently reopened placement, orientation, master,
parameters and body terminal. A unique match identifies the instance and
its B terminal. An ambiguous placement or unregistered layer stops the run.
These fixed shapes are outside the editable routing input.

An implicit global ground may use a single trailing `!` on its registered
name, for example `Return!`. Keep that exact name on the MOS terminals and
omit it from the external port map. The router labels the ground track and
checks the label again on reopen. It creates no extra schematic or layout
terminal. The same stem without the suffix cannot coexist in the cell.
Local ground and power still require external ports. Other global nets
are outside this profile.

The [installable offline example](../examples/personal_vm/README.md)
demonstrates registration and inspection with a synthetic adapter.
It lacks a registered drawing. A real operator supplies the machine-specific
transport, fixed worker and trusted schematic export. Do not use the example
as a native worker.

The registered `site()` mapping selects the circuit profile. When it contains
`schematic`, [the router](../src/cadence_mcp_bridge/personal_routing.py)
reads a normalized, fingerprinted schematic snapshot. Export that snapshot
from the same source view checked before and after each action. Resolve each
instantiated master's parameters and terminal geometry under the approved
technology. Keep the observations and their provenance locally. An arbitrary
netlist or a path from the MCP client cannot select a circuit.

| Registration | Expected contents |
| --- | --- |
| `schematic` | Matching source digest, a device map, named external ports with directions, and explicit power and ground names |
| Each device | NMOS or PMOS kind, master, fixed typed parameters and orientation, D/G/S/B net names, measured bounds and a rectangular first-metal contact per terminal |
| `geometry` | Technology binding, units, approved rule pack, default via definition and integer rule data |
| `geometry.rules` | Grid, device separation, width, gap and area for both planes, square cut, symmetric enclosure and cut gap for the via |
| `reports` | Top names, source and pack digests, units, device parameters, row count and reviewed rule-to-layer rows |

One to eight flat, four-terminal MOS devices are supported. Device count,
unsupported device type, missing contacts, inconsistent body rails, unbound
ports, dangling internal nets and impossible pin escapes have distinct stop
reasons. Refer to the `routing_*` reasons in the router. An unsupported
source is rejected before the first write. Hierarchy, arbitrary PCells,
asymmetric via definitions, other routing layers, passive devices and
matching constraints are outside this profile. Inputs describe the measured
contact obstacles. Native DRC is still required for internal device geometry,
wells, spacing exceptions and other kit-specific requirements.

The router gives each terminal a first-metal escape with bounded side and
bottom detours. It assigns a second-metal track to each net with the two
supply tracks at the extremes. An internal net does not become a port. The
[OA writer and reader](../src/cadence_mcp_bridge/personal_oa.py) check
the named devices, transforms, terminal locations, pin shapes, labels,
metal rectangles and default R0 vias including their origin and footprint.
These checks are synthetic until qualified on each installation.

Without a `schematic` map the earlier registered transmission-gate geometry
uses the single-plane planner. That profile also
checks the well, body contacts, outer rails and separation and span of
signal and control wiring. Use a fresh registration for the new rule mapping.
Keep existing campaign history intact.

## Rule identity stays local

Put `rule_bindings` in the local site registration or supply the same array
as `rule-bindings.json` beside the settings file. Supply exactly one source.
Include the resulting array in the canonical site hash. Recheck it before
and after every dispatch. The following names are fictional.

```json
[
  {"name":"ToyClearance","layer":"Metal1","kind":"spacing"},
  {"name":"ToyFootprint","layer":"Metal1","kind":"area"},
  {"name":"ToyBreadth","layer":"Metal1","kind":"width"},
  {"name":"ToyUpperGap","layer":"Metal2","kind":"spacing"},
  {"name":"ToyOverlap","layer":"Via","kind":"enclosure"}
]
```

Each local (name, layer) pair must occur exactly once and agree with
`reports.rule_layers`. Kinds are `spacing`, `area`, `width`, `via_spacing`,
`enclosure`, `short` and `open`. For each supported marker, retain its kind,
layer and location. Unregistered findings stop the job. Original identifiers
remain in the private inspection results for operator review.

## Reviewing findings

The [paired reader](LAYOUT_ASSURA_REPORTS.md) supports repeated flat markers
and selected reflected-device coordinates. Compare a marker with the
independently reopened geometry and its object references. Report the
violation type, layer and location when supported. Do not infer a coordinate
from a connectivity mismatch alone.

For supported LVS mismatches, compare the terminal tables, pin and net lists,
device reductions and totals. Check parallel-device reductions against the
reported operands. Keep unmatched and unbound pin counts separate. Several
findings can describe one physical fault. A reduced group may hide internal
nodes. Never infer a device correspondence from an ambiguous name.

Unknown formats, ambiguous evidence and missing reports stop the campaign.
Preserve the copy and its evidence. A person or agent can use a supported
report to revise a plan within the authorized scope. Check the current phase
and remaining budget before submitting it. The new revision requires its own
independent reopen, mandatory placement checks and both verification passes.
The generic paired reader retains its separate format limits.
