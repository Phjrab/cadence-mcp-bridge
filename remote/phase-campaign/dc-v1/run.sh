#!/bin/bash
case '@VM_WORK_ROOT@' in @*) echo 'Use operator-setup render-reference first.' >&2; exit 78 ;; esac
set -euo pipefail
umask 077

[ "$#" -eq 1 ] || exit 64
case "$1" in baseline|candidate) MODE="$1" ;; *) exit 64 ;; esac

ROOT=@VM_WORK_ROOT@/.cadence_mcp
VERSION="$ROOT/phase-campaign/dc-v1"
RUNTIME="$ROOT/wp14-copied-dc-v1"
HELPER="$VERSION/dc_helper.py"
SPECTRE=@REF_SPECTRE@

[ -x "$SPECTRE" ] && [ -f "$HELPER" ] || exit 69
command -v flock >/dev/null 2>&1 || exit 69
test ! -L "$ROOT/run.lock" || exit 69

(
  flock -n 9 || exit 75
  /usr/bin/python "$HELPER" check "$MODE" > /dev/null
  if [ "$MODE" = baseline ]; then mkdir -m 700 "$RUNTIME"; fi
  JOB="$RUNTIME/$MODE"
  mkdir -m 700 "$JOB"
  /usr/bin/python "$HELPER" prepare "$MODE" > "$JOB/before.json"
  chmod 600 "$JOB/before.json"

  set +e
  (
    cd "$JOB"
    ulimit -f 16384
    timeout 120 "$SPECTRE" -format psfbin -raw psf =log spectre.log profile.scs \
      > stdout.log 2> stderr.log
  )
  spectre_exit=$?
  set -e
  printf 'spectre_exit=%s\n' "$spectre_exit" > "$JOB/attempt-status.txt"
  chmod 600 "$JOB/attempt-status.txt"
  [ "$spectre_exit" -eq 0 ] || exit 69

  /usr/bin/python "$HELPER" complete "$MODE" > "$JOB/result.json"
  chmod 600 "$JOB/result.json"
  [ "$(wc -c < "$JOB/result.json")" -le 16384 ] || exit 69
  cat "$JOB/result.json"
) 9> "$ROOT/run.lock"
