# Admission for a separately registered layout worker

This optional guest gate serves the [owned copy](LAYOUT_OWNED_EDITS.md) and
[Assura](LAYOUT_ASSURA_GUEST.md) entries. It leaves the installed native gate,
its aggregate traversal refusal, all existing workers and their registrations
unchanged. Use it only for a new, independent approval. A failed operation on
an older worker remains failed. Never retry it through this route.

## Packaging and trust

The host's `layout_site_admission.guest_asset()` returns a single deterministic
Python 2.6 source asset. The exact [scanner](LAYOUT_OCCUPANCY.md) precedes
the gate in that asset. The fragment alone is incomplete. Pin the combined
bytes and the matching storage dependency in the reviewed private site
loader. Verify the entire dependency closure, activation history, revocations,
registered operator identity, source and scope before use. The loader must
execute the authenticated bytes in an isolated namespace and retain the
existing native runtime's verified `ConfirmedGate` and `EdaWorker`. It must
never patch or intercept an existing gate's `occupancy` or `check`.

Bind the private `site.py` entry to the verified class as follows.

```python
admit = LayoutAdmission(gate, resolve).admit
```

This binds the context manager used by the two fixed guest workers. No new
MCP argument, installation tool, command or authorization provider is added.
Use the existing host `DiskGuard` and complete `RetainedUsage` observations
as well. Coordinate its operator lock with the guest. Only the guest opens
the retained runtime's existing `ReservationSession` for this exchange.
Opening that same exclusive lock again in the host can deadlock.

## Private site contract

`resolve(session, packet)` runs under that session. Perform read-only
resolution and independently verify the entire worker request, one-time
operation identity, authority, expiry, control position, immutable source,
protected layout history, device parameters, fixed verification options,
replay status, remaining attempts and shared budgets. Require fresh matching
DRC before LVS. Reject an incomplete inventory, ambiguous past outcome,
missing hard quota, changed mount, unconfined write or untrusted runtime.
Do not start a process, allocate output, extend a deadline or reserve bytes
during resolution.

Supply the existing guest job members `scope`, `paths`, `session`, `eda` and
`observe()`. For copies also supply `cds`, `job_id` and `render(read_only)`.
The existing workers still check their independent bindings and use the
retained process manager. Add the following private members.

* `policy` is the immutable operator projection described below.
* `guard()` checks current authority, installation, deadline, historical
  fingerprints, source protection, hard quota and write isolation. Include
  all private staging locations and verify every path remains on the approved
  filesystem. Raise on any uncertainty. On success return a dictionary with
  exactly `history_sha256`, `siblings_sha256`, `additional_reserved_bytes`
  and `hard_quota_bytes`. Report fresh measurements. The first three must
  equal the projection, and the enforced quota must equal the operation's
  reduced disk bound. The check must tolerate only this operation's own
  authorized append. The worker's `observe()` must agree about the quota.
* `begin()` atomically claims the authenticated one-time intent after the
  first complete capacity check. Return `None` on success. A duplicate,
  rejected or interrupted claim cannot finalize an existing record.
* `finish(success, measured_delta)` durably accounts for the actual measured
  increase, including failures and overruns. Return `None` on success.
  A missing delta means unresolved usage. Stop the campaign for independent
  reconciliation, preserving every partial result. A lost lock or interrupted
  process can leave just the initial intent. Recovery must also stop there.
  The finish record must add no unmeasured allocation. Use an independently
  protected journal with already measured slots and fixed allocation. Cover
  all growing files and journal setup in the campaign inventory.

### Required policy fields

All digests use lowercase SHA-256. Hash JSON with sorted keys, compact comma
and colon separators, ASCII escaping and no nonfinite values. Supply strict
nonnegative integers for counts and byte fields. Every value comes from the
authenticated site, independent of MCP input.

| Field | Registered meaning |
| --- | --- |
| `scope_sha256`, `authority_sha256` | Exact worker scope and independent approval |
| `runtime_sha256`, `resource_domain_sha256` | Retained active native manifest and sealed domain |
| `ledger_sha256` | Digest of the array of sealed identity manifest, effective policy, counter and audited intent/receipt pairs sorted by intent operation ID |
| `history_sha256` | Immutable prior campaign history across all controls, including failures |
| `siblings_sha256`, `additional_reserved_bytes` | Other commitments and remaining promises outside the audited reservation records |
| `campaign_limit_bytes`, `max_job_bytes` | Overall approval ceiling and independent per-exchange maximum |
| `prior_used_bytes` | Verified cumulative retained usage at entry including staging, journals and previous attempts |
| `expires_unix` | Earlier absolute end of the approval and shared campaign |
| `volume_bytes` | Zero on the managed filesystem or the independently verified full capacity of a dedicated campaign device |
| `trees` | Complete list of distinct pairs of role and absolute registered directory, bounded to 256 roots |

All supplemental directories must exist beneath the managed root. Supply one
`campaign` directory disjoint from both historical job trees. Every writable
job parent, private stage and owned copy must be a strict descendant.
Use `outside` for each other charged directory outside those two trees and
`owned` for registered owned directories inside them. Reject overlapping
supplemental roots. The operator must verify coverage, ownership, mounts,
aliases, direct ancestors, absence of concurrent writers, historical
integrity and OS confinement independently. Reject unmeasurable backing
storage, shared campaign devices and nested or aliased mounts. This gate
performs no mount, quota, permission or installation operations.

## Live checks and accounting

The existing named session spans all observations, the one-time intent,
every child and final accounting. Before the intent, before yielding the
job, immediately before each child launch and on exit, the gate measures
both complete historical trees twice. It also performs two equal passes
over the supplemental inventory with one shared additional traversal budget.
Each traversal uses up to 32 pages of 4,096 entries. Directory width, depth
and live-name bounds remain 8,192, 16 and 32,768. Each page checks custody,
activation, the counter and the remaining deadline. Full audited ledger,
sealed identity and effective policy checks bracket each inventory. The
historical job hashes, supplemental history and filesystem identities must
remain unchanged. Cached observations have no input slot.

The active ceiling covers the larger of logical bytes, allocated bytes and
retained ledger charges plus layout jobs and nested owned allowances.
External directories, campaign usage and additional commitments also count.
Physical headroom preserves the registered byte and percentage floors and
every audited reservation as outstanding under the retained policy. The
destination filesystem must keep its own floor as well. On the managed
filesystem campaign use sums each entry's larger logical or allocated
size. On a separate exclusive device the gate charges full capacity less
free blocks, including filesystem overhead, plus logical sparse excess.
Neither the requested maximum nor unused capacity is booked as spend.
Unknown or decreasing cumulative use stops admission. The site must also
maintain a live hard limit and an independent process watchdog throughout
each child and cleanup. A failure after launch cannot refund its growth.

## Offline coverage and remaining qualification

Run `python -m pytest tests/unit/test_layout_site_admission.py` with the
repository test environment. Mocked workers exercise both guest protocols,
a large virtual tree, an unchanged older refusal, one-time admission,
resource pressure, custody drift and post-failure accounting.

Before real use the operator still needs a separately reviewed registration,
private authenticated loader, resolver and durable journal, exclusive
storage and mount proof, physical source protection, hardware-enforced or
OS-enforced quotas, bounded timing and live Python 2.6 qualification. Confirm
that every full scan, child and cleanup fits the approved transport deadline.
The synthetic tests provide no execution approval or installed-worker result.
