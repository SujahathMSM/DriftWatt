"""Read-only forecast service. Model inference runs in scheduled jobs."""

from datetime import date
from typing import Any

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    generate_latest,
)

from driftwatt.operations.db import connect

app = FastAPI(title="DriftWatt", version="1.0", description="Great Britain national demand, MW")
registry = CollectorRegistry()
requests = Counter(
    "driftwatt_http_requests", "HTTP requests by status", ["status"], registry=registry
)


@app.middleware("http")
async def count(request: Request, call_next: Any) -> Response:
    try:
        response: Response = await call_next(request)
    except Exception:
        requests.labels("500").inc()
        raise
    requests.labels(str(response.status_code)).inc()
    return response


@app.exception_handler(psycopg.Error)
def unavailable(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": "Forecast store unavailable"}, status_code=503)


@app.get("/healthz")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz")
def ready() -> dict[str, str]:
    with connect() as conn:
        conn.execute("SELECT target FROM dw_forecasts LIMIT 1")
    return {"status": "ready"}


def record(target: date, score: bool) -> dict[str, Any]:
    with connect() as conn:
        row = conn.execute(
            "SELECT cutoff,created_at,model_version,payload,score "
            "FROM dw_forecasts WHERE target=%s",
            (target,),
        ).fetchone()
    if not row or (score and not row[4]):
        raise HTTPException(404, "Score unavailable" if score else "Forecast unavailable")
    return {
        "target": target,
        "cutoff": row[0],
        "generated": row[1],
        "model_version": row[2],
        "unit": "MW",
        "score" if score else "periods": row[4] if score else row[3],
        "credit": "Contains BMRS data © Elexon Limited copyright and database right "
        f"{target.year}.",
        "licence": "https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/",
    }


@app.get("/v1/forecasts/{target}")
def forecast(target: date) -> dict[str, Any]:
    return record(target, False)


@app.get("/v1/scores/{target}")
def score(target: date) -> dict[str, Any]:
    return record(target, True)


@app.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    current = CollectorRegistry()
    with connect() as conn:
        events = conn.execute("""SELECT DISTINCT ON(job) job,ok,extract(epoch FROM occurred),details
                                 FROM dw_events ORDER BY job,id DESC""").fetchall()
        latest = conn.execute("""SELECT score FROM dw_forecasts WHERE score IS NOT NULL
                             ORDER BY target DESC LIMIT 1""").fetchone()
        success = conn.execute("""SELECT job,extract(epoch FROM max(occurred)) FROM dw_events
                              WHERE ok GROUP BY job""").fetchall()
    status = Gauge("driftwatt_job_ok", "Latest execution succeeded", ["job"], registry=current)
    stamp = Gauge(
        "driftwatt_success_seconds", "Latest successful Unix timestamp", ["job"], registry=current
    )
    for job, at in success:
        stamp.labels(job).set(float(at))
    for job, ok, _, info in events:
        status.labels(job).set(int(ok))
        if job == "drift" and ok:
            for key in ("drift", "rolling_mae", "trigger", "drift_limit", "error_limit"):
                if info.get(key) is not None:
                    Gauge("driftwatt_" + key, key, registry=current).set(float(info[key]))
    if latest:
        Gauge("driftwatt_ndf_pending", "Benchmark pending", registry=current).set(
            int(latest[0].get("benchmark_pending", False))
        )
        for key in ("mae", "bias", "rmse", "mape_pct"):
            Gauge("driftwatt_" + key, key, registry=current).set(latest[0][key])
    return Response(
        generate_latest(registry) + generate_latest(current),
        headers={"Content-Type": CONTENT_TYPE_LATEST},
    )
