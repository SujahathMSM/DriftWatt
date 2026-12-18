"""Fixed development dates and resumable collection using the Phase 1 clients."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from driftwatt import sources
from driftwatt.clock import DAY, cutoff
from driftwatt.snapshots import encode, load, save
from driftwatt.validation import Reading, validate

# All later dates are excluded from development, even beyond the reserved quarter.
TEST_START = date(2026, 9, 1)
TEST_END = date(2026, 11, 30)
STARTS = (date(2025, 1, 13), date(2025, 3, 30), date(2025, 7, 14), date(2025, 10, 26))
TARGETS = tuple(start + i * DAY for start in STARTS for i in range(8))
MANIFEST = Path("data/snapshots/phase2.json")
RAW = Path("data/raw")


def required(targets: tuple[date, ...]) -> list[date]:
    if not targets or tuple(sorted(set(targets))) != targets:
        raise ValueError("Targets must be unique and increasing")
    if targets[-1] >= TEST_START:
        raise ValueError("Final test boundary crossed")
    return sorted({day - lag * DAY for day in targets for lag in (0, 2, 7)})


def prepare() -> None:
    """Download missing dates only. Pin one verified raw capture per date."""
    days = required(TARGETS)
    paths: dict[str, str] = {}
    if MANIFEST.exists():
        print("Using existing manifest", MANIFEST)
        return
    for day in days:
        for path in sorted((RAW / str(day)).glob("*.json")):
            target, mode, _ = load(path)
            if target == day and (mode == "all" or (day not in TARGETS and mode == "actual")):
                paths[str(day)] = path.stem
                break
    missing = [day for day in days if str(day) not in paths]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for start in STARTS:
            block = [day for day in missing if start - 7 * DAY <= day <= start + 7 * DAY]
            shared = {}
            if any(day in TARGETS for day in block):
                shared["holidays"] = sources.get(sources.HOLIDAYS)
                forecasts = {
                    city: pool.submit(sources.weather, city, start, start + 7 * DAY)
                    for city in sources.CITIES
                }
                shared.update({city: job.result() for city, job in forecasts.items()})

            def capture(day: date, common: dict[str, sources.Response] = shared) -> Path:
                raw = sources.collect(day, "actual")
                mode = "actual"
                if day in TARGETS:
                    mode = "all"
                    raw.update(common)
                    raw["history"] = sources.day_ahead(cutoff(day))
                    raw["archive"] = sources.archive(day)
                return save(day, mode, raw)

            for path in pool.map(capture, block):
                paths[path.parent.name] = path.stem
                print("Saved", path.parent.name, flush=True)
    if set(paths) != {str(day) for day in days}:
        raise ValueError("Incomplete capture")
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_bytes(encode(paths))


def dataset(manifest: Path = MANIFEST, targets: tuple[date, ...] = TARGETS) -> list[Reading]:
    days = required(targets)
    pins = json.loads(manifest.read_bytes())
    rows = []
    for day in days:
        digest = pins[str(day)]
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Invalid snapshot identifier")
        target, mode, raw = load(RAW / str(day) / f"{digest}.json")
        if target != day or mode == "inputs" or (day in targets and mode != "all"):
            raise ValueError(f"Wrong snapshot for {day}")
        rows.extend(validate(day, mode, raw))
    return rows


if __name__ == "__main__":
    prepare()
    print("Validated readings", len(dataset()))
