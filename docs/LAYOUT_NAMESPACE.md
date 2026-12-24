# Check the private worker's mount and quota boundaries

The [Linux observer](../src/cadence_mcp_bridge/_layout_namespace.py) supplies
two live measurements for the site used by the [copy service](LAYOUT_OWNED_EDITS.md)
and [verification service](LAYOUT_ASSURA_GUEST.md). It has no network protocol,
installer, quota setter, elevated command or launch path. It returns
`admission=False` on every successful observation.

## Site setup

The administrator must provision a private process and mount namespace, a
dedicated unprivileged worker identity and an exclusive ext3 or ext4 volume
with kernel-enforced user quotas. Keep privileged handling with the supervisor.
Never expose its device or authority to the child. Keep source data, libraries,
prior copies and executables read-only. The supervisor verifies complete
dependency coverage, ownership, absence of other writable handles or aliases,
device identity, namespace lifetime, and the inherited descriptor, socket and
device allowlists. Mount metadata cannot establish these properties alone.

Expose a single private writable job subtree. Keep the fresh copy when
creating it, job data, child logs, home, caches, crash dumps and temporary
files inside that boundary. A separate reopen job sees the saved copy
read-only. Preserve the ordinary session mapping to the same retained objects.
Pin the namespace's full mount table after trusted setup, before untrusted
inputs or programs can run.

1. Inside the isolated worker call `observe_namespace` with the operator's
   worker UID and GID, the job root and its pinned device and inode pair,
   the complete protected path-to-identity mapping, and a live guard. The
   guard must verify continuing exclusive custody and deadline and return
   `None`. The observer reads credentials and the private
   [mount table](https://man7.org/linux/man-pages/man5/proc_pid_mountinfo.5.html).
   It rejects unexpected propagation, repeated targets, an additional writable
   mount, overlapping origins on the work volume, mount changes, unprotected
   inputs, supplementary groups and retained effective or permitted capabilities.
2. In the supervisor call `observe_quota` on the independently pinned block
   device for the exact same exclusive worker. It performs a read-only
   [quota query](https://man7.org/linux/man-pages/man2/Q_GETQUOTA.2const.html)
   and checks both bytes and inodes. Bind the sealed pre-job usage before
   assigning incremental limits. These limits are the smaller of the remaining
   authorized resources and the actual job allocation, rounded down as needed.
   An unlimited, missing or changed limit stops the operation.
3. Compare both observations against the same sealed job, worker UID, device,
   mount digest, scope and operation under the existing exclusive lock.
   Authenticate the channel between the supervisor and worker. Run these
   checks before admission, around each child and at handover. Never accept
   readings from the client or substitute a previous observation. Validate
   persistent enforcement independently using a confined multi-file and
   multi-process refusal test with dummy data before connecting a real design.
4. The UID delta checks the scope of the quota. It cannot establish cumulative
   retention cost. Preserve the [full inventory](LAYOUT_OCCUPANCY.md), disk
   floors, outstanding commitments, intent records and a separate accounting
   of actual growth including failures, journals and filesystem overhead.

This observer intentionally rejects more complex mount layouts. A mount
with unknown optional tags or escaped names, a writable system mount,
a shared volume without verifiable hard quotas or missing protected inventory
cannot be accepted. It does not grant permission to alter a shared filesystem.

Run `python -m pytest tests/unit/test_layout_namespace.py` for synthetic kernel
records and refusal scenarios. No real mount or device is needed.
