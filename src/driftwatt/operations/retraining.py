"""A challenger can replace the incumbent only on fresh, disjoint, scored dates."""

import hashlib
import os
import tempfile
from datetime import date
from pathlib import Path
from time import perf_counter

import numpy as np

from driftwatt.clock import DAY, cutoff, periods
from driftwatt.design import COLUMNS, Design, Matrix, labels
from driftwatt.development import TEST_END
from driftwatt.models import Regressor, fit
from driftwatt.operations import db, registry
from driftwatt.operations.jobs import Details, history
from driftwatt.operations.policy import gate, policy
from driftwatt.snapshots import encode


def stress(model: Regressor, x: Matrix, limit: float) -> bool:
    # Exercise the repeated hour and the two subsequent ambiguous source lags.
    early = x[(x[:, COLUMNS.index("hour_cos")] > 0.9)][:64].copy()
    if not len(early):
        return False
    normal = model.predict(early)
    for bits in ((1, 1, 1), (0, 1, 0), (0, 0, 1)):
        early[:, 9:12] = bits
        altered = model.predict(early)
        if min(altered) <= 0 or np.max(np.abs(altered - normal)) > limit:
            return False
    return True


def retrain(conn: db.DB, today: date) -> Details:
    conn.execute("SELECT pg_advisory_xact_lock(64414)")
    latest = conn.execute(
        """SELECT details FROM dw_events WHERE job='drift' AND day=%s AND ok
                          ORDER BY id DESC LIMIT 1""",
        (today,),
    ).fetchone()
    if not latest:
        raise ValueError("Missing drift assessment")
    if today.day != 1 and not latest[0]["trigger"]:
        return {"decision": "no trigger"}
    starts = today - 14 * DAY
    if starts - 7 * DAY <= TEST_END:
        return {"decision": "waiting for fresh post-test data"}
    done = conn.execute(
        """SELECT 1 FROM dw_events WHERE job='retrain' AND ok AND
                         details ? 'candidate' AND day>=%s""",
        (starts + DAY,),
    ).fetchone()
    if done:
        return {"decision": "waiting for independent comparison window"}
    first = conn.execute(
        """SELECT min(target) FROM dw_forecasts WHERE score IS NOT NULL
                        AND target>%s""",
        (TEST_END + 7 * DAY,),
    ).fetchone()
    if not first or not first[0]:
        return {"decision": "no scored history"}
    begin = max(first[0], starts - 91 * DAY)
    end = starts - 2 * DAY
    if (end - begin).days + 1 < 14:
        return {"decision": "warmup", "required": "14 training, 1 purge and 14 comparison days"}
    count = conn.execute(
        """SELECT count(*) FROM dw_forecasts WHERE target>=%s AND target<%s
                         AND score IS NOT NULL""",
        (begin, today),
    ).fetchone()
    if not count or count[0] != (today - begin).days:
        return {"decision": "incomplete daily scores"}
    rows = history(conn, begin - 7 * DAY, today - DAY)
    training = Design.create(rows, begin, end, live=True)
    # A delayed first capture must never become a retroactive training label.
    boundary = cutoff(starts)
    observations = []
    for row in training.rows:
        value = rows.select("INDO", row.valid_time, boundary, live=True)
        if value is None:
            return {"decision": "training labels unavailable at comparison cutoff"}
        observations.append(value.value)
    truth = np.asarray(observations)
    recent = Design.create(rows, starts, today - DAY, live=True)
    target = labels(rows, recent.rows, cutoff(today + DAY))
    current = db.active(conn)
    if current == "weekly":
        champion = recent.x[:, COLUMNS.index("lag_7d_mw")]
    else:
        model, tags = registry.fetch(current)
        if date.fromisoformat(tags["trained_through"]) >= starts:
            return {"decision": "incumbent training overlap"}
        champion = model.predict(recent.x)
    p = policy()
    challenger = fit("xgboost", p.params, training.x, truth)
    estimate = challenger.predict(recent.x)
    times = []
    for _ in range(20):
        start = perf_counter()
        challenger.predict(recent.x[:50])
        times.append(1000 * (perf_counter() - start))
    latency = float(np.quantile(times, 0.95))
    reasons = gate(
        p,
        target,
        champion,
        estimate,
        latency,
        clean=len(target) == sum(len(periods(starts + i * DAY)) for i in range(14)),
        independent=end < starts,
        stress_ok=stress(challenger, recent.x, p.model_mae),
    )
    scores = {
        "mae": float(np.mean(np.abs(estimate - target))),
        "incumbent_mae": float(np.mean(np.abs(champion - target))),
        "bias": float(np.mean(estimate - target)),
        "latency_ms_p95": latency,
    }
    pins = conn.execute(
        """SELECT digest FROM driftwatt_snapshot WHERE target BETWEEN %s AND %s
                         ORDER BY digest""",
        (begin - 7 * DAY, today - DAY),
    ).fetchall()
    source = Path(__file__).resolve().parents[1]
    source_hash = hashlib.sha256(
        encode(
            {
                str(path.relative_to(source).as_posix()): hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
                for path in sorted(source.rglob("*"))
                if path.suffix in {".py", ".sql"}
            }
        )
    ).hexdigest()
    manifest = encode(
        {
            "digests": [r[0] for r in pins],
            "from": begin,
            "through": end,
            "evaluation_start": starts,
            "evaluation_end": today - DAY,
            "policy": p.validation_sha256,
            "incumbent": current,
            "source_sha256": source_hash,
            "reasons": reasons,
        }
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        challenger.save(path)
        (path / "lineage.json").write_bytes(manifest)
        version = registry.publish(
            path,
            "xgboost",
            p.params,
            {
                "data_version": hashlib.sha256(manifest).hexdigest(),
                "commit": os.environ["DRIFTWATT_COMMIT"],
                "source_sha256": source_hash,
                "trained_through": str(end),
                "status": "rejected" if reasons else "passed",
                "decision": ",".join(reasons) or "approved",
            },
            scores,
            path / "lineage.json",
        )
    result = {
        "candidate": version,
        "prior": current,
        "reasons": reasons,
        "metrics": scores,
        "decision": "kept incumbent" if reasons else "promoted",
    }
    if not reasons:
        saved, _ = registry.fetch(version)
        np.testing.assert_allclose(saved.predict(recent.x), estimate, rtol=1e-6)
        db.release(conn, version, "promote", result)
    return result
