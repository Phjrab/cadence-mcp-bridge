# Operator location setup for the 2.3.0 candidate

Start with the [candidate installation and rollback guide](releases/2.3.0/INSTALL.md).
The separate [experimental personal VM profile](PERSONAL_VM.md) is off by default.

Use this guide with a build that lists `bind-design-library` in
`python -m cadence_mcp_bridge operator-setup --help`. For a released wheel,
follow the installation guide packaged with that release. Keep the environment
profile, runtime settings, client fragment and generated files in a private
directory outside version control. All names below are placeholders or
synthetic values.

## Choose the workspace and library

| Item | Source | Requirement |
| --- | --- | --- |
| `<VM_WORK_ROOT>` | Environment profile `paths.workspace_root` | Canonical absolute POSIX directory. The synthetic example uses `/vm/work`. |
| Managed root | Same profile, `paths.managed_root` | `<VM_WORK_ROOT>/.cadence_mcp` for the managed reference and schematic paths. |
| `<DESIGN_LIBRARY>` | Runtime settings v1, `contexts[].design_library` | Ordinary writable library beneath the workspace. Example `LIB` resolves to `/vm/work/LIB`. |
| Tools and VM account | Same profile, `tools` and `host.user` | Use the operator's existing registered values. No client-supplied overrides. |

The library identifier starts with an ASCII letter and contains up to 64 ASCII
letters, digits and underscores. Built-in libraries and the bridge's staging
library are reserved. Use a single leading slash in paths, no trailing slash,
empty segment, dot segment or shell syntax. These locations are private setup
inputs. They are never additional arguments to an MCP tool.

For a new context, add `--design-library LIB` to the existing
`operator-setup export-runtime` command with its other required options. Keep
the exact profile and registry pins. An existing context without this optional
field keeps its prior identity. The generic schematic receiver can resolve the
library when the registered seed cell has a single distinct schematic library.
Missing or ambiguous resolution blocks use of that receiver. A missing or
contradictory workspace also blocks it. Unrelated read-only contexts do not
need to add a library.

## Setup checks for issue 214

[The 2.2.0 connection report](https://github.com/Phjrab/cadence-mcp-bridge/issues/214)
describes a client that could list tools before native execution was ready.
Use these checks before changing any installation.

1. Validate the profile and registry files first. Check the managed root
   against the workspace above and keep it disjoint from protected roots.
   Keep the owned work area inside the workspace and outside the managed
   and protected trees. Review the local validation output before exporting.
2. For a genuinely new domain, check free space and history visibility
   before planning. An approved fresh initialization establishes the shared
   lock required by the repair helper. Never initialize an existing domain
   again. If the space floor or history scan blocks setup, stop and ask the
   operator to resolve storage or access. Preserve the scan and floor.
3. With native bindings, use the bundle manifest digest for the runtime
   runner and grant. Check both against the provider manifest reference.
   Export a new client fragment after validating the settings. Leave legacy
   transport overrides out of operator mode.
4. If observation rejects a saved ADE state, check that its analysis,
   variable representation and model references meet the selected contract.
   Preserve the original. Register a separate owned copy and compatible
   saved state when needed. Do not rewrite an existing baseline to pass a check.

The candidate adds local checks and setup guidance. Local validation cannot
establish current permissions, available storage, active authority or the
compatibility of a particular client and native installation. Follow the
[operator setup sequence](POST_01_OPERATOR_SETUP.md) for those separate steps.

## Migrate an existing context locally

Select the original settings file and one context ID. Use new filenames in a
private directory with restricted access. The example commands run locally.

```powershell
python -m cadence_mcp_bridge operator-setup check --settings .\runtime.json --context lab
python -m cadence_mcp_bridge operator-setup bind-design-library --settings .\runtime.json --context lab --design-library LIB --output .\runtime-bound.json
python -m cadence_mcp_bridge operator-setup check --settings .\runtime-bound.json --context lab
python -m cadence_mcp_bridge operator-setup export-client --settings .\runtime-bound.json --context lab --format mcp-json --output .\client-bound.json
```

The export validates all contexts and writes a new file exclusively. It preserves
other bindings, resource domains and journal references. It never migrates or
resets remote state. Changing the selected library changes that context's digest.
Review the newly reported digest, update dependent private context pins and
obtain the applicable operator authorizations before use. A stock schematic
site resolves its first pinned operator release. A custom receiver can declare
`design_library` in its own private site document for readback. A different
library in the stock receiver envelope is rejected.

An already verified acquisition can be replayed with its original journal,
site identity and retained evidence even if the original runtime has since
changed. The replay verifies the frame hash and all child bindings locally.
Never use a retained frame to authorize a new acquisition.

Review the exported fragment before pointing your client at the new settings.
Use `serve-operator` with `CADENCE_MCP_RUNTIME_SETTINGS_PATH` and
`CADENCE_MCP_RUNTIME_CONTEXT_ID`. For all three formats (`codex`, `mcp-json`
and `claude-desktop`), `operator-setup export-client` writes empty strings for
both `CADENCE_MCP_REMOTE_ROOT` and `CADENCE_MCP_RUNNER_PATH`. Leave both fields
empty. The selected environment's `managed_root` determines the transport paths.

Older operator fragments may contain a pair of legacy defaults. The server
recognizes the exact pair by digest and discards it. Operator mode rejects
partial pairs and all other nonempty transport overrides. Keep the original
settings and registration so the client can switch back to the previous
context after pending operations are reconciled. Preserve all journals,
operation IDs and admission records.

## Legacy clients and fixed reference scripts

Legacy `serve` clients that previously relied on a built-in root must supply
`CADENCE_MCP_REMOTE_ROOT`, for example `/vm/work/.cadence_mcp`. The runner
defaults to `<managed_root>/bin/cadence-runner` only when the root is supplied.
An explicit `CADENCE_MCP_RUNNER_PATH` must remain under that bin directory.
Without a root the legacy bridge can describe local capabilities, but transport
is blocked. Leave legacy overrides unset in operator mode.

An operator maintaining the historical fixed reference scripts can render the
reviewed location-dependent files from a **matching source checkout**. This
step is unnecessary for normal `serve-operator` use. Prepare a private JSON
file with the following shape, substituting only verified local settings.
These illustrative strings do not refer to real installations.

```json
{
  "schema_version": 1,
  "model_file": "/vm/models/fixture.scs",
  "technology_library": "/vm/tech/Fixture",
  "source_netlist": "/vm/input/sample",
  "source_state": "/vm/input/state",
  "simulation_directory": "/vm/run/fixture",
  "source_view": "/vm/work/Source/Example/schematic",
  "phase_view": "/vm/work/Work/Phase/schematic",
  "copy_prefix": "/vm/work/Work/Copy",
  "other_library": "/vm/work/Other"
}
```

The two schematic views and the third library belong to distinct immediate
workspace libraries. The copy prefix belongs to the phase library. Supply
the source checkout root and a fresh output directory outside all checkouts.

```powershell
python -m cadence_mcp_bridge operator-setup render-reference --settings .\runtime-bound.json --context lab --source-root .\checkout --locations .\locations.json --output .\private-export
```

Keep the checked-in templates inert. The command wrappers and their Python,
OCEAN and SKILL helpers stop with setup guidance when used directly.
Only the renderer removes their guards from the private copies after pin
validation. Never edit a placeholder or remove a guard by hand.

The renderer checks the pinned inventory and template bytes before writing.
It treats remote locations as strings. It reads no remote files, never deploys
and neither copies nor rewrites approvals. Its output is a set of private
fragments, not a runnable checkout. Review `unchanged_historical_bytes` and
the exact digests for each planned use. A different expansion requires a new
review. Keep old manifests and past authorizations intact. Missing files,
unresolved placeholders or any historical pin mismatch must stop deployment.

## Qualification boundary

Host tests exercise synthetic registrations, local settings migration, content
hashes, command rendering and readback rejection. **VM verification pending** (VM 미확인) applies to these
location changes, native deployment, CAD execution and display. Released
qualification records retain their original scope.
