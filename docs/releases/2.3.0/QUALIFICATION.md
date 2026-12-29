# 2.3.0 candidate qualification

**Pending.** This checklist describes the required evidence for this build.
Earlier release results and individual site trials retain their original
scope. No field result is asserted for this candidate.

| Check | Evidence to review |
| --- | --- |
| Package identity | Match project, runtime, lock entry, wheel metadata and installed CLI to 2.3.0. Verify the independently approved manifest and all eight payloads. |
| Host compatibility | Use the [transition verifier](../../../scripts/verify-version-transition.py) with the verified 2.2.0 and candidate wheels and their matching runtime locks. Check upgrade, rollback and restoration in a new workspace. Compare all 93 default declarations, CLI settings and synthetic journal replay. |
| Operator setup | Check a fresh synthetic profile and an existing context. Reject inconsistent paths and manifest bindings. Confirm that checking or exporting settings leaves prior state intact. |
| Experimental layout | Check that personal VM mode is off by default. Exercise the isolated profile with synthetic data. Confirm refusal of missing bindings, mismatched frames and unsupported reports. |
| Installed site | Separately verify the exact installed build, registered operator context and approved client. Record any untested workflows or unavailable prerequisites. |
| Layout evidence | Bind each report to its saved revision. Confirm independent reopen, mandatory placement checks and DRC and LVS twice on the same revision before recording completion. |

Host checks cannot establish native execution, current capacity, extraction
accuracy or support for an untested process or client. Keep private evidence
outside public artifacts. Publication requires separate approval of the
exact candidate and its records.
