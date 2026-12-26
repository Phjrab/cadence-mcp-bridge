# 2.3.0 release candidate notes

**On hold · experimental personal VM mode · disabled by default**

The review branch adds registered multi-device placement, two-layer
routing, vias and body-contact supplements. The verified subset is listed
below. Other circuit topologies and repair classes require native trials.

The ordinary bridge keeps its existing commands, settings and isolation
requirements. A separate [personal VM profile](PERSONAL_VM.md) exposes six
MCP tools for an operator-registered single-user installation. It requires
explicit local opt-in, a reviewed site adapter, approved rule data and a
finite grant. No installation data ships in this repository.

## Scope of validation

Prior controlled VM trials covered **GPDK090, Assura and a transmission
gate**. The demonstrated repair subset is **spacing, area and opens on
single-layer rectangular wiring**. Results apply to the observed report
formats and the registered device pair only.

An installed candidate used the public MCP tools to build an **inverter**
from an empty layout with a global ground label, a body-contact supplement,
Metal1, Metal2 and vias. The same saved revision passed DRC, LVS and
mandatory placement checks twice. A blind Metal2 open passed DRC and
failed LVS. The frozen solver extended one wire and the repaired copy
passed both checks twice with no mandatory placement failures.

The separate spacing control stopped because it produced no Assura DRC
marker. It provides no evidence of autonomous spacing repair on this
two-layer layout. Qualification of each installed candidate through the
public MCP interface remains a separate release gate.

- Start from an empty layout, mirror the registered device, create pins and
  labels, save a fresh revision and compare the independently reopened view.
- Bind each DRC or LVS result to the exact revision, reviewed deck, runset
  and rule pack. Read multiple DRC markers with geometry and object references.
  An unsupported or incomplete result stops the run.
- Recheck after each proposed edge edit. Preserve earlier copies, enforce
  mandatory placement checks and require final DRC and LVS reconfirmation.
  A blind control and a single-edit stopping control are available by grant.
- Back up the source and library definitions before changes. Check fingerprints
  and monitor cumulative space, counts and wall time throughout the campaign.

## Limits and rollout

Only the blind inverter open above demonstrated autonomous repair on a
two-layer layout. Short repair, via repair and OTA layout remain unverified.
**Current capacity is unverified**, including in the inverter trials.
Minimum geometry checks alone cannot establish current or via capacity.
Additional spacing optimization and rule review are deferred.

Retain the original 2.2.0 wheel, matching runtime lock, configuration and
evidence. Use a separate environment for the experimental profile. To revert,
stop at a job boundary, disable the profile, restore the prior wheel and lock
and verify the ordinary CLI, tool schemas and retained state. Keep all campaign
records. The [transition check](../scripts/verify-version-transition.py)
exercises upgrade, rollback and reinstallation with synthetic state.

This is a candidate for review. Release requires review of the installed
trial record, compatibility checks, outstanding qualification gaps and
explicit final approval.
