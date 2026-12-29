---
name: layout-repair
description: Run an approved experimental single-user VM MOS layout campaign through the six cadence_personal MCP tools. Use for copy-only placement, Assura checks, bounded repair or an authorized stopping control.
---

Read [setup and limits](../../../docs/PERSONAL_VM.md). Use this skill only in a
user-enabled personal session. Leave the ordinary bridge unchanged. Keep the
registration and all evidence private.

1. Call `cadence_personal_inspect`. Match the source, maximum revisions, checks,
   time, disk, repair limit and controls to the user's grant. Check that the
   user accepted unverified current capacity. Require a fingerprinted source snapshot, local rule bindings and reviewed via geometry for two-plane work. Resolve missing design inputs
   with the user. Never infer a process value.
2. Reconcile the last operation with `cadence_personal_status` and
   `cadence_personal_result`. Wait for a pending operation. Stop on unresolved
   history, failed protection, unreadable results, missing license or changed
   registration. Never replace a spent operation with a fresh ID.
3. For each authorized new operation use a unique UUIDv4 and the latest
   inspected target. In place, repair, blind or limit phases use
   `cadence_personal_apply`. For DRC, LVS and either repeat phase use
   `cadence_personal_verify`. The server selects the only legal action.
   Poll status, fetch the result and inspect again before advancing.
4. Confirm independent reopen and mandatory checks. For blind controls, record
   commitments and the solver digest. Never provide the solver with injection
   details, clean geometry, prior plans, suggested values or a replacement
   rule pack. Preserve regressions and stop instead of editing around them.
5. Report each revision, markers and named mismatches, repair input categories,
   mandatory findings, both final checks, usage and preservation evidence.
   A stopped negative control with residual violations remains a failing
   layout. Keep current capacity explicitly unverified.
6. If the user requests an early stop, let the in-flight job finish under
   its existing guard and call `cadence_personal_stop` at the next boundary.
   Never edit the source, sizing, deck, runset, waivers or counters.
