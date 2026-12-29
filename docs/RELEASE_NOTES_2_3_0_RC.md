# 2.3.0 release candidate notes

**Unpublished candidate. Experimental personal VM mode is disabled by default.**

See [changes since 2.2.0](releases/2.3.0/RELEASE_NOTES.md),
[installation and rollback](releases/2.3.0/INSTALL.md) and
[qualification status](releases/2.3.0/QUALIFICATION.md). The separate
[personal VM profile](PERSONAL_VM.md) offers experimental
[drawing](EXPERIMENTAL_DRAWING_PLAN.md), DRC, LVS and reporting through
a registered site adapter.

## Earlier trials and their limits

Earlier trials covered particular layouts, installations and report formats.
Their original records retain that scope. They do not qualify the installed
2.3.0 candidate or extend its supported features.

## Registered workflow

- Start from an empty layout, mirror the registered device, create pins and
  labels, save a fresh revision and compare the independently reopened view.
- Bind each DRC or LVS result to the exact revision, reviewed deck, runset
  and rule pack. Read multiple DRC markers with geometry and object references.
  An unsupported or incomplete result stops the run.
- A person or agent reviews the violation type and location or the named
  mismatches, decides what to change and submits a complete revised plan.
  Preserve the failed copy. Reopen the new copy independently, enforce
  mandatory placement checks and repeat DRC and LVS on that revision.
- Back up the source and library definitions before changes. Check fingerprints
  and monitor cumulative space, counts and wall time throughout the campaign.

## Limits and rollout

Automatic DRC/LVS repair (including shorts, via errors, opens and spacing
violations), wire current-capacity verification, parasitic extraction (PEX)
and post-layout simulation are unsupported in 2.3.0. Minimum geometry checks
alone cannot establish wire or via capacity.

Retain the original 2.2.0 wheel, matching runtime lock, configuration and
evidence. Use a separate environment for the experimental profile. To revert,
stop at a job boundary, disable the profile, restore the prior wheel and lock
and verify the ordinary CLI, tool schemas and retained state. Keep all campaign
records. The [transition check](../scripts/verify-version-transition.py)
exercises upgrade, rollback and reinstallation with synthetic state.

This is a candidate for review. Release requires review of the installed
trial record, compatibility checks, outstanding qualification gaps and
explicit final approval.
