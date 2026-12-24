# Repair one owned layout through MCP

The repair profile is separate from ordinary and v2 discovery. It combines the [owned editor](LAYOUT_OWNED_EDITS.md), [analog audit](LAYOUT_ANALOG.md), [fixed Assura worker](LAYOUT_ASSURA.md) and a private append-only history of jobs. The [workflow skill](../.agents/skills/layout-repair/SKILL.md) describes the agent's decisions.

## Exercise the loop offline

Launch the isolated stdio server with `python -m cadence_mcp_bridge.layout_repair_server --synthetic`. It uses a fictional two-device example with a narrow wire, a spacing error, a short and an open. It allocates a new temporary private history for that exercise and retains each file. In-process clients can reopen the same exercise with `synthetic_session(root)`. No native worker is installed or contacted. The separate capacitor illustration in the analog guide is a static audit example.

Run `python -m pytest tests/unit/test_layout_repair_loop.py` to exercise clean, isolated fault and combined cases through the MCP SDK, plus interruption, scope and stop tests. DRC measures widths and gaps on the fictional routing layer. LVS builds conductor components from touching rectangles and compares port and device terminal membership against the fixture schematic. Corrections follow the last report and object geometry. The example fixes widths, trims a spur or a bridge and extends a wire to an unconnected terminal. This heuristic is limited to the fixture topology. Physical operation relies on the agent proposing bounded edits against the registered layout.

| MCP name | Input | Effect |
| --- | --- | --- |
| `cadence_repair_inspect` | No arguments | Enrolled scope, remaining time, spent bytes, history, sealed layout, target and stop reason |
| `cadence_repair_plan` | Target fields plus edits | Predicted copy, analog metrics and plan digest |
| `cadence_repair_apply` | UUIDv4, plan request and expected plan digest | Commit intent, check disk headroom, build an absent copy, independently reopen and compare |
| `cadence_repair_verify` | Target fields plus UUIDv4 | Start only the requested next check |
| `cadence_repair_status` | Operation UUID | Read pending, complete or unresolved |
| `cadence_repair_result` | Operation UUID | Read completed edit evidence or a typed verification record |
| `cadence_repair_stop` | Target fields and fixed stop reason | Retain the latest copy and stop further action |
| `cadence_repair_suggest` | Target fields | Propose the next edit in the synthetic exercise only |

Every tool except inspect accepts exactly one `request` object. Spread the target fields `revision_id`, `layout_sha256` and `phase` directly into it. For the first plan add `edits` from `scope.placement`. On apply use `plan` equal to the returned `plan.request`, `expected_plan_sha256` equal to the returned `plan_sha256` and a new `operation_id`. A verification request adds only `operation_id` to the current target. Status and result requests have only `operation_id`. Inspect again after every result.

## Once per approval

Collect the source, protected effective schematic, geometry catalog, analog intent, fixed verification profiles and requested budget before enabling writes. Review the floorplan, cell, total iterations including the first placement, wall time, number of checks, disk and permitted destinations in one approval. Keep changes within those terms. The user may allow placement changes within the approved inventory. Even then, device identities and variants match the approved source. No MCP tool can issue a grant, change these terms, supply a report, alter an option or pick a file.

An operator builds the frozen `Approval` privately. Pin the local rule pack and the [analog companion](LAYOUT_ANALOG.md) independently. Bind fixed profiles to the same cell, DBU and rule pack. The selected native site must bind every target, dependency and worker to the same approval, verify the retained ledger and enforce its allocation, disk floor and exclusive lock. Allocate one protected journal per grant in a dedicated private directory. A missing journal cannot be recreated from a client request. Enroll once under the operator's durable single-use authorization, then serve using this integration pattern.

```python
from cadence_mcp_bridge.layout_repair import Session
from cadence_mcp_bridge.layout_repair_server import create_repair_server

# All variables come from the trusted operator, outside MCP.
session = Session(journal, grant, copies, runner, limits_file=private_limits, disk=shared_disk_guard)
try:
    # On first confirmed provisioning only, the operator calls session.enroll().
    create_repair_server(session).run("stdio")
finally:
    session.close()
```

Choose [NativeCopies](LAYOUT_REPAIR_NATIVE.md) with a local AssuraRunner on a supported worker, or use [GuestCopies](LAYOUT_OWNED_EDITS.md#legacy-copy-worker) and [GuestAssuraRunner](LAYOUT_ASSURA_GUEST.md) in a registered legacy context. The operator must supply the authenticated site integration and an exporter qualified for the installed dialect. The package cannot turn synthetic grammar into vendor evidence. The dedicated live profile is not provisioned by the console demo. It requires live qualification before use.

Provide a shared `DiskGuard` under the operator's exclusive lock. Native operations require the [complete retained inventory](LAYOUT_OCCUPANCY.md) for both observations. Check usable free space after the existing floor and other jobs' outstanding reservations before each dispatch. Preserve old ledger entries, isolate new data, enforce a hard per-job ceiling and measure all retained bytes across histories including failures. A check divides its ceiling between two custody reads and the worker. Record only the measured increase. A missing measurement is unknown and blocks further execution. No budget precharge or refund occurs. Bound the private journal and metadata within the overall site budget. The fixture measures only retained revision payloads. With multiple control histories, partition the single approved totals between them and enforce a shared absolute deadline, ledger and unique library set at admission. Reopening the same journal preserves spent resources, the original deadline and all receipts.

## Decisions and evidence

1. Create a new revision for every accepted batch. Preserve the original, each parent and partial result. Refuse a failed mandatory preflight. Independently validate saved geometry and repeat the analog audit. Identical requests reuse an existing receipt. Conflicting UUIDs fail. After interruption look up the same ID and retain any unresolved reservation. No automatic resend.
2. Check DRC on the exact copy. For each marker inspect rule ID, layer, DBU box and related objects. Spatial candidates need inspection. An empty association cannot clear a marker. At zero DRC findings check LVS against the fixed source. Review each missing or conflicting net, device and pin. Any repair restarts DRC.
3. After a clean pair run a fresh final DRC and LVS on the unchanged revision. A new violation reopens repair under the same limits. Require no mandatory analog failures at every step. Neither a filtered report nor an unsupported export can signal success.
4. Stop at the revision limit if repair remains, the check ceiling, insufficient time or disk, incompatible required rules, uncertain execution, or a wrong control. For each check kind separately, stop when a finding persists for three consecutive reports or its total increases twice in a row. DRC identity follows rule and layer with the same box or the same related objects. LVS identity uses category and name. A clean report breaks a streak.
5. For qualification set `control` on each approved initial copy. A clean control expects zero DRC and matching LVS. A violation control expects exactly its registered marker, including position and IDs. A disconnected control requires clean DRC then exact mismatched name sets. Unexpected results block progress. Expected errors remain errors requiring repair.
6. Report the last evidence and stop reason, including revision and parent, request, layout, deck, profile and report hashes, tool identity, analog measurements and remaining problems. Keep actual data private. A positive result is limited to those profiles and that revision. Manufacturing signoff, PEX, release and further work require their own evidence.
