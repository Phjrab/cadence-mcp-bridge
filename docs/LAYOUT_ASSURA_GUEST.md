# Assura through the legacy worker

Use [GuestAssuraRunner](../src/cadence_mcp_bridge/layout_assura_guest.py)
with a trusted execution context and a private resolver for the single
approved revision and profile. It implements the same `run` method as the
[local POSIX worker](LAYOUT_ASSURA.md). The host uses Python 3.12 or 3.13.
The isolated [guest asset](../src/cadence_mcp_bridge/_assura_worker.py)
uses Python 2.6-compatible syntax and the existing native EDA process manager.

Tests cover a simulated exchange and legacy syntax screening on the host.
Actual interpreter compatibility, tool behavior and native reports remain
unqualified. Nothing here installs a worker, creates a grant, changes an
existing registration or provides an automatic fallback.

## Operator provisioning contract

1. Select the independently approved execution context. Register a
   `GuestRoute` for each admitted binding with the context and authority
   digests, exact profile, immutable layout digest, protected dependency
   digest and occupied rectangles from the independently reopened layout.
   The registration includes separate SHA-256 pins for the Assura executable,
   reviewed run file, exporter, site module and worker. Keep the same deck,
   options, effective device parameters and schematic throughout the repair.
2. Pin `paths_sha256` to the private mapping of `root`, `engine`, `rsf`,
   `exporter`, `deck` and `options`. The root is a dedicated private job parent.
   Keep assets outside that root. All mappings must be absolute direct paths.
   Digests of JSON use sorted keys, compact separators, ASCII escaping and the
   validated model's defaults. `route.scope()` replaces the extent array with
   its digest. Verify that the site independently produces the same scope.
3. Provision the reviewed immutable pair under the operator runtime in
   `assura-runtime/<route.sha256>`. Use `guest_asset()` for `worker.py`
   and the separately protected site integration for `site.py`. Keep each
   under 256 KiB. Both hashes are verified before either module executes.
   The site must check its own runtime, dependency closure, approval record,
   existing reservation ledger and live identity. No site module is shipped.
4. The service journals a one-time attempt before dispatch. The fixed SSH
   transport sends only a canonical request, scope digest and reducing
   resource limits. Its existing exchange ceiling is 60 seconds. The worker
   receives the remaining window less one second for transport and at most
   the approved remaining disk bytes. Enforce the earlier absolute expiration
   independently at the site, including setup, process cleanup and retention.
   Resolve transport loss by the original operation ID only.

## Private site adapter

Expose `admit(packet)` as a context manager. Validate the request independently
against the registered owned revision and approval before reserving anything.
For LVS verify current clean DRC on this exact revision. Enforce the same lock,
budget, process isolation and hard quota as the [local worker](LAYOUT_ASSURA.md).
Preserve irreversible intent and partial results across failures. Yield an
object with these members under the retained resource lock.

| Member | Contract |
| --- | --- |
| `scope`, `paths` | Independently resolved registered scope and private mapping. No caller-provided routing. |
| `session`, `eda` | Existing active reservation session and authenticated EDA worker with process-group and live occupancy guards. |
| `observe()` | Fresh binding, layout digest, profile, protected tree digest and reopened extent digest using the corresponding scope keys. Also return OS-enforced `hard_quota_bytes` and charged `used_bytes` for this job. |

The entry checks all pins and measurements before launch and after each child.
The exporter runs in the fresh operation directory and must produce the
[reviewed summary](LAYOUT_ASSURA.md#qualify-an-exporter) in ASCII JSON,
up to 700 KiB before transport encoding. The host verifies the request and
summary hashes, quota evidence, verdict, counts, names and coordinates. It
associates markers using the exact pinned inventory. A partial output, altered
pin or unsupported dialect leaves the job unverified. No raw engine log or
operator path belongs in an MCP result.
