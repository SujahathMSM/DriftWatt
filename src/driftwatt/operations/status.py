"""Audit actual recorded days without counting the synthetic lifecycle tests."""

import json
from typing import Any

from driftwatt.clock import DAY, cutoff, midnight, periods
from driftwatt.operations import db


def summary(conn: db.DB) -> dict[str, Any]:
    days = conn.execute(
        "SELECT target, cutoff, created_at, payload, score, model_version "
        "FROM dw_forecasts ORDER BY target"
    ).fetchall()
    jobs = conn.execute(
        "SELECT DISTINCT ON(job) job,day,ok FROM dw_events ORDER BY job,id DESC"
    ).fetchall()
    streak = longest = 0
    last = None
    pending = []
    for target, boundary, created, payload, score, _ in days:
        if (
            boundary != cutoff(target)
            or created < boundary
            or created >= midnight(target)
            or len(payload) != len(periods(target))
            or not score
            or score["n"] != len(payload)
        ):
            pending.append(str(target))
            continue
        streak = streak + 1 if last and target == last + DAY else 1
        last = target
        longest = max(longest, streak)
    return {
        "forecasts": len(days),
        "latest_target": str(days[-1][0]) if days else None,
        "latest_model": days[-1][-1] if days else None,
        "latest_scored": str(last) if last else None,
        "longest_scored_streak": longest,
        "pending_or_invalid": pending,
        "latest_jobs": {name: {"day": str(day), "ok": ok} for name, day, ok in jobs},
    }


if __name__ == "__main__":
    with db.connect() as conn:
        print(json.dumps(summary(conn), indent=2))
