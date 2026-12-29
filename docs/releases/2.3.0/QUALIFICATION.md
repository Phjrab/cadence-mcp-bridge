# 2.3.0 candidate qualification

**Pending.** This checklist describes the required evidence for this build.
Earlier release results and individual site trials retain their original
scope. No field result is asserted for this candidate.

| Check | Evidence to review |
| --- | --- |
| Package identity | Match project, runtime, lock entry, wheel metadata and installed CLI to 2.3.0. Verify the independently approved manifest and all eight payloads. |
| Host compatibility | Use the [transition verifier](../../../scripts/verify-version-transition.py) with the verified 2.2.0 and candidate wheels and their matching runtime locks. Check upgrade, rollback and restoration in a new workspace. Compare all 93 default declarations, CLI settings and synthetic journal replay. |
| Operator setup | Check a fresh synthetic profile and an existing context. Reject inconsistent paths and manifest bindings. Confirm that checking or exporting settings leaves prior state intact. |
| Experimental layout | Confirm that drawing, DRC, LVS and reporting are off by default. Check that neither the ordinary nor the opt-in catalog offers automatic repair. Exercise the isolated profile with synthetic data. Confirm refusal of missing bindings, mismatched frames and unsupported reports. |
| Installed site | Separately verify the exact installed build, registered operator context and approved client. Record any untested workflows or unavailable prerequisites. |
| Layout evidence | Bind each report to its saved revision. Confirm independent reopen, mandatory placement checks and DRC and LVS twice on the same revision before recording completion. |

Check discovery separately with and without a registered drawing. The
[offline adapter](../../../examples/personal_vm/README.md) allows inspection
only for this exercise. Require a validated `drawing` and grant `controls`
set to `none` for drawing inputs, preview and draw. Confirm that the first
copy requires a complete plan through
`cadence_personal_draw(operation, target, plan)`.

## Required report and redraw check (pending)

1. Use an approved test cell with one deliberate violation. Record its expected
   type and location independently. Require a completed DRC report with one
   matching finding on the saved revision. Preserve the copy and its report.
2. Have a person or agent read the report, decide the change and submit a
   complete revised drawing plan for a fresh copy. Keep the schematic, rules
   and verification options fixed. Check the independent reopen.
3. Require zero DRC violations and an LVS match, then repeat both checks on
   that same new revision. Confirm all mandatory placement checks. Missing or
   ambiguous evidence leaves this check pending.

Automatic DRC/LVS repair, wire current-capacity verification, parasitic
extraction and post-layout simulation are unsupported in 2.3.0. Host checks
cannot establish native execution or qualify an untested process or client.
Keep private evidence outside public artifacts. Publication requires
separate approval of the exact candidate and its records.
