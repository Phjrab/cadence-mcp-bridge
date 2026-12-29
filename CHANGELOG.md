# Changelog

## [2.3.0](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.3.0)

- Operator setup checks workspace and library selection before client export.
- Experimental drawing, DRC, LVS and reporting are off by default. With an
  approved site adapter, a person or agent can review violation types and
  locations, revise the plan, draw a fresh copy and verify it again.
- Automatic DRC/LVS repair, wire current-capacity verification, parasitic
  extraction (PEX) and post-layout simulation are unsupported. This includes
  automatic correction of shorts, via errors, opens and spacing violations.

See the [release notes](docs/releases/2.3.0/RELEASE_NOTES.md) and
[qualification record](docs/releases/2.3.0/QUALIFICATION.md).
