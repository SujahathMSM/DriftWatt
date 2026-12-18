"""No calls to public services. Real PostgreSQL and MLflow in isolated test stores."""

import math
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from urllib.error import URLError
from uuid import uuid4

import numpy as np
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from driftwatt import sources
from driftwatt.clock import DAY, HALF, cutoff, periods
from driftwatt.operations import api, db, jobs, policy
from driftwatt.operations.policy import gate

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.fixture
def database(monkeypatch):
    dsn = os.getenv("DRIFTWATT_TEST_DSN")
    if not dsn:
        pytest.skip("No isolated PostgreSQL instance")
    schema = "ops_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            monkeypatch.setenv("DRIFTWATT_DSN", make_conninfo(dsn))
            original = db.connect

            def scoped():
                conn = original()
                conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                conn.commit()
                return conn

            monkeypatch.setattr(db, "connect", scoped)
            monkeypatch.setattr(api, "connect", scoped)
            jobs.run("init")
            yield
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def simulate(monkeypatch):
    def outturn(day):
        def value(stamp, i):
            return 20000 + 5000 * ((day.toordinal()) % 2) + i * 50

        data = [
            dict(
                settlementDate=str(day),
                settlementPeriod=i,
                startTime=t.isoformat(),
                publishTime=(t + HALF).isoformat(),
                initialDemandOutturn=value(t, i),
            )
            for t, i in periods(day).items()
        ]
        return sources.Response("fixture", cutoff(day + 2 * DAY) - HALF, {"data": data})

    def calendar(*args, **kwargs):
        return sources.Response(
            "fixture",
            datetime(2026, 1, 1, tzinfo=UTC),
            {
                k: {"division": k, "events": [{"date": "2027-01-01"}, {"date": "2026-01-01"}]}
                for k in ("scotland", "england-and-wales")
            },
        )

    def empty(*args):
        return sources.Response("fixture", datetime(2027, 1, 1, tzinfo=UTC), {"data": []})

    monkeypatch.setattr(sources, "outturn", outturn)
    monkeypatch.setattr(sources, "get", calendar)
    monkeypatch.setattr(sources, "archive", empty)
    monkeypatch.setattr(sources, "day_ahead", empty)


def test_thresholds_and_gate():
    p = policy.policy()
    assert 0 < p.margin < 1 and min(p.bias, p.drift, p.model_mae, p.weekly_mae) > 0
    if (policy.REPORT / "validation/forecasts.csv").exists():
        assert p == policy.calibrate()
    a = np.array([20000.0, 20001.0])
    checks = dict(clean=True, independent=True, stress_ok=True)
    assert not gate(p, a, a + 200, a, 1, **checks)
    for key in checks:
        assert gate(p, a, a + 200, a, 1, **{**checks, key: False})
    for pred in (a + 200, a - 201, a * np.nan, a * -1, a[1:]):
        assert gate(p, a, a + 200, pred, 1, **checks)
    assert "bias" in gate(p, a, a + 5000, a + p.bias + 10, 1, **checks)
    assert "latency" in gate(p, a, a + 200, a, math.inf, **checks)
    assert policy.distance(a, a) == 0 and policy.distance(a, a + 200) > p.drift


def test_api_failure_redaction(monkeypatch):
    monkeypatch.delenv("DRIFTWATT_DSN", raising=False)
    with TestClient(api.app) as c:
        assert c.get("/healthz").status_code == 200
        assert c.get("/readyz").status_code == 503
        assert c.get("/v1/forecasts/2026-12-02").json() == {"detail": "Forecast store unavailable"}
        assert c.get("/v1/scores/2026-02-29").status_code == 422
        assert c.post("/v1/forecasts/2026-12-02").status_code == 405


@pytest.mark.postgres
@pytest.mark.parametrize("day", [date(2026, 3, 29), date(2026, 10, 25), date(2026, 12, 18)])
def test_jobs_api_and_idempotency(database, monkeypatch, day):
    simulate(monkeypatch)
    now = cutoff(day)
    with TestClient(api.app) as c:
        assert c.get("/readyz").status_code == 200
        url = f"/v1/forecasts/{day}"
        assert c.get(url).status_code == 404
        with pytest.raises(ValueError):
            jobs.run("forecast", now)
        jobs.run("ingest", now - HALF)
        with pytest.raises(ValueError, match="Outside"):
            jobs.run("forecast", now - timedelta(seconds=1))
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: jobs.run("forecast", now), range(4)))
        assert sum("periods" in r for r in results) == 1
        assert jobs.run("forecast", now)["existing"] == str(day)
        data = c.get(url).json()
        assert len(data["periods"]) == len(periods(day))
        assert all(r["last_input"] <= now.isoformat() for r in data["periods"])
        assert c.get(f"/v1/scores/{day}").status_code == 404
        jobs.run("score", now + 2 * DAY)
        assert jobs.run("score", now + 2 * DAY) == {}
        assert c.get(f"/v1/scores/{day}").json()["score"]["n"] == len(periods(day))
        assert "driftwatt_mae" in c.get("/metrics").text
        assert c.get(url).json() == data


@pytest.mark.postgres
def test_full_lifecycle(database, monkeypatch, tmp_path):
    from driftwatt.operations.status import summary

    simulate(monkeypatch)
    monkeypatch.setattr(policy, "FILE", policy.FILE.resolve())
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.setenv("DRIFTWATT_COMMIT", "a" * 40)
    monkeypatch.chdir(tmp_path)
    for i in range(31):
        day = date(2027, 1, 1) + i * DAY
        now = cutoff(day)
        jobs.run("ingest", now - HALF)
        jobs.run("forecast", now)
        jobs.run("score", now + 2 * DAY)
    today = datetime(2027, 2, 1, 7, tzinfo=UTC)
    with db.connect() as conn:
        # Simulate generation times only in the disposable test schema.
        conn.execute("UPDATE dw_forecasts SET created_at=cutoff")
        assert summary(conn)["longest_scored_streak"] == 31
        with conn.transaction(force_rollback=True):
            conn.execute("UPDATE dw_forecasts SET score=NULL WHERE target='2027-01-16'")
            assert summary(conn)["longest_scored_streak"] == 15
    details = jobs.run("drift", today)
    assert details["trigger"] and details["evidently"]["metrics"]
    result = jobs.run("retrain", today)
    assert result["decision"] == "promoted", result
    assert "waiting" in jobs.run("retrain", today)["decision"]
    with db.connect() as conn:
        assert db.active(conn) == result["candidate"]
    day = date(2027, 2, 2)
    now = cutoff(day)
    jobs.run("ingest", now - HALF)
    assert jobs.run("forecast", now)["version"] == result["candidate"]
    assert jobs.run("rollback", today)["active"] == "weekly"
    with pytest.raises(ValueError, match="No release"):
        jobs.run("rollback", today)
    with db.connect() as conn:
        assert db.active(conn) == "weekly"


@pytest.mark.postgres
def test_benchmark_outage_and_retry(database, monkeypatch):
    simulate(monkeypatch)
    target = date(2027, 1, 25)
    now = cutoff(target)
    jobs.run("ingest", now - HALF)
    jobs.run("forecast", now)

    def offline(*args):
        raise URLError("private test message")

    with monkeypatch.context() as patch:
        patch.setattr(sources, "archive", offline)
        first = jobs.run("score", now + 2 * DAY)[str(target)]
        assert first["benchmark_pending"] and first["n"] == 48
        assert first["ndf"]["mae"] is None
        assert "driftwatt_ndf_pending 1.0" in api.metrics().body.decode()
    second = jobs.run("score", now + 2 * DAY)[str(target)]
    assert not second["benchmark_pending"] and second["mae"] == first["mae"]
    assert jobs.run("score", now + 2 * DAY) == {}
    assert jobs.run("drift", now + 2 * DAY) == {"warmup": 1, "trigger": False}
    assert jobs.run("retrain", now + 2 * DAY)["decision"] == "no trigger"


@pytest.mark.postgres
def test_failed_ingest_preserves_only_safe_event(database, monkeypatch):
    simulate(monkeypatch)

    def offline(*args):
        raise URLError("private test message")

    monkeypatch.setattr(sources, "get", offline)
    with pytest.raises(URLError):
        jobs.run("ingest", cutoff(date(2027, 1, 31)) - HALF)
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM driftwatt_snapshot").fetchone() == (0,)
        assert conn.execute("SELECT ok,details FROM dw_events").fetchone() == (
            False,
            {"error": "URLError"},
        )
    assert 'driftwatt_job_ok{job="ingest"} 0.0' in api.metrics().body.decode()


def test_research_quarantine_and_corrupt_file(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from driftwatt.operations import registry

    class FakeRegistry:
        tags = {"family": "xgboost", "status": "research"}

        def get_model_version(self, *_):
            return SimpleNamespace(tags=self.tags, run_id="sample")

        def download_artifacts(self, *_):
            return tmp_path

    fake = FakeRegistry()
    monkeypatch.setattr(registry, "client", lambda: fake)
    with pytest.raises(ValueError, match="Blocked"):
        registry.fetch("2")
    fake.tags.update(status="passed")
    (tmp_path / "xgboost.ubj").write_bytes(b"tampered")
    (tmp_path / "metadata.json").write_text('{"name":"xgboost","files":{"xgboost.ubj":"mismatch"}}')
    with pytest.raises(ValueError, match="Corrupt"):
        registry.fetch("2")


def test_empty_backup_fails(tmp_path):
    from driftwatt.operations.backup import copy_registry

    with pytest.raises(FileNotFoundError):
        copy_registry(tmp_path, tmp_path / "copy")
