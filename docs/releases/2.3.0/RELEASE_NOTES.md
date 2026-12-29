# 2.3.0 candidate release notes

**Unpublished.** The published baseline is 2.2.0. Read the
[installation and rollback guide](INSTALL.md) and
[qualification limits](QUALIFICATION.md) before changing clients.

## Changes since 2.2.0

- Operators can bind a design library to a context and validate workspace
  locations before exporting a new client configuration. Legacy clients
  using `serve` must supply their managed root for remote transport.
  Operator mode uses its registered context.
- The [setup guidance for issue #214](../../INSTALL.md#setup-checks-for-issue-214)
  covers path validation, fresh initialization before repair and the
  manifest digest used by provider and grant bindings. Existing disk,
  history, authority and saved-state checks remain in force. Client
  discovery alone does not qualify a native installation.
- A separate [personal VM server](../../PERSONAL_VM.md) supports a bounded
  layout campaign for one operator. It is **off by default**. Its six base
  tools are separate from the ordinary catalog. With a registered drawing
  and controls set to `none`, three additional tools expose inputs, local
  preview and submission of a [drawing plan](../../EXPERIMENTAL_DRAWING_PLAN.md).
- A plan can describe registered placements, child blocks, arrays, pins,
  routes, via stacks and a dedicated ground contact. Preview checks declared
  geometry and connectivity without creating a revision. A submitted plan
  needs a fresh destination and independent readback. Repairs keep their
  parent and require new checks.

## Limits

The candidate requires separate installed and site qualification. The
synthetic adapter supplies no native backend. Report handling is limited
to supported formats and registered inputs. An incomplete or ambiguous
report stops the campaign. A clean DRC alone cannot establish connectivity.
No general automatic repair, PEX workflow, current capacity or fabrication
sign-off is claimed. Preserve the original configuration, operation IDs
and state when changing versions.
