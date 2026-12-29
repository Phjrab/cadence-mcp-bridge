# 2.3.0 release notes

[Download 2.3.0](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.3.0).
When upgrading from 2.2.0, read the
[installation and rollback guide](INSTALL.md) and
[qualification limits](QUALIFICATION.md) before changing clients.

For a standalone download, use `INSTALL-2.3.0.md` and
`QUALIFICATION-2.3.0.md` from the same bundle. Other relative links
refer to the repository at the reviewed commit, starting under
`docs/releases/2.3.0/`.

## Changes since 2.2.0

- Operators can bind a design library to a context and validate workspace
  locations before exporting a new client configuration. Legacy clients
  using `serve` must supply their managed root for remote transport.
  Operator mode uses its registered context.
- The [setup guidance for issue #214](../../INSTALL.md#setup-checks-for-issue-214)
  covers path validation, fresh initialization before permission repair and the
  manifest digest used by provider and grant bindings. Existing disk,
  history, authority and saved-state checks remain in force. Client
  discovery alone does not qualify a native installation.
- A separate [personal VM server](../../PERSONAL_VM.md) offers experimental
  layout drawing, DRC, LVS and reporting for one operator. These tools are
  **off by default** and absent from the ordinary catalog. A registered
  [drawing plan](../../EXPERIMENTAL_DRAWING_PLAN.md) can be previewed locally
  before submission.
- A plan can describe registered placements, child blocks, arrays, pins,
  routes, via stacks and a dedicated ground contact. Preview checks declared
  geometry and connectivity without creating a revision. A submitted plan
  needs a fresh destination and independent readback. A person or agent
  reviews reported violation types, locations and connectivity mismatches,
  decides on changes and submits a revised plan for a new copy. Keep the
  previous result and repeat verification on the new revision.

## Limits

The [qualification record](QUALIFICATION.md) separates installation checks
from trials on a specific VM. The synthetic adapter supplies no native
backend. Report handling is limited
to supported formats and registered inputs. An incomplete or ambiguous
report stops the campaign. A clean DRC alone cannot establish connectivity.
Automatic DRC/LVS repair (including shorts, via errors, opens and spacing
violations), wire current-capacity verification, parasitic extraction (PEX)
and post-layout simulation are unsupported. These checks do not establish
fabrication sign-off. Preserve the original configuration, operation IDs
and state when changing versions.
