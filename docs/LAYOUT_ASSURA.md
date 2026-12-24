# Fixed Assura worker

The [worker](../src/cadence_mcp_bridge/layout_assura.py) runs one admitted DRC
or LVS job on an immutable owned revision. The tests use fictional records and
substitute both child processes. No native qualification, installed exporter,
operator registration or manufacturing claim is included.

## Boundary

The service holds the approval, reserves the attempt before dispatch, journals
its operation ID and requires a clean DRC on the same revision before LVS.
Only the service may call `AssuraRunner.run`. Retain an interrupted attempt for
reconciliation by ID. Status and result reads must never call the runner.

`LayoutCheckRequest` identifies a revision with its parent, expected layout
digest, check kind, operation ID and expected profile digest. The registered
`FixedCheckProfile` binds the tool, deck, options, rule pack, layout top and DBU
scale. LVS also binds the schematic revision, top and semantic digest. The
caller has no executable, file, option, environment or waiver fields.

An operator supplies the private `admit(request, monotonic_deadline, disk_bytes)`
context manager. No default is installed. For native use it must perform these
steps under the existing authorization and resource controls.

1. Check the exact approved cell and job, remaining time and disk, global
   reservations and disk floor. Hold the exclusive EDA lock through final
   readback and retention. Refuse a stale, unsealed, unowned or different
   revision. Keep the original, previous copies and schematic read-only.
2. Enter a trusted POSIX worker environment with a hard time limit covering
   admission and cleanup, a private empty per-job quota and write confinement.
   All descendants, scratch files and logs must be confined and charged. The
   admission context must refuse unsupported isolation and terminate lingering
   descendants even if a process detaches. Keep failed and partial jobs.
3. Select the reviewed `AssuraJob` for this exact binding. Verify the engine
   installation, immutable input trees and all includes and mappings. Resolve
   only protected regular files. Review the revision-specific run file offline
   to confirm that it uses the registered deck and options, selects the intended
   layout and schematic, writes within the current job and enables every
   required check without filters or waivers. Pin its exact bytes separately
   from the unchanged options and deck. File hashes alone cannot establish
   the meaning of a run file.
4. Implement `observe()` using current custody measurements. Return the
   binding, semantic digest, fixed profile including the actual protected
   schematic, reopened geometry, OS-enforced quota and charged job bytes.
   Report inventory deterministically, with one rectangle per occupied layer
   segment and stable object IDs. A path bend may have several rectangles.
   Check source, parent and dependency preservation on exit, including failures.

The worker compares live scope and hashes before dispatch and after each child.
It creates an exclusive directory named by the validated operation UUID.
The fixed invocation uses the pinned Assura executable and a single reviewed
RSF, as illustrated by Cadence Community for
[DRC](https://community.cadence.com/cadence_technology_forums/f/custom-ic-design/18235/assura-assura41usr1hf8_cdb-geomxor-to-same-layer-not-allowed)
and [LVS](https://community.cadence.com/cadence_technology_forums/f/custom-ic-design/28462/lvs-problem-running-fedora-19/1331126).
The exporter runs separately with no arguments. Both children share a monotonic
deadline and receive closed standard streams. The worker rejects a nonzero exit,
timeout, unexpected output, changed evidence or exceeded quota.

## Qualify an exporter

The [paired text reader](LAYOUT_ASSURA_REPORTS.md) can normalize a narrow
dialect when a trusted adapter has retained the required process streams
and report files. It leaves the worker and admission contracts unchanged.

When no earlier reports are available, [collect three controlled copies](LAYOUT_ASSURA_CONTROLS.md)
through an independently reviewed reference route. Compare the candidate
offline against the original paired files before relying on its output.

`AssuraExport.model_json_schema()` describes the bridge's private summary.
The operator must supply a reviewed and hash-pinned `assura-export` for the
exact installed output dialect. It must inspect only fresh files in the job,
validate native completion, enabled checks, uncapped totals, top identities
and units against the registration and reject any unsupported, ambiguous,
waived or incomplete evidence. Reconstruct the expected request from the
registered revision, actual pins and operation directory. Write a new regular
`summary.json` with these required fields.

| Fields | Meaning |
| --- | --- |
| `request`, `layout_top`, `schematic_top`, `dbu_per_um` | Exact job and observed identity. DRC has a null schematic top. |
| `complete`, `truncated`, `waived` | Explicit true, false and zero respectively. |
| `verdict`, `counts` | CLEAN or VIOLATIONS for DRC, MATCH or MISMATCH for LVS. Independent counts in marker, net, device and pin order. |
| `markers` | Rule ID, layer and ordered signed integer DBU box per finding. |
| `mismatched_nets`, `mismatched_devices`, `mismatched_pins` | Distinct names per category. All absent categories require empty arrays. |

The worker hashes the exact summary bytes, rejects duplicate keys, reconciles
all counts and associates markers with touching or overlapping rectangles on
the same layer. IDs are spatial candidates. An empty association keeps the
violation unresolved. The exporter cannot supply object IDs. The reader accepts
at most 1 MiB, 4096 findings, 128 candidate IDs per marker and 16384 candidate
references in total. Excess data fails the check without truncation.

Keep the vendor files and private evidence with this job. Verify a clean control,
an isolated known rule violation and a clean-DRC disconnected copy under the
approved scope before relying on the adapter. The [offline parsers](LAYOUT_VERIFICATION.md)
cannot produce a job receipt. No result changes the rule pack or authorizes
another operation.
