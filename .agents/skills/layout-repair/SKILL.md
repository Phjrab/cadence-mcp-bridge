---
name: layout-repair
description: Review an approved experimental layout report, locate supported violations and prepare a revised drawing plan for a fresh copy. Automatic DRC/LVS repair is unsupported.
---

Read [setup and limits](../../../docs/PERSONAL_VM.md) and the
[drawing workflow](../../../docs/EXPERIMENTAL_DRAWING_PLAN.md). Use this
skill only in a user-enabled personal session. Drawing, DRC, LVS and
reporting are experimental and off by default. Keep the registration and
evidence private.

1. Call `cadence_personal_inspect()`. Check the source, phase, time, disk,
   revision and check limits. Confirm destinations with the operator. Require
   measured inputs and reviewed rule bindings. Never infer a process value.
2. Reconcile prior work through `cadence_personal_status` and
   `cadence_personal_result`. Wait for pending work. Stop on uncertain
   history, missing evidence or changes to protection or registration.
   Never replace a spent operation with a new ID.
3. Require a registered `drawing` and grant `controls` set to `none`. Stop if
   any drawing tool is missing. In `place`, read `cadence_personal_drawing_inputs()`
   and preview the complete plan with `cadence_personal_preview(target, plan)`.
   The first copy requires `cadence_personal_draw(operation, target, plan)`.
   Use the latest inspected target and a fresh UUIDv4 for each new operation.
   Poll and check the independent reopen and mandatory placement findings.
4. Use `cadence_personal_verify` for each permitted DRC or LVS check. Poll,
   read the result and inspect again. Report violation types and locations
   from supported markers and identify named LVS mismatches. Stop on
   ambiguous evidence. Preserve all reports and copies.
5. A person or agent decides how to revise the plan. In the `repair` phase,
   preview the complete revised plan and submit it with the same draw tool
   for a fresh copy. Respect any stop reason. Restart checks at DRC.
   Require zero DRC violations and an LVS match twice on the same revision.
   Keep the source, device parameters, decks, options and counters intact.
6. Report revisions, findings, checks, usage and preservation evidence. For a
   requested early stop, let the active job finish under its guard and call
   `cadence_personal_stop` at the next job boundary.

The bridge does not correct shorts, via errors, opens or spacing violations
automatically. Wire current-capacity verification, parasitic extraction and
post-layout simulation are also unsupported.
