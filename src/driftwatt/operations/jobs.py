"""One-shot, London-calendar jobs, invoked by Kubernetes CronJobs or a local supervisor."""

import argparse
import hashlib
import json
from dataclasses import asdict
from datetime import UTC, date, datetime
from typing import Any
from urllib.error import URLError

import numpy as np
import pandas as pd
from psycopg.types.json import Jsonb

from driftwatt import sources
from driftwatt.clock import DAY, LONDON, cutoff
from driftwatt.features import History, build
from driftwatt.operations import db
from driftwatt.operations.policy import distance, policy
from driftwatt.reporting import metrics
from driftwatt.snapshots import encode
from driftwatt.storage import store
from driftwatt.validation import Reading, demand, holidays, temperatures

type Details = dict[str, Any]
JOBS = ("init", "ingest", "forecast", "score", "drift", "retrain", "rollback")


def persist(
    conn: db.DB, day: date, mode: str, raw: dict[str, sources.Response], rows: list[Reading]
) -> None:
    data = encode({"target": day, "mode": mode, "sources": {k: asdict(v) for k, v in raw.items()}})
    store(conn, hashlib.sha256(data).hexdigest(), day, mode, json.loads(data), rows)


def ingest(conn: db.DB, today: date) -> Details:
    target = today + DAY
    for day in (target - 7 * DAY, target - 2 * DAY):
        actual = {"outturn": sources.outturn(day)}
        persist(conn, day, "actual", actual, demand(day, actual, True))
    calendar = sources.get(sources.HOLIDAYS)
    persist(conn, target, "inputs", {"holidays": calendar}, holidays(target, calendar))
    return {"target": str(target)}


def weather(conn: db.DB, today: date) -> Details:
    target = today + DAY
    raw = {city: sources.weather(city, target) for city in sources.CITIES}
    rows = temperatures(target, raw)
    persist(conn, target, "inputs", raw, rows)
    return {
        "hours": sum(r.series == "weighted" for r in rows),
        "eligible": max(r.ingested_at for r in rows) <= cutoff(target),
    }


def history(conn: db.DB, first: date, last: date) -> History:
    records = conn.execute(
        """SELECT series,valid_time,value,available_at,ingested_at,period,nominal_at
        FROM driftwatt_reading JOIN driftwatt_snapshot USING(digest)
        WHERE target BETWEEN %s AND %s AND series IN
        ('INDO','england-and-wales','scotland','weighted')""",
        (first, last),
    )
    return History(Reading(*row) for row in records)


def forecast(conn: db.DB, today: date, now: datetime) -> Details:
    target = today + DAY
    limit = cutoff(target)
    if now < limit or now.astimezone(LONDON).date() != today:
        raise ValueError("Outside forecast day or before cutoff")
    if conn.execute("SELECT 1 FROM dw_forecasts WHERE target=%s", (target,)).fetchone():
        return {"existing": str(target)}
    rows = build(history(conn, target - 7 * DAY, target), target, live=True)
    version = db.active(conn)
    weekly = np.array([row.inputs["lag_7d_mw"].value for row in rows])
    if version == "weekly":
        estimate = weekly
    else:
        from driftwatt.design import project
        from driftwatt.operations.registry import fetch

        model, tags = fetch(version)
        if date.fromisoformat(tags["trained_through"]) >= today:
            raise ValueError("Unusable training boundary")
        estimate = model.predict(np.array([project(r) for r in rows]))
    if not np.isfinite(estimate).all() or np.min(estimate) <= 0:
        raise ValueError("Invalid demand")
    payload = [
        {
            "utc": row.valid_time.isoformat(),
            "period": row.period,
            "forecast_mw": float(value),
            "weekly_mw": float(base),
            "last_input": max(r.available_at for r in row.inputs.values()).isoformat(),
        }
        for row, value, base in zip(rows, estimate, weekly, strict=True)
    ]
    conn.execute(
        """INSERT INTO dw_forecasts(target,cutoff,model_version,payload)
               VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (target, limit, version, Jsonb(payload)),
    )
    return {"target": str(target), "periods": len(rows), "version": version}


def score_day(conn: db.DB, target: date) -> Details:
    row = conn.execute(
        "SELECT payload,score FROM dw_forecasts WHERE target=%s FOR UPDATE", (target,)
    ).fetchone()
    if not row:
        return {"missing_forecast": str(target)}
    if row[1] and not row[1].get("benchmark_pending"):
        return {"existing": str(target)}
    actual = {"outturn": sources.outturn(target)}
    out = demand(target, actual, True)
    persist(conn, target, "actual", actual, out)
    pending = False
    try:
        raw = {"archive": sources.archive(target), "history": sources.day_ahead(cutoff(target))}
    except (URLError, TimeoutError):
        # A benchmark outage must not suppress actual errors or masquerade as a win.
        pending = True
        benchmark = []
    else:
        benchmark = demand(target, raw, False)
        persist(conn, target, "inputs", raw, benchmark)
    lookup = {r.valid_time: r.value for r in benchmark}
    pairs = []
    ndf = []
    matched = []
    for obs, item in zip(out, row[0], strict=True):
        if item["utc"] != obs.valid_time.isoformat() or obs.period != item["period"]:
            raise ValueError("Misaligned actuals")
        pairs.append((obs.value, item["forecast_mw"]))
        if obs.valid_time in lookup:
            ndf.append((obs.value, lookup[obs.valid_time]))
            matched.append(pairs[-1])
    result: Details = {
        **metrics(pairs),
        "ndf": metrics(ndf),
        "matched": metrics(matched),
        "benchmark_pending": pending,
    }
    conn.execute("UPDATE dw_forecasts SET score=%s WHERE target=%s", (Jsonb(result), target))
    return result


def score(conn: db.DB, today: date) -> Details:
    overdue = conn.execute(
        """SELECT target FROM dw_forecasts WHERE target<%s AND
           (score IS NULL OR score->>'benchmark_pending'='true')
           ORDER BY score IS NOT NULL, target LIMIT 7""",
        (today,),
    ).fetchall()
    return {str(day): score_day(conn, day) for (day,) in overdue}


def drift(conn: db.DB, today: date) -> Details:
    from evidently import Report  # type: ignore[import-untyped]
    from evidently.presets import DataDriftPreset  # type: ignore[import-untyped]

    p = policy()
    days = conn.execute(
        """SELECT target,payload,score,model_version FROM dw_forecasts
           WHERE target>=%s AND target<%s AND score IS NOT NULL ORDER BY target""",
        (today - 14 * DAY, today),
    ).fetchall()
    if len(days) < 14:
        return {"warmup": len(days), "trigger": False}
    values = [[r["weekly_mw"] for r in payload] for _, payload, _, _ in days]
    old = np.concatenate(values[:7])
    new = np.concatenate(values[7:])
    delta = distance(old, new)
    report = Report([DataDriftPreset(method="wasserstein", threshold=p.drift)]).run(
        reference_data=pd.DataFrame({"weekly_mw": old}),
        current_data=pd.DataFrame({"weekly_mw": new}),
    )
    recent = days[7:]
    error = sum(r[2]["mae"] * r[2]["n"] for r in recent) / sum(r[2]["n"] for r in recent)
    limit = p.weekly_mae if db.active(conn) == "weekly" else p.model_mae
    return {
        "rolling_mae": error,
        "drift": delta,
        "trigger": delta > p.drift or error > limit,
        "error_limit": limit,
        "drift_limit": p.drift,
        "evidently": json.loads(report.json()),
    }


def run(job: str, now: datetime | None = None) -> Details:
    now = now or datetime.now(UTC)
    day = now.astimezone(LONDON).date()
    with db.connect() as conn:
        if job == "init":
            db.initialise(conn)
            return {"ready": True}
        try:
            with conn.transaction():
                lock = conn.execute(
                    "SELECT pg_try_advisory_xact_lock(hashtext(%s))", ("driftwatt-" + job,)
                ).fetchone()
                if not lock or not lock[0]:
                    return {"busy": job}
                if job == "forecast":
                    info = forecast(conn, day, now)
                elif job == "rollback":
                    info = {"active": db.rollback(conn)}
                elif job == "retrain":
                    from driftwatt.operations.retraining import retrain

                    info = retrain(conn, day)
                else:
                    info = {"ingest": ingest, "weather": weather, "score": score, "drift": drift}[
                        job
                    ](conn, day)
                db.event(conn, job, day, True, info)
                return info
        except Exception as exc:
            db.event(conn, job, day, False, {"error": type(exc).__name__})
            conn.commit()
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("job", choices=(*JOBS, "weather"))
    status = run(parser.parse_args().job)
    print({key: value for key, value in status.items() if key != "evidently"})
