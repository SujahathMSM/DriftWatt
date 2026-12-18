"""Resumable Phase 3 capture. Development and final test have separate manifests."""

import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from driftwatt import sources
from driftwatt.clock import DAY, cutoff
from driftwatt.development import TEST_END, TEST_START
from driftwatt.snapshots import encode, load, save
from driftwatt.validation import Reading, demand

FIRST = date(2025, 1, 1)
STARTS = (date(2025, 9, 1), date(2025, 12, 1), date(2026, 3, 1), date(2026, 6, 1))
WINDOW = 14
ROOT = Path("data/snapshots/phase3")


def dates(first: date, last: date) -> list[date]:
    return [first + i * DAY for i in range((last - first).days + 1)]


def split(test: bool) -> tuple[date, date, list[date]]:
    if test:
        return TEST_START, TEST_END, dates(TEST_START, TEST_END)
    targets = [start + i * DAY for start in STARTS for i in range(WINDOW)]
    if max(targets) >= TEST_START:
        raise ValueError("Validation overlaps final test")
    return FIRST, TEST_START - DAY, targets


def manifest(test: bool) -> Path:
    return ROOT / ("test.json" if test else "development.json")


def requests(test: bool) -> dict[str, tuple[date, date]]:
    first, last, targets = split(test)
    jobs = {f"indo/{day}": (day, min(day + 13 * DAY, last)) for day in dates(first, last)[::14]}
    jobs.update({f"ndf/{day}": (day, day) for day in targets})
    return jobs


def capture(job: tuple[str, tuple[date, date]]) -> tuple[str, str]:
    name, (start, end) = job
    series = name.split("/")[0]
    folder = ROOT / series
    existing = sorted((folder / str(start)).glob("*.json"))
    if existing:
        path = existing[0]
        day, mode, _ = load(path)
        if day != start or mode != name:
            raise ValueError(f"Wrong capture {path}")
    else:
        if series == "indo":
            raw = {
                "outturn": sources.get(
                    f"{sources.ELEXON}/demand/outturn",
                    settlementDateFrom=start.isoformat(),
                    settlementDateTo=end.isoformat(),
                    format="json",
                )
            }
        else:
            raw = {"archive": sources.archive(start), "history": sources.day_ahead(cutoff(start))}
        path = save(start, name, raw, folder)
    return name, path.stem


def prepare(*, test: bool = False) -> None:
    if manifest(test).exists():
        return
    jobs = requests(test)
    pins = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i, (name, digest) in enumerate(pool.map(capture, jobs.items()), 1):
            pins[name] = digest
            if i % 10 == 0:
                print(f"{i}/{len(jobs)} captured", flush=True)
    manifest(test).write_bytes(encode(pins))


def readings(*, test: bool = False) -> list[Reading]:
    pins = json.loads(manifest(test).read_bytes())
    jobs = requests(test)
    if jobs.keys() != pins.keys():
        raise ValueError("Manifest differs from date plan")
    rows = []
    for name, (start, end) in jobs.items():
        day, mode, raw = load(ROOT / name / (pins[name] + ".json"))
        if (day, mode) != (start, name):
            raise ValueError(f"Wrong snapshot {name}")
        if name.startswith("ndf/"):
            rows.extend(demand(day, raw, False))
            continue
        response = raw["outturn"]
        grouped = defaultdict(list)
        for record in response.body["data"]:
            grouped[record["settlementDate"]].append(record)
        for target in dates(start, end):
            source = sources.Response(
                response.url, response.ingested_at, {"data": grouped[str(target)]}
            )
            rows.extend(demand(target, {"outturn": source}, True))
    return rows


if __name__ == "__main__":
    prepare()
    print("Development readings", len(readings()))
