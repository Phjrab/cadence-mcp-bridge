"""Host-only receiver for the installed-wheel test. All stage artifacts are synthetic."""

import json
from pathlib import Path


def respond(packet):
    root = Path(packet["evidence_root"])
    request = packet["request"]
    stage = request["stage"]
    reply = {
        k: request[k]
        for k in ("operation_id", "stage", "case_sha256", "site_sha256", "predecessor_sha256")
    }
    claim = root / (request["operation_id"] + ".claim")
    rows = json.loads((root / "fixture-artifacts.json").read_bytes())
    if request["operation_id"] in rows["unavailable"]:
        return dict(reply, status=rows["unavailable"][request["operation_id"]])
    mode = (root / "scenario").read_text(encoding="utf-8") if stage == "solve_ac" else "ready"
    if packet["action"] == "run":
        with claim.open("x", encoding="utf-8") as stream:
            stream.write(stage)
    if not claim.exists() or mode == "lost":
        return dict(reply, status="absent")
    if mode == "pending":
        return dict(reply, status="running")
    files = dict(rows[stage])
    if mode == "mixed-input":
        # Wrong but well-hashed input; the outer transport integrity check still passes.
        files["input"] = rows["other-input"]
    if mode == "mixed-psf":
        files["psf"] = rows["other-psf"]
    return dict(reply, status="succeeded", artifacts=files)


if __name__ == "__main__":
    print(json.dumps(respond(globals()["envelope"])))
