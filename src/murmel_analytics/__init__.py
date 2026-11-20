"""murmel-analytics: a local data warehouse built from Murmel's backup snapshots."""

from __future__ import annotations

import argparse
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


def transform(warehouse: Path, command: str = "build") -> bool:
    """Run dbt (build = run the models and their tests) against the warehouse."""
    # A separate process, so dbt's DuckDB connection is closed when it finishes (DuckDB allows one writer per file).
    dbt = Path(sys.executable).parent / "dbt"
    env = {**os.environ, "MURMEL_WAREHOUSE": str(warehouse.resolve())}
    res = subprocess.run([str(dbt), command, "--project-dir", str(TRANSFORM), "--profiles-dir", str(TRANSFORM), "--quiet"], env=env)
    return res.returncode == 0


def main(argv: list[str] | None = None) -> int:
    from .extract import extract

    p = argparse.ArgumentParser(prog="murmel-analytics", description=__doc__)
    p.add_argument("command", choices=["refresh", "extract", "transform"], help="refresh = extract then transform")
    p.add_argument("--backups", type=Path, default=default_backups(), help="folder of world-*.db snapshots (default: $MURMEL_BACKUPS or ~/hamlet-backups)")
    p.add_argument("--warehouse", type=Path, default=default_warehouse(), help="DuckDB file (default: $MURMEL_WAREHOUSE or ./warehouse/murmel.duckdb)")
    a = p.parse_args(argv)

    if a.command in ("refresh", "extract"):
        loaded = extract(a.backups, a.warehouse)
        print(f"extract: {len(loaded)} new snapshot(s)" + (f", newest {loaded[-1].file}: {loaded[-1].rows}" if loaded else ""))
    if a.command in ("refresh", "transform"):
        ok = transform(a.warehouse)
        print("transform: ok" if ok else "transform: FAILED (see transform/logs/dbt.log)")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
