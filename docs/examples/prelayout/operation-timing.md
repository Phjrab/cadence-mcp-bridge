# Measuring fixed transport and native stages

The campaign CLI returns a `transport` object for `run` and `advance`. The isolated stdio tool `cadence_prelayout_advance` exposes the same fields. Use the same campaign inputs, native catalog and checkpoint as the original run. Reading this object adds no remote call.

`fixed_calls` counts successful OS launches of the SSH client or a local fixed helper, including launches that later fail. `fixed_wall_ns` includes startup, traffic, remote work, waiting and collecting output. `payload_bytes` counts submitted request buffer lengths and the stdout/stderr bytes collected on return. Each launch has one outcome, so a second lookup is separately visible in the call count. The transport stores no command arguments or payload content.

For a service that owns an isolated provider call, use the same context directly.

```python
with trace_fixed_calls(meter) as trace:
    result = await provider_call()
transport = trace.snapshot()
```

A newly enrolled stock worker can collect more detail by wrapping its existing invocation with `_prelayout_guest_timing.observe_worker(worker, operation_id, plan_sha256)`. The caller must own that worker instance exclusively. Persist the yielded report in the operation's existing evidence channel and bind its byte digest to the operator receipt. At the host, call `trace.include_guest_timing(raw, expected_sha256=receipt_pin, operation_id=operation_id, plan_sha256=plan_sha256)`. The host checks the byte and operation identities and counts each operation once.

The guest reports elapsed copy/snapshot time, verified copied bytes and directly observed snapshot leaf bytes hashed. Snapshot byte counts cover successful explicit snapshots. Internal hashing within a copy is outside that counter. For netlisting, Spectre and extraction, each event gives the stage name, whether the process launched, its observed lifetime including polling, total stage time and outcome. Separate OCEAN startup and solver-kernel timings are unavailable. Programs enrolled without the observer return `guest_stage_timing: null`.

Run `python -m pytest -q tests/unit/test_prelayout_timing.py` to exercise the transport, the original worker's process boundary with a local test executable, and the receipt join.
