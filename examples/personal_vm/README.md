# Offline personal VM adapter example

This example teaches the [personal profile](../../docs/PERSONAL_VM.md)
contract. It runs locally without a VM, license, process kit or verification
engine. All devices, paths, rule names and grid counts in the generated
registration are fictional. The adapter cannot connect to a host, write an OA
library or execute the generated programs. Use this example to check
registration, discovery and inspection. It has no `drawing` registration,
so its MCP session cannot start a layout or run DRC or LVS.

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
  JSON. It specifies a finite budget. The fixed toy site rejects a changed design even if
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

## Inspect the synthetic registration

1. Check that the personal catalog lists `cadence_personal_inspect`,
   `cadence_personal_status`, `cadence_personal_result`,
   `cadence_personal_verify` and `cadence_personal_stop`.
2. Call `cadence_personal_inspect()`. A fresh registration reports `place`.
   Inspect the source digest and limits. There is no saved revision to verify.
3. End this exercise here. Preserve the journal and disable the setting.
   Use a fresh directory for another exercise.

## Drawing requires a separate registered site

For a site with a validated `drawing` and grant `controls` set to `none`,
follow the [drawing workflow](../../docs/EXPERIMENTAL_DRAWING_PLAN.md).
Read `cadence_personal_drawing_inputs()`, preview the complete plan with
`cadence_personal_preview(target, plan)` and submit even the first copy
with `cadence_personal_draw(operation, target, plan)`. A person or agent
can review supported findings and submit a revised plan for a new copy.

The toy adapter's inventory and report streams are synthetic. They provide
no physical verification or disk enforcement. Automatic DRC/LVS repair,
wire current-capacity verification, parasitic extraction and post-layout
simulation are unsupported.

Run the [offline example test](../../tests/unit/test_personal_example.py)
from the checkout root with the project's development dependencies.

```text
uv run --locked python -m pytest -q tests/unit/test_personal_example.py
```
