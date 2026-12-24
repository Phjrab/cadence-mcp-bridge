# Validate a reader with three owned inverter controls

[The comparison module](../src/cadence_mcp_bridge/layout_assura_controls.py)
lets the operator collect a reference set before a candidate reader exists.
It needs no pre-existing vendor examples. It has no dispatch, installation,
release or MCP entry point. The unit tests use invented bytes only.

## Before the first copy

First [reconcile the runtime and check the copy registrations](LAYOUT_COPY_REGISTRATION.md).

1. Use the existing [campaign approval](LAYOUT_REPAIR.md), site lock, storage
   history, deadlines and hard limits for all three controls. Every copy and
   verification consumes its ordinary allowance, including failures. Protect the
   source, previous copies, schematic, device sizes, layer map, decks and options.
   The setup must already support isolated native execution, independent reopen,
   the fixed reference export and read-only retention. Stop if any guard fails.
2. Choose an independent, reviewed reference route for the installed engine.
   For example, a fixed site adapter can use the installed vendor reporting
   interface to read the completed job and reconcile both native files. Verify
   the exact exporter, reporting utility and installation through site custody.
   Only the reference route may supply the [fixed worker](LAYOUT_ASSURA.md)
   with a summary during collection. A missing route blocks native acquisition.
   An untested candidate must never decide whether LVS may start.
3. Seal a private `ControlSeries` covering the common campaign, installation,
   reference reader, profiles, exact placements, expected observations and
   five unique operation IDs. Use three distinct grants and workspaces under
   one shared ceiling. Keep the same source, devices, analog intent and
   current policy. Document the isolated geometry change for each fault.
   Determine the spacing rule, layer, DBU box, involved objects and expected
   disconnected name sets independently before running. Unknown expectations
   stop the comparison. Do not infer expectations from the result being tested.

## Collect once through the protected worker

Use the initial owned revision of each control. Retain complete detail and
summary bytes in original order under the operation ID. Keep the native files
private. Call `check_reference(series, archive, count)` after each step with
the number of captures so far. It checks every preceding link again. If a
capture is uncertain, stop and preserve the same ID for inspection.

| Step | Copy | Check and roles | Independent observation |
| --- | --- | --- | --- |
| 1 | Baseline | DRC, `.err` and `.sum` | Zero findings |
| 2 | Baseline | LVS, `.cls` and `.csm` | Exact match on the same revision |
| 3 | Spacing | DRC, `.err` and `.sum` | Exactly the predeclared marker and related IDs |
| 4 | Disconnected | DRC, `.err` and `.sum` | Zero findings |
| 5 | Disconnected | LVS, `.cls` and `.csm` | Exactly the predeclared nets, devices and pins |

The reference must read observed top identities, units, enabled checks,
completion and uncapped counts from the job. Reject partial, filtered,
truncated, waived, ambiguous or stale results. Reconcile names by category
and markers against the independently reopened extent inventory. The
reference summary must satisfy the strict `AssuraExport` schema. Preserve the
job receipt, both file hashes, reference summary hash, request, installation
identity, measured usage, hard quota and reopened inventory digest. A spacing
error remains an error. Never run LVS on the violating copy.

## Authenticate the archive

The private operator implements `Archive` under the site lock. Fetch pins from
the protected journal independently of the retained payload store. Use
`canonical_digest` for typed models and SHA-256 of the original bytes for
file hashes. Check source and registration preservation on every read.

- `series_pin()` returns the original series commitment.
- `completion(id)` authenticates the unique successful site receipt and
  matching capture for that operation. It returns a `JournalEntry` including
  the digest of `Reopened` from the saved copy. The native worker share
  excludes the quarter of the check allowance reserved for each reopen.
- `read(id)` reads the sealed bytes without following links or dispatching a
  tool. Verify file role, freshness, identity and stability before and after
  bounded reads. Each raw role is limited to 16 MiB and each normalized
  reading to 700 KiB. Missing, empty, identical duplicate pairs or ambiguous
  provenance require investigation. Never change the originals to distinguish
  two reports. Each capture links to the digest of the preceding seal.
- `replay_pin()` is needed only for the second phase. It authenticates a
  separate `ReplayPlan` with the series digest, the five ordered capture
  digests and the candidate implementation digest. Never rewrite a capture
  when testing another candidate.

## Replay without another engine run

A complete first phase reports `REFERENCE_ONLY`. Separately pin a candidate
and use `compare_controls(series, archive, reader)`. It revalidates the full
archive before decoding any candidate input. The operator's `Reader` adapter
must isolate the candidate from the reference, control names, project data,
network, settings, and expected findings. Use opaque operation and workspace
IDs. Pin all dependencies and enforce process deadlines and memory limits
outside Python. Only pass the fixed request and the two immutable byte
strings. The adapter validates the reader identity on both sides of replay.

The candidate must return its own normalized reading. It must explicitly
reject missing, interchanged, truncated and cross-job roles with
`UnreadablePair`. Crashes, arbitrary exceptions and timeouts fail comparison.
Both decoders must agree with the sealed expectation. All-five agreement
reports `FIVE_PAIRS_AGREE` and binds the candidate reading digests. This
evidence cannot authorize execution, turn a failed control into a pass or
substitute for a native receipt.

Resume each repair only through the original journal and within its original
remaining limits. Preserve all controls and repair only on new revisions.
Require mandatory analog checks and fresh final DRC and LVS on each final
copy. Use those fresh outputs as independent follow-up cases for the pinned
reader. An expired campaign stays expired. Do not change readers mid-job or
credit retrospective replay as a new verification.

Run `python -m pytest tests/unit/test_layout_assura_controls.py` for the
offline reference, damaged-role, integrity, isolation and replay scenarios.
