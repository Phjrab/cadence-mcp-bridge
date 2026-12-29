#!/bin/bash
case '@VM_WORK_ROOT@' in @*) echo 'Use operator-setup render-reference first.' >&2; exit 78 ;; esac
set -euo pipefail
umask 077
ROOT=@VM_WORK_ROOT@/.cadence_mcp
VERSION="$ROOT/phase-campaign/bandwidth-qual-v1"
RUNTIME="$ROOT/bandwidth-qual-v1"
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || exit 64
case "$1" in run) [ "$#" -eq 2 ] && [[ "$2" = 50 || "$2" = 100 ]] || exit 64 ;;
  result) [ "$#" -eq 1 ] || exit 64 ;; *) exit 64 ;; esac
test ! -L "$ROOT/run.lock" && test ! -L "$RUNTIME" || exit 69
for dependency in bandwidth-qual-v1 native-mcp-v3 native-mcp-v2 native-mcp-v1 native-candidate-v2 native-ac-tran-v4 native-ac-tran-v3 ade-qual-v6 sim-mcp-v2 role-v1; do
  (cd "$ROOT/phase-campaign/$dependency" && sha256sum -c manifest.sha256 >/dev/null) || exit 69
done
(
  flock -n 9 || exit 75
  if ps -eo comm | grep -Eq '^(spectre|ocean|virtuoso)$'; then exit 75; fi
  if [ "$1" = result ]; then
    /usr/bin/python "$VERSION/helper.py" result
    exit
  fi
  GRID="$2"
  JOB="$RUNTIME/grid$GRID"
  /usr/bin/python "$VERSION/helper.py" begin "$GRID"
  /usr/bin/python "$VERSION/helper.py" reserve "$GRID"
  (
    cd "$JOB/netlist"
    ulimit -f 32768
    timeout 120 @REF_SPECTRE@ -format psfbin \
      -raw "$JOB/psf" =log "$JOB/spectre.log" input.scs \
      >"$JOB/spectre.stdout" 2>"$JOB/spectre.stderr"
  )
  test "$(du -sk "$JOB" | cut -f1)" -le 122880
  (
    cd @VM_WORK_ROOT@
    ulimit -f 2048
    timeout 90 @REF_OCEAN@ -nograph -nocdsinit \
      -restore "$JOB/extract.ocn" -log "$JOB/ocean.log" \
      >"$JOB/ocean.stdout" 2>"$JOB/ocean.stderr"
  )
  /usr/bin/python "$VERSION/helper.py" finish "$GRID"
  test "$(du -sk "$JOB" | cut -f1)" -le 131072
) 9>"$ROOT/run.lock"
