# Operator guide to a private layout rule pack (LY-03 / LY-04)

This is an offline contract. The [schema](schemas/layout-rule-pack-v1.schema.json)
and [fictional example](examples/layout/synthetic-rule-pack-v1.json) contain no
process data. All names, hashes, citations and numbers in the example are
placeholders. A synthetic document cannot authorize a native layout write.
No VM, foundry rule, DRC, LVS or PEX qualification is claimed.

## Collect and transcribe

1. Work in an access-controlled private location outside this checkout. Obtain
   permission for the LY-01 read-only survey first. Keep the survey and the
   design rule manual (DRM) private. Record the registered adapter ID as
   `pdk_id` and the observed protected technology library **tree digest** as
   `technology_sha256`. Use a separate pack and registration for each technology.
2. Populate only `observed` from that survey. Record integer DBU per micrometre,
   exact decimal grid in micrometres, and named layer-purpose pairs. For each
   supported default via record its logical ID, definition, lower and upper
   pairs and origin-relative bounding box in integer DBU. Inventory the
   supported PCell masters and exact parameter names and numeric types.
   Leave unobserved optional inventories empty. Never fill in a guessed value.
3. In `rules`, transcribe the smallest applicable DRM subset. Give each entry a
   unique ID and cite document, revision, page and item. `layers` is one
   [layer, purpose] pair. Use `relative_to` for a second pair where applicable.
   Width, spacing, enclosure and extension use decimal strings in `value_um`.
   Area uses `value_um2` and density uses `fraction` in (0, 1]. Keep rule
   thresholds exact, even between grid points. The scalar width contract admits
   one unconditional minimum per pair. If only conditional limits are known,
   leave the minimum out and block that path until the case is supported.
4. Have another authorized reviewer compare units and citations with the DRM.
   Start with `drc_confirmed=false`. Only evidence from an approved LY-05 run
   on a clean control and a deliberate, isolated violation can support changing
   that flag for the specific rule. Confirmation is a human assertion. A
   passing local check never grants physical verification or manufacturing signoff.
5. For a reviewed private transcription use `provenance=operator_transcribed`.
   Do not relabel the example. Never publish the real pack, manual, technology
   file, deck, report, library paths or environmental data.

## Validate without a provider

```text
cadence-mcp-bridge layout schema --action rule-pack
cadence-mcp-bridge layout validate-rules --file docs/examples/layout/synthetic-rule-pack-v1.json
cadence-mcp-bridge layout validate-rules --file <private-json> --expected-sha256 <reviewed-digest>
```

The checker reads at most 1 MiB plus an overflow byte from a regular local
file. Duplicate keys, unsupported versions, numbers in decimal-string fields,
ambiguous IDs, off-grid via bounds and unresolved references fail closed. It
prints the SHA-256 of the exact bytes consumed. Whitespace changes require a
new digest. Preserve the file and digest privately alongside the review.

## Pin the provider and context

1. In the existing offline registration process use
   `pack, digest = read_rule_pack(path, reviewed_digest)` from
   `cadence_mcp_bridge.layout_rules`. Supply
   `rule_scope=pack.scope(registered_technology_library, digest)` to
   `LayoutRegistration`. Every route needs a matching `layer_policy`
   restricted to the observed pairs. The library must be a protected
   dependency with that exact technology digest. `build_layout_bundle`
   carries the scope into both the worker registration and provider binding.
   Review and provision the resulting fixed bundle separately under existing
   operator controls. The checker never deploys it or issues authority.
2. Pin the resulting provider document with `layout_provider_binding` and
   `layout_provider_sha256` in the selected runtime context. In the **same**
   context set `layout_rule_pack_path` to the absolute local private file
   and `layout_rule_pack_sha256` to its lowercase file digest. Keep inputs
   distinct from journal and lock paths. The adapter must be registered for
   this environment. A design with a declared adapter cannot use another one.
3. New tooling requires a reviewed pack for fork, plan, apply and selection,
   including requests to a long-lived server. Inspect and diff remain available
   for read-only observation. Older registrations without a scope remain
   readable. To resume editing, register a fresh reviewed scope and reload the
   selected context. Keep the original revision, request and operation ID for
   reconciliation. No automatic retries, changes to the source or extensions
   of previous authority are implied.

A missing registration yields `layout_rule_pack_registration_required`.
`layout_rule_pack_hash_mismatch` requires rechecking the exact bytes and both
pins. `layout_rule_pack_invalid_or_unreadable` requires checking document
shape and access privately. Resolve technology or adapter mismatches with the
operator before planning. The authenticated worker checks its own pinned digest
and compares observed DBU, grid, layer policy and technology dependency under
the shared lock. The pack path and manual references are never worker inputs.
