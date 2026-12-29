# 2.3.0 qualification

This record covers a Windows host and one operator's Linux
VM. It identifies which parts of the candidate were exercised and which
parts require a site installation. It does not certify another installation.

In a downloaded bundle, read `INSTALL-2.3.0.md` for setup and rollback and
`RELEASE_NOTES-2.3.0.md` for changes. Relative links use the repository
layout under `docs/releases/2.3.0/` at the reviewed commit.

## Host checks

- On Windows with PowerShell and Python 3.12.10, the
  [transition verifier](../../../scripts/verify-version-transition.py)
  installed the published 2.2.0 and candidate wheels with their own
  runtime locks in an isolated workspace. Upgrade, rollback to 2.2.0 and
  restoration of the candidate passed. The comparisons covered the 93
  default declarations, legacy settings and synthetic journal replay.
  Existing installations stayed in place.
- A local MCP client connected to an isolated 2.3.0 installation over
  stdio, listed the tools, closed the connection and reconnected. Both
  sessions returned the same 93 declarations. The six existing layout
  declarations require a configured development context. Experimental
  personal VM tools and automatic repair tools were absent.
- Operator setup and synthetic export tests cover a fresh profile and
  compatible existing contexts. See the [setup review](SUPERSESSION.md)
  for issue #214 and the boundaries of those checks.
- Default discovery excludes the experimental layout interface. On the
  personal VM server, drawing requires an explicit registered plan and
  verified local bindings. Neither catalog offers an automatic repair tool.
  The [offline adapter](../../../examples/personal_vm/README.md) supports
  inspection only. Synthetic tests also cover missing bindings, altered
  frames and unsupported reports.

## Operator-run checks on one VM

The native checks used Virtuoso, OCEAN, Spectre and Assura on a Linux
VM with one locally registered Cadence generic CMOS teaching process.
They required a local operator adapter and registered inputs. The package
contains no site adapter, PDK or verification rules. Supply
your own authorized tool installation, isolated workspace, library and
technology bindings, registered geometry and verification rules, and a
reviewed local adapter. See [personal VM setup](../../PERSONAL_VM.md).

| Check | Observed result |
| --- | --- |
| Workspace and library | A new location and a separate library were selected. A small schematic was saved, independently reopened and netlisted. The saved views had the same fingerprints after each read. |
| Short DC test | One DC analysis of the saved design completed. The result was collected under the same operation ID. The existing ledger gained one reservation. Prior entries, protected capacity and original installation files were preserved. |
| Baseline layout | A new copy reopened with no mandatory placement findings. DRC was clean and LVS matched, twice on that copy. |
| Deliberate violation | The test harness inserted an extra conductor in a separate copy. DRC reported one spacing violation. The reported location identified the intended gap between the added trace and existing metal. The report and copy were retained. |
| Revised plan | After reviewing the reported type and location, the agent chose the complete plan without the extra conductor and drew a fresh copy. Independent readback showed no mandatory placement findings. DRC was clean and LVS matched on both checks of the new copy. |

The deliberate violation used a controlled site fixture. It does not give
a client permission to bypass input checks. Earlier incomplete attempts
were kept separate. The passing sequence includes only completed,
revision-bound results.

For the DC test, the installed candidate staged and inspected the input,
submitted the job, queried status and collected the result. The site's
registered operator helper confirmed the grant. The native runner, drawing
adapter and site registration are separate prerequisites. These checks did
not exercise a desktop client's complete connection and restart cycle.

## Limits and release review

This exercise used an installed candidate and site components. The host
package was rebuilt as documentation and test fixes landed. The
schematic-generating modules and generated programs were compared across
those builds, and the runtime files used in the layout exercise matched
the candidate wheel. The checks do not cover every client, process, input
format or configuration.

Automatic DRC/LVS repair, wire current-capacity verification, parasitic
extraction, post-layout simulation and other processes are unsupported.
Clean reports do not establish fabrication sign-off. The local stdio test
does not qualify a specific desktop application's restart behavior.
The [release](https://github.com/Phjrab/cadence-mcp-bridge/releases/tag/v2.3.0)
identifies the release commit, manifest and downloadable files.
Keep site evidence and process inputs private.
