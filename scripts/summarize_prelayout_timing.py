"""Account for overlapping elapsed intervals and recorded stock-client traffic."""

import argparse
import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path


def load(path):
    return json.loads(path.read_bytes())


def utc(value):
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("an absolute timestamp is required")
    return instant


def summary(timing, stock):
    start = utc(timing["accepted_request_utc"])
    finish = utc(timing["verified_comparison_utc"])
    spans = []
    for row in timing["host_stages"]:
        left = utc(row["start_utc"])
        right = (
            utc(row["end_utc"]) if "end_utc" in row else left + timedelta(seconds=row["seconds"])
        )
        spans.append((left, right))
    traffic = Counter()
    response_bytes = 0
    if stock is not None:
        for mode in ("dc", "ac"):
            folder = stock / mode
            for label in ("pre-accounting", "post-accounting", "used-input-wire"):
                doc = load(folder / (label + "-transport.private.json"))
                if doc["exit_code"] != 0:
                    raise ValueError("failed interval requires separate accounting")
                spans.append((utc(doc["start_utc"]), utc(doc["finish_utc"])))
            for sub in (folder / "actual", folder / "actual" / "lookup"):
                exchanges = sorted(sub.glob("mcp-*.private.json"))
                if not exchanges:
                    raise ValueError("missing stock-client transcripts")
                for path in exchanges:
                    event = load(path)
                    traffic[event["tool"]] += 1
                    response_bytes += len(
                        json.dumps(
                            event["response"], ensure_ascii=False, separators=(",", ":")
                        ).encode("utf-8")
                    )
    covered = 0.0
    edge = start
    for left, right in sorted(spans):
        if not start <= left <= right <= finish:
            raise ValueError("interval outside the comparison window")
        covered += max(0, (right - max(left, edge)).total_seconds())
        edge = max(edge, right)
    total = (finish - start).total_seconds()
    return {
        "request_to_comparison_seconds": total,
        "union_recorded_stage_seconds": round(covered, 6),
        "outside_recorded_stage_intervals_seconds": round(total - covered, 6),
        "stock_mcp_calls_by_tool": dict(traffic) if stock else None,
        "stock_mcp_calls": sum(traffic.values()) if stock else None,
        "stock_serialized_response_utf8_bytes": response_bytes if stock else None,
        "actual_llm_tokens": None,
        "llm_wait_seconds": None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("timing", type=Path)
    parser.add_argument("--stock", type=Path, help="optional local candidate DC/AC archive")
    args = parser.parse_args()
    print(json.dumps(summary(load(args.timing), args.stock), indent=2))
