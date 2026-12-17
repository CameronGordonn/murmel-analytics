"""murmel-analytics: build and query a local data warehouse from Murmel's backup snapshots."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from .project import EXPECTED_SCHEMA, ROOT, TRANSFORM, default_backups, default_warehouse, transform


def print_drift(warehouse: Path) -> None:
    from .analysis import connect
    from .schema import drift, drift_text

    con = connect(warehouse)
    try:
        print(drift_text(drift(con)))
    finally:
        con.close()


def health_note(warehouse: Path, save: bool) -> int:
    """Print the health note; after a refresh also save it next to the warehouse and send alerts if configured."""
    from .analysis import connect
    from .health import check, note_text, notify, write

    con = connect(warehouse)
    try:
        h = check(con)
    finally:
        con.close()
    print(note_text(h))
    if save:
        write(h, warehouse.parent)
        try:
            if notify(h):
                print("health: alert sent")
        except OSError as e:
            print(f"health: couldn't send the alert ({e})")
    return 0


def schema_command(a: argparse.Namespace) -> int:
    if a.accept:
        import duckdb

        from .schema import accept

        con = duckdb.connect(str(a.warehouse), read_only=True)
        try:
            n = accept(con, EXPECTED_SCHEMA)
        finally:
            con.close()
        print(f"schema: wrote {n} entries to {EXPECTED_SCHEMA.relative_to(ROOT)}; rebuilding the drift check")
        ok = transform(a.warehouse)
    else:
        ok = True
    print_drift(a.warehouse)
    return 0 if ok else 1


def report(a: argparse.Namespace) -> int:
    import numpy as np

    from .analysis import connect
    from .launch import PLAN, excluded, launch_report, load_daily, report_text
    from .rates import funnel, funnel_text

    con = connect(a.warehouse)
    try:
        rows = load_daily(con)
    finally:
        con.close()
    if a.command == "launch":
        if not a.day:
            print("launch: give --day, the Pacific day of the first launch post")
            return 2
        print(report_text(launch_report(rows, a.day)))
        return 0
    since = a.since or PLAN.baseline_from
    mask = (rows["day"] >= np.datetime64(since)) & ~excluded(rows["day"], PLAN)
    totals = {k: float(v[mask].sum()) for k, v in rows.items() if k != "day"}
    left_out = ", ".join(str(d) for d in PLAN.baseline_excluded if d >= since)
    print(
        f"Funnel, {since} to {rows['day'].max()} ({int(mask.sum())} complete days"
        f"{f'; left out: {left_out}' if left_out else ''}); 90% ranges:"
    )
    print(funnel_text(funnel(totals)))
    return 0


def trial_command(a: argparse.Namespace) -> int:
    from .analysis import connect
    from .trial import power_text, run_in_stats, verdict_text

    if a.command == "trial-power" and not a.from_run_in:
        print(power_text(None, a.sims))
        return 0
    con = connect(a.warehouse)
    try:
        if a.command == "trial-power":
            run_in = run_in_stats(con)
            if run_in is None:
                print("trial-power: no run-in rows (17-23 Dec) in the warehouse yet; showing the grid only.\n")
            print(power_text(run_in, a.sims))
        else:
            print(verdict_text(con, ilo=a.ilo, interim=a.interim))
    finally:
        con.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    from .extract import extract

    p = argparse.ArgumentParser(prog="murmel-analytics", description=__doc__)
    p.add_argument(
        "command",
        choices=[
            "refresh",
            "extract",
            "transform",
            "funnel",
            "launch",
            "schema",
            "health",
            "docs",
            "export-public",
            "trial-power",
            "trial-verdict",
        ],
        help="refresh = extract then transform; funnel = post-to-sale rates; launch = the pre-registered launch report;"
        " schema = how auto_ai's data differs from the expected shape; health = the health note;"
        " docs = generate the dbt docs site (lineage graph) into transform/target;"
        " export-public = aggregate-only JSON for the public page (--out);"
        " trial-power = what the recall trial's plan can detect (--from-run-in, --sims);"
        " trial-verdict = the recall trial's P1, P2, guardrails and Ilo's measures (--interim, --ilo)",
    )
    p.add_argument(
        "--backups",
        type=Path,
        default=default_backups(),
        help="folder of world-*.db snapshots (default: $MURMEL_BACKUPS or ~/hamlet-backups)",
    )
    p.add_argument(
        "--warehouse", type=Path, default=default_warehouse(), help="DuckDB file (default: $MURMEL_WAREHOUSE or ./warehouse/murmel.duckdb)"
    )
    p.add_argument("--day", type=date.fromisoformat, help="launch: day 0, the Pacific day of the first launch post (YYYY-MM-DD)")
    p.add_argument("--accept", action="store_true", help="schema: take the current shape as the expected one (rewrites the seed)")
    p.add_argument(
        "--out", type=Path, default=ROOT / "warehouse" / "public", help="export-public: folder to write (default: warehouse/public)"
    )
    p.add_argument(
        "--since", type=date.fromisoformat, help="funnel: first day to include (default: when the keeper's visits stopped counting)"
    )
    p.add_argument("--from-run-in", action="store_true", help="trial-power: also use the sd observed on 17-23 Dec in the warehouse")
    p.add_argument("--sims", type=int, default=4000, help="trial-power: simulated trials per cell (default 4000)")
    p.add_argument("--interim", action="store_true", help="trial-verdict: the interim look after day 7, guardrails only")
    p.add_argument("--ilo", default="neighbour", help="trial-verdict: Ilo's being id (default: neighbour)")
    a = p.parse_args(argv)

    if a.command in ("funnel", "launch"):
        return report(a)
    if a.command == "schema":
        return schema_command(a)
    if a.command == "export-public":
        from .analysis import connect
        from .public import export

        con = connect(a.warehouse)
        try:
            written = export(con, a.out)
        finally:
            con.close()
        print(f"export-public: {a.out}: " + ", ".join(f"{k} {n}" for k, n in written.items()))
        return 0
    if a.command in ("trial-power", "trial-verdict"):
        return trial_command(a)
    if a.command == "health":
        return health_note(a.warehouse, save=False)
    if a.command == "docs":
        ok = transform(a.warehouse, "docs generate")
        print(
            f"docs: {'wrote ' + str(TRANSFORM / 'target' / 'index.html') + '; open it, or: uv run dbt docs serve --project-dir transform --profiles-dir transform' if ok else 'FAILED'}"
        )
        return 0 if ok else 1

    if a.command in ("refresh", "extract"):
        loaded = extract(a.backups, a.warehouse)
        print(f"extract: {len(loaded)} new snapshot(s)" + (f", newest {loaded[-1].file}: {loaded[-1].rows}" if loaded else ""))
    if a.command in ("refresh", "transform"):
        ok = transform(a.warehouse)
        print("transform: ok" if ok else "transform: FAILED (see transform/logs/dbt.log)")
        if ok:
            print_drift(a.warehouse)
            health_note(a.warehouse, save=True)
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
