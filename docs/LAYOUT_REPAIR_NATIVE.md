# Creating and verifying revision copies

`NativeCopies` is the operator-side copy adapter for the repair service.
Synthetic frame tests exercise the adapter. The actual OA write and independent
reopen still require approved qualification. The package supplies no live grant,
site binding, deployment or library registration.

## Register one private scope

1. Start from one reviewed cell and its unchanged schematic. Protect the source,
   PCell libraries, technology tree and all dependencies. Validate the [rule
   pack](LAYOUT_RULE_PACK.md) and pin its raw file digest, adapter ID and
   technology digest. Register the exact DBU, grid, drawing and label purposes,
   widths, via observations and effective CDF in the catalog. Keep these inputs
   private. An abstract device or placeholder pack cannot authorize a copy.
2. Select a fresh persistent library per revision, all with the same approved
   cell name. Pre-register their mappings in the ordinary Virtuoso library
   browser, preserving unrelated definitions. Check resolution and ownership
   against the protected map. The destination **cell** must be absent. Reserve
   enough targets for placement and all allowed repairs. Target index one
   corresponds to `r0001`. All targets have the same schematic and technology.
3. Seal the exact ordered library registrations and resolved OCEAN executable
   path in `CopyBindings`. Pin its `canonical_digest`, the executable's file
   digest and the ordered targets in `CopyScope`. Protected libraries carry
   tree digests. Only the owned destination libraries omit them. Bind the
   resulting scope digest to the same operator confirmation and resource
   domain as the repair service. Preserve all earlier reservations.
4. Construct `NativeCopies(scope, rule_pack_path, admit)` in the trusted
   operator process. The MCP caller cannot supply these arguments. The POSIX
   adapter uses the existing native worker entry point for fixed OCEAN
   invocations. It requires a compatible operator runtime and an authenticated
   worker binding. The legacy guest interpreter cannot import the host models.

## Admission and evidence

The site provides `admit(intent, deadline, disk_bytes)`. This context manager
checks the service's durable intent against the approved scope, expected layout
digest, operation and revision. It owns the exclusive retained worker lock and
reservation session through both programs. It must check expiry, live identity,
library mappings, resource limits, disk floor and free space. Use a private
fresh working root and an enforced quota covering both OA and job output.
Enforce read-only protection for dependencies and previous revisions. Never
supply a permissive fallback when admission or confinement is unavailable.

The context yields a `CopyJob` containing the admitted session, native
`EdaWorker`, bindings, working root and independent `observe()` callback.
Recheck the lock, grant and installed runtime on each observation. Measure the
live source, schematic, technology, protected dependencies and earlier revisions.
Reject stale bindings, recovery files, unexpected aliases and locks. For
`layout_tree_sha256` return null only for a fully absent destination cell.
Report total job quota and charged use, including output from previous launches
within this admission. Preserve evidence and account for partial writes on
every exit.

The writer creates the complete inventory in a fresh target. A separate
read-only program opens the saved view and compares each object with the plan.
Only the selected destination and protected dependencies appear in the job
library map. Independent rechecks use the same read-only path and require the
view tree to remain unchanged. No automatic cleanup, overwrite or retry is
available. Reconcile any uncertain outcome through its original receipt.
Verify ordinary library-browser resolution and the retained cell views before
handover. Copy verification alone supplies no DRC or LVS evidence.
