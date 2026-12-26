# Experimental personal VM mode

This profile is off by default. It serves one registered circuit, one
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
| `controls` | `none` for ordinary operation or one of the specific local controls below |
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

Placement starts from an empty view with fixed dimensions, R0 or MY placement,
terminal figures and labels. A new process must reopen the complete saved
inventory. Run DRC again after every edit. Only a clean DRC permits LVS.
After an initial match, both checks must pass again on that same revision.
Unresolved mandatory findings prevent qualification.

## Source registration and supported circuits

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

Start with the [installable offline example](../examples/personal_vm/README.md).
It builds an independent toy adapter, writes a disabled registration and
returns synthetic report pairs. A real operator supplies the machine-specific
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
continues to use the single-plane planner and solver. That profile also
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
`enclosure`, `short` and `open`. The solver sees only a semantic kind, layer
and box for each marker. Unregistered findings stop the job. Original
identifiers remain in the private inspection results for operator review.

## Repair and controls

The [isolated solver](../src/cadence_mcp_bridge/personal_multilayer.py)
reconstructs connectivity from anonymous rectangles and via locations,
with device contacts and ports as anchors. It measures same-plane union
area, gaps, width, via separation, landing coverage, shorts and opens.
It can adjust a rectangle, remove a bridge, move or remove a via, or add
a missing via at a supported same-net crossing. The only inputs are the
current readback, terminal and port connectivity, reviewed geometry rules
and current findings. The initial plan, previous layouts, injection
locations, seeds and net tags on wires remain outside the solver.

Only a strictly improving proposal with no new mandatory deficit may
produce a trial. The actual DRC marker multiset must shrink without new
markers. For an LVS edit, DRC must stay clean and the combined multiset of
pin, net and instance findings must strictly decrease. A different instance
or a different terminal map counts as a new finding. Preserve the rejected trial and the last accepted
revision. Stop on a regression, unsupported report, inconsistent final
check, repeated finding or spent budget.

Control selection belongs to the local grant. Ordinary campaigns use
`none`. Controls start from the qualified first copy. Seeds and the solver
digest are recorded before the first action. Do not redraw a failed case.

| Opt-in control | Two-plane exercise |
| --- | --- |
| `metal_gap` | Protrusion leaving one positive grid step between second-metal tracks. Requires a larger registered spacing. |
| `via_shift` | Displaced cut with incomplete landing coverage |
| `short_bridge` | A bridge between tracks, requiring a registered marker or supported LVS evidence |
| `metal_open` or `via_open` | A broken track or missing via, requiring clean DRC followed by a named LVS mismatch |
| `blind_and_limit` | Two narrow extensions, then a separate trial limited to one edit |

The older single-plane `blind_and_limit` control uses a spacing defect and
a disconnected control wire. An `edit_limit` stop with residual findings
is a successful stopping test and a failed layout.

The [paired reader](LAYOUT_ASSURA_REPORTS.md) also supports repeated flat
markers and selected reflected-device coordinates. A schematic-side
unbound pin must agree with measured connectivity to trigger an LVS-only
repair. The two-plane reader also recognizes a specific comparison with
bad initial net bindings and unmatched MOS instances. It cross-checks the
device reductions, terminal tables, net details and error summary. Each
binding pair and each unmatched instance contributes a finding. Several
findings can describe one physical fault.

For a grouped repair, both sides must identify a common named boundary
on exactly one measured short or open. A reduced group can hide its
internal node. The solver does not guess a correspondence between
extracted instance identifiers and schematic instance names.

A comparison that reports two lost external pins and one unmatched
internal net can only produce a mismatch. Both pin lists, the internal
net, the device terminal tables and the totals must agree. When a
parallel-device reduction appears in the comparison log, its combined
width and length must agree with the operands. A proposal requires the
same two ports to be shorted in the independent readback. Each category
retains its own count, including pins listed as both unmatched and unbound.

Unknown formats, ambiguous evidence and missing reports stop the campaign.
The generic paired reader still refuses this mismatch format outside the
experimental profile.
