# Reconcile a runtime and plan independent copy libraries

Use [the operator checks](../src/cadence_mcp_bridge/layout_copy_registration.py)
before provisioning the [three control histories](LAYOUT_ASSURA_CONTROLS.md).
All inputs come from protected operator records. There is no installer, grant
writer or MCP input for these checks. Preserve older settings and approvals.

## Establish one runtime identity

Under the shared resource lock verify the active pointer, complete installation
history, revocation state, sealed identity, resource domain and registration
header. Compare live bytes and lengths of every installed file against that
manifest. Repeat the measurements and refuse any change. Preserve the same
domain, ledger, disk floor, reservations and deadlines. Do not select the
most recent historical bundle simply because its entry matches.

Use the observed, independently verified anchors as `RuntimeIdentity`.
Supply the exact manifest bytes, exact host environment profile and a separate
measurement of the installed files to `reconcile_provider`. The profile must
match byte for byte. A profile difference can be diagnosed from a separately
verified scalar, but no local change to an old registration can substitute
for the active registration. Keep reconstructed descriptions in new private
files and independently re-open them.

| Digest | Object it identifies |
| --- | --- |
| Runtime manifest | Active worker bundle and its exact registration |
| Provider entry | Installed provider program in that manifest |
| Host binding | Serialized local `NativeProviderBinding` document |
| Identity manifest | Sealed resource identity preserved across runtime versions |

The returned host binding describes the current runtime. It cannot supply a
missing design or grant, activate a site or renew an older confirmation. The
ordinary context still has to resolve the approved design and match the
measured bundle. Record the hash of the actual saved host binding separately.

## Prepare independent destinations

Use a `DestinationPlan` with one ordered tuple of `OwnedTarget` objects per
control. The first position of each tuple denotes the first revision in that
control's own journal. Never give two histories the same writable library.
Reject collisions across case variants, protected source and technology
names, existing circuit libraries and previous owned copies. A cell with only
a schematic needs a fresh owned target. Never represent the schematic as a
parent layout or reuse an old layout confirmation.

Check the ordinary library map including all relevant includes under the
approved ownership and permission policy. Refuse unresolved declarations,
untrusted references, aliases, unverified technology or underlying path
collisions. Empty prospective directories alone do not establish name
availability. The site must verify disjoint physical directories and unique
file identities in addition to the path and library map hashes.

On first enrollment, supply the full resolved inventory and the independently
authenticated `SiteBindings` to `check_copy_registration`. This checks the
three [guest copy scopes](LAYOUT_OWNED_EDITS.md) against the same plan,
operator commitments and fixed series. The three scopes must match the exact
ordered targets, including every permitted revision, source, schematic,
masters, technology, rule pack and effective catalog. Never copy a passing
designation from one campaign to another.

Run the independent native custody checks again before every operation.
Preserve the existing mandatory map, site, protection, quota, disk, license
and verification checks. Never use a local comparison as proof of enrollment.
At handover verify each retained copy through the ordinary session and the
protected library mapping.

Run `python -m pytest tests/unit/test_layout_copy_registration.py` for
the offline positive and rejection cases.
