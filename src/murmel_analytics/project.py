"""Where the project's files are, and running dbt against the warehouse."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRANSFORM = ROOT / "transform"


def default_backups() -> Path:
    return Path(os.environ.get("MURMEL_BACKUPS", Path.home() / "hamlet-backups")).expanduser()


def default_warehouse() -> Path:
    return Path(os.environ.get("MURMEL_WAREHOUSE", ROOT / "warehouse" / "murmel.duckdb")).expanduser()


def transform(warehouse: Path, command: str = "build", being: str | None = None) -> bool:
    """Run dbt (build = run the models and their tests) against the warehouse. `being` picks whose rows the staging
    models read (auto_ai #186/#187); left out, the project's default, Murmel."""
    # A separate process, so dbt's DuckDB connection is closed when it finishes (DuckDB allows one writer per file).
    dbt = Path(sys.executable).parent / "dbt"
    env = {**os.environ, "MURMEL_WAREHOUSE": str(warehouse.resolve())}
    res = subprocess.run(
        [
            str(dbt),
            *command.split(),
            "--project-dir",
            str(TRANSFORM),
            "--profiles-dir",
            str(TRANSFORM),
            "--quiet",
            *(["--vars", json.dumps({"being": being})] if being else []),
        ],
        env=env,
    )
    return res.returncode == 0


EXPECTED_SCHEMA = TRANSFORM / "seeds" / "expected_schema.csv"
