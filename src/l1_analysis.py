"""Read-only S1 L1 analysis of missing direction values.

    python -m src.l1_analysis
    python -m src.l1_analysis --input data/interim/l1/s1/202507.parquet

Only detectors with direction IS NULL are analyzed. Counts refer to lane rows,
not vehicles or independent detector timestamps. Direction strings are retained
exactly (no trimming). Time is raw date + period_from: no midnight re-dating or
other L2 rules are applied. "Same day" refers to this raw source date.
Nearest non-NULL directions are found across all supplied files, on either
side of every distinct missing timestamp. A mixed timestamp may have a zero
gap. Equal-time directions are all retained rather than chosen arbitrarily.
No filling, deletion or L2 generation is performed.
"""

from __future__ import annotations

import argparse
import csv
import tempfile
import time
from pathlib import Path

import duckdb

from src.config import INTERIM_DIR, ROOT


def export(con: duckdb.DuckDBPyConnection, sql: str, path: Path) -> None:
    result = con.execute(sql)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([c[0] for c in result.description])
        while rows := result.fetchmany(10000):
            writer.writerows(rows)
    print(f"wrote {path}", flush=True)


def analyze(files: list[Path], out_dir: Path) -> None:
    started = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="l1_direction_", dir=ROOT / ".tmp") as tmp, \
            duckdb.connect() as con:
        con.execute("SET threads=4")
        con.execute("SET memory_limit='2GB'")
        con.execute("SET temp_directory=?", [tmp])
        con.read_parquet([str(p) for p in files]).create_view("raw")
        print("Finding detectors with NULL direction...", flush=True)
        con.execute("""CREATE TEMP TABLE affected AS
            SELECT detector_id, count(*) AS missing_rows
            FROM raw WHERE direction IS NULL GROUP BY detector_id""")
        print("Reading all observations of the affected detectors...", flush=True)
        con.execute("""CREATE TEMP TABLE observations AS
            SELECT r.detector_id, r.direction, r.valid,
                   cast(r.date AS DATE) AS source_date,
                   cast(r.date AS DATE) + cast(r.period_from AS TIME) AS source_time
            FROM raw r SEMI JOIN affected a ON r.detector_id IS NOT DISTINCT FROM a.detector_id""")
        export(con, """SELECT detector_id, count(*) AS total_rows,
            count(*) FILTER (WHERE direction IS NULL) AS missing_rows,
            100.0 * count(*) FILTER (WHERE direction IS NULL) / count(*) AS missing_pct,
            count(DISTINCT direction) AS nonnull_direction_values,
            min(source_time) FILTER (WHERE direction IS NULL) AS first_missing_time,
            max(source_time) FILTER (WHERE direction IS NULL) AS last_missing_time,
            count(DISTINCT source_date) FILTER (WHERE direction IS NULL) AS missing_days,
            count(*) FILTER (WHERE direction IS NULL AND valid='N') AS missing_offline_rows
            FROM observations GROUP BY detector_id ORDER BY detector_id""",
               out_dir / "detectors.csv")
        export(con, """SELECT detector_id, direction, direction IS NULL AS direction_is_null,
            count(*) AS rows,
            100.0 * count(*) / sum(count(*)) OVER (PARTITION BY detector_id) AS pct_all_rows,
            CASE WHEN direction IS NOT NULL THEN
                100.0 * count(*) / nullif(sum(count(*)) FILTER (WHERE direction IS NOT NULL)
                    OVER (PARTITION BY detector_id), 0) END AS pct_nonnull_rows,
            min(source_time) AS first_time, max(source_time) AS last_time
            FROM observations GROUP BY detector_id, direction ORDER BY detector_id, direction""",
               out_dir / "direction_distribution.csv")
        con.execute("""CREATE TEMP TABLE missing_days AS
            SELECT detector_id, source_date, min(source_time) AS first_missing_time,
                   max(source_time) AS last_missing_time
            FROM observations WHERE direction IS NULL GROUP BY detector_id, source_date""")
        export(con, """SELECT o.detector_id, o.source_date,
            d.first_missing_time, d.last_missing_time,
            o.direction, o.direction IS NULL AS direction_is_null, count(*) AS rows,
            100.0 * count(*) / sum(count(*)) OVER
                (PARTITION BY o.detector_id, o.source_date) AS pct_day_rows,
            count(*) FILTER (WHERE o.source_time < d.first_missing_time) AS before_missing_window,
            count(*) FILTER (WHERE o.source_time BETWEEN d.first_missing_time AND d.last_missing_time)
                AS within_missing_window,
            count(*) FILTER (WHERE o.source_time > d.last_missing_time) AS after_missing_window
            FROM observations o JOIN missing_days d
                ON o.detector_id IS NOT DISTINCT FROM d.detector_id AND o.source_date=d.source_date
            GROUP BY o.detector_id, o.source_date, d.first_missing_time, d.last_missing_time, o.direction
            ORDER BY o.detector_id, o.source_date, o.direction""",
               out_dir / "same_day_directions.csv")
        print("Finding nearest non-NULL directions before and after missing timestamps...", flush=True)
        con.execute("""CREATE TEMP TABLE known_times AS
            SELECT detector_id, source_time,
                   string_agg(DISTINCT direction, ' | ' ORDER BY direction) AS directions,
                   count(DISTINCT direction) AS direction_values
            FROM observations WHERE direction IS NOT NULL GROUP BY detector_id, source_time""")
        con.execute("""CREATE TEMP TABLE missing_times AS
            SELECT detector_id, source_time, count(*) AS missing_rows
            FROM observations WHERE direction IS NULL GROUP BY detector_id, source_time""")
        export(con, """WITH previous AS (
                SELECT m.*, k.source_time AS previous_time, k.directions AS previous_directions,
                       k.direction_values AS previous_direction_values
                FROM missing_times m ASOF LEFT JOIN known_times k
                    ON m.detector_id IS NOT DISTINCT FROM k.detector_id AND m.source_time>=k.source_time)
            SELECT p.*, date_diff('second', p.previous_time, p.source_time) AS previous_gap_seconds,
                cast(p.previous_time AS DATE)=cast(p.source_time AS DATE) AS previous_same_day,
                k.source_time AS next_time, k.directions AS next_directions,
                k.direction_values AS next_direction_values,
                date_diff('second', p.source_time, k.source_time) AS next_gap_seconds,
                cast(k.source_time AS DATE)=cast(p.source_time AS DATE) AS next_same_day
            FROM previous p ASOF LEFT JOIN known_times k
                ON p.detector_id IS NOT DISTINCT FROM k.detector_id AND p.source_time<=k.source_time
            ORDER BY p.detector_id, p.source_time""", out_dir / "nearest_directions.csv")
        n_detectors, n_missing = con.execute(
            "SELECT count(*), coalesce(sum(missing_rows), 0) FROM affected").fetchone()
        print(f"Done: {n_detectors:,} detectors, {n_missing:,} NULL-direction rows; "
              f"{time.perf_counter() - started:.2f}s", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=INTERIM_DIR / "l1" / "s1")
    parser.add_argument("--out-dir", type=Path,
                        default=INTERIM_DIR / "checks" / "l1_s1_direction_analysis")
    args = parser.parse_args()
    files = sorted(args.input.glob("*.parquet")) if args.input.is_dir() else [args.input]
    if not files or not all(p.is_file() for p in files):
        parser.error(f"no Parquet input files: {args.input}")
    analyze(files, args.out_dir)


if __name__ == "__main__":
    main()
