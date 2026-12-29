# Changelog

## 2.3.0 candidate (unpublished)

- Operator setup checks workspace and library selection before client export.
- Experimental drawing, DRC, LVS and reporting are off by default. With an
  approved site adapter, a person or agent can review violation types and
  locations, revise the plan, draw a fresh copy and verify it again.
- Automatic DRC/LVS repair, wire current-capacity verification, parasitic
  extraction (PEX) and post-layout simulation are unsupported. This includes
  automatic correction of shorts, via errors, opens and spacing violations.

See the [candidate changes](docs/releases/2.3.0/RELEASE_NOTES.md) and
[pending qualification checks](docs/releases/2.3.0/QUALIFICATION.md).
