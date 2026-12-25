# Offline personal VM adapter example

This example teaches the [personal profile](../../docs/PERSONAL_VM.md)
contract. It runs locally without a VM, license, process kit or verification
engine. All devices, paths, rule names and grid counts in the generated
registration are fictional. The adapter cannot connect to a host, write an OA
library or execute the generated programs.

## Install in a separate environment

Use a checkout that includes this example and the matching bridge code.
Choose a new directory outside the checkout for the build output. Replace
the angle-bracketed placeholders with your own local names. From the checkout
root, build the bridge and the example as separate wheels.

```text
uv build --wheel --out-dir <output>
uv build --wheel --out-dir <output> examples/personal_vm
uv export --locked --no-dev --no-emit-project --output-file <output>/requirements.txt
uv venv --python 3.12 <example-env>
uv pip sync --python <example-python> --require-hashes --link-mode copy <output>/requirements.txt
uv pip install --python <example-python> --no-deps --link-mode copy <bridge-wheel> <example-wheel>
```

Use the interpreter in the new environment for `<example-python>` throughout.
The wheel paths refer to the two files just built. Keep this environment
separate from any operator installation. Both adapters would use the same
module name. If dependencies and build tools are already cached, set
`UV_OFFLINE=1` before building and installing.

## Register and opt in

Change to a new, empty directory outside the checkout. Use this same working
directory for registration and for the stdio server. Prepare the local example.

```text
<example-python> -I -B -m cadence_personal_site --prepare-example
```

The command creates `toy-personal-vm` exclusively and refuses to overwrite it.

- `site.json` binds the schematic, fictional destinations, device contacts,
  routing inputs, paired report grammar and named rules. Each
  `rule_bindings` entry maps a name and layer to a semantic kind.
  `reports.rule_layers` binds the same names and layers to numbered rows.
- `registration.json` pins the installed adapter bytes and canonical site
  JSON. It specifies a finite budget for a single clean layout and both
  verification passes. The fixed toy site rejects a changed design even if
  someone recomputes the registration hash.
- `personal.toml` starts disabled. Review the files and change only
  `experimental_personal_vm = false` to `experimental_personal_vm = true`
  when you want to run this exercise.

Configure an MCP stdio client to launch the following process in that working
directory. Pass each argument separately. Neither settings nor paths are tool
arguments.

```text
<example-python> -I -B -m cadence_mcp_bridge.personal_server --settings toy-personal-vm/personal.toml
```

## Run the clean control

1. Call `cadence_personal_inspect` without arguments. Expect `place`.
2. Call `cadence_personal_apply` with the current `target` and a new UUIDv4
   string as `operation`. Poll `cadence_personal_status` with that operation,
   then fetch `cadence_personal_result`. Continue only on `complete`.
3. Inspect before every new action. Use `cadence_personal_verify` with
   a new operation and the latest target for each of `drc`, `lvs`,
   `repeat-drc` and `repeat-lvs`. Check status and result after each.
4. Expect `CLEAN`, `MATCH`, `CLEAN`, `MATCH` on the same layout fingerprint,
   followed by an inspected phase of `complete`. Preserve the journal.
   Disable the setting when finished. Use a fresh directory for another run.

The adapter recomputes the plan, compares both generated programs and models
save and reopen by serializing an inventory in memory. It supplies paired
handwritten streams to the bridge's report reader. Counters describe the
modeled inventory and report bytes. Backup, preservation, process and monitor
fields are synthetic. This exercise provides no physical verification,
repair qualification, disk enforcement or current-capacity evidence.

The [SDK test](../../tests/unit/test_personal_example.py) runs the full sequence
and checks that a missing projection stops the campaign. Run it from the
checkout root with the project's development dependencies.

```text
uv run --locked python -m pytest -q tests/unit/test_personal_example.py
```
