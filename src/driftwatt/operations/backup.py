"""Use SQLite's online backup API, then copy immutable MLflow files."""

import os
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path


def copy_registry(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    db = source.resolve() / "tracking.db"
    if not db.exists():
        raise FileNotFoundError("No registry database")
    with (
        closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as original,
        closing(sqlite3.connect(destination / "tracking.db")) as target,
    ):
        original.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("Registry backup failed integrity check")
    if (source / "files").exists():
        shutil.copytree(source / "files", destination / "files", dirs_exist_ok=True)


if __name__ == "__main__":
    copy_registry(
        Path(os.getenv("DW_REGISTRY", "/registry")).resolve(),
        Path("/backup") / str(datetime.now(UTC).date()),
    )
