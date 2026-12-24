# Read-only storage checks for layout repair

The operator needs a complete measurement of both retained job trees and any other charged storage before starting a native [repair session](LAYOUT_REPAIR.md). Earlier jobs, failed operations, old reservations and owned libraries remain in place. An unknown measurement stops work.

## Diagnosing a traversal refusal

The original confirmed worker traverses both job trees against one node budget. Hitting it during the first tree leaves the second tree unmeasured. A depth violation can produce the same message. Compare the first refusal with the installed traversal policy under the existing lock. Record the root category, count and depth, without disclosing paths or contents. A filesystem free-space reading cannot resolve missing coverage.

The separate [observer](../src/cadence_mcp_bridge/_layout_occupancy.py) streams at most 4,096 entries per page. It retains traversal state across page and root boundaries. Each complete pass has a finite 32-page limit. Directory width, depth, live name storage and the caller's process deadline have independent bounds. The old admission and cleanup limits are unchanged. Do not catch a refusal by an installed worker and use the observer to approve that operation.

## Operator integration

1. Pin the observer, the existing read-only storage API and the registered root through the site's trusted runtime. Keep the process watchdog, operator lock, named lock identity, admission and retained ledger protections in force. MCP cannot supply paths, executable text, limits, counters or survey results.
2. Under that lock, call `measure(storage, managed_root, guard)`. The guard must check the deadline, continuing lock ownership and registration and ledger pins. It returns `None` on success and raises on uncertainty. Call the observer afresh before and after each operation. The result contains no names. A stored report is evidence of a past observation only.
3. The observer uses descriptor-relative opens without following links. Both root directories contribute their own allocation. Logical bytes count regular files. Allocated bytes count filesystem blocks for every entry, including directories. Count each hard-linked name as the original storage worker does. This conservative sum can exceed unique physical blocks.
4. Each pass binds traversal order, names, metadata, block counts and directory sizes into page hashes. Both complete passes must agree. Missing entries, unsupported objects, expired guards, invalid page coverage or changed measurements produce no usable total. Only the host may validate the returned mapping as `JobInventory`. The report always carries `admission=false`.
5. Measure separately charged libraries, journals and other retained material from the approved inventory under the same lock. Resolve aliases and overlaps against registered job roots. Count storage already inside a job tree once. Refuse unresolved coverage or any change to protected prior work.

Populate `DiskObservation.retained` with a [RetainedUsage](../src/cadence_mcp_bridge/layout_repair_disk.py) using the two-root measurement, current cumulative ledger reservation, **active** policy ceiling and independently measured bytes outside the trees. Supply the retained size of owned libraries within job trees as `owned_in_jobs_bytes` after confirming membership. Use zero only for a confirmed empty set. A hypothetical budget increase cannot be included. Preserve the policy and historical anchors across both observations.

The cumulative capacity check takes the larger of logical occupancy, allocated occupancy and prior ledger reservations plus retained layout job and nested owned-library allowances. The latter preserves the existing conservative reservation check. Outside storage is then added once. The physical report lists nested libraries separately without adding their bytes a second time. The physical check subtracts the disk floor and other outstanding promises from free space. Both checks and the independent campaign limit must fit the proposed operation. Charge only the measured campaign growth, including retained failures. No tool can grant an increase, waive a failed check or consume a preflight receipt as authorization.

## Reproduce offline

Run `python -m pytest tests/unit/test_layout_occupancy.py tests/unit/test_layout_retained_usage.py tests/unit/test_layout_repair_disk.py` in the development environment. The virtual large-tree example exceeds the old aggregate budget, proves that the old worker still rejects it and obtains two equal read-only observations. Other cases cover boundaries, sparse allocation, multiple hard links, drift with identical byte totals, loss of the guard, and incomplete or inconsistent inputs.
