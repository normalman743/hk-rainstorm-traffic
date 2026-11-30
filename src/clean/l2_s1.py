"""Build S1 L2 using only the currently agreed cleaning rules.

    python -m src.clean.l2_s1 202405 202507 202508

Input: data/interim/l1/s1/<YYYYMM>.parquet.
Output: data/interim/l2/s1/<YYYYMM>.parquet (replaced when run).

Remove whole rows with valid=N (Detector Offline), then remove bundle/index/valid
from the output. The retained validity flag is redundant after offline filtering.
Keep only raw dates within each requested calendar month, from the first day
00:00 inclusive to the next month's first day 00:00 exclusive. Do not re-date
midnight observations: rows dated outside the month are excluded as written.
Exclude AID02215's four-row block at 2024-05-30 08:25:00, where Fast/Slow
are each listed twice with conflicting readings. Also exclude TDS90026's
three-row blocks in 2025: its recurring 3/4-lane switches cannot be reliably
reconstructed. These are project exclusions, not proven device diagnoses.
Also exclude the 40 explicitly listed isolated incomplete lane blocks (48 raw
lane rows). Identify lane counts from L1 before filtering offline rows.
Fill direction only where it is NULL and detector_id matches AID09115/AID09116
(East) or AID90008/AID90009 (West). Existing directions are unchanged.
Replace occupancy='-1' with '0' by project decision. The dictionary does not
define -1; inspected examples show short abnormal reporting states, often
across lanes together, with zero volume. Zero is a chosen substitute, not a
verified physical observation. Original values remain available in L1.
Exclude all TDS90023 rows dated 2024-05-01 through 2024-05-31: user-approved
station-month exclusion after persistent occupancy=100, implausible joint
speed/volume reporting and disagreement with nearby same-direction stations.
July/August 2025 are retained; no extra sd rule is applied.
All other fields, types and values are retained without other cleaning.
Counts and the occupancy replacement reason are recorded separately in
checks/l2_s1_<YYYYMM>_valid_counts.csv. L1 is unchanged.
"""

from __future__ import annotations

import argparse
import csv
import time as clock

import duckdb

from src.clean.s1_parse import L1_DIR
from src.config import INTERIM_DIR

L2_DIR = INTERIM_DIR / "l2"
CHECKS_DIR = INTERIM_DIR / "checks"


# Known isolated incomplete lane blocks: 40 periods / 48 raw lane rows.
# Explicit exclusions approved during the S1 restart; keys use raw L1 times.
# Listed here so execution does not depend on the old cleaning code or reports.
INCOMPLETE_LANE_BLOCKS = [
    ('AID01103', '2024-05-01', '08:20:00'),
    ('AID01111', '2024-05-01', '14:52:00'),
    ('AID01222', '2024-05-02', '03:10:00'),
    ('AID02117', '2024-05-02', '07:44:00'),
    ('AID02120', '2024-05-01', '00:45:30'),
    ('AID02120', '2024-05-01', '20:56:00'),
    ('AID02122', '2024-05-01', '04:30:00'),
    ('AID02126', '2024-05-02', '01:11:30'),
    ('AID03101', '2024-05-01', '13:07:00'),
    ('AID03103', '2024-05-01', '08:21:30'),
    ('AID03107', '2024-05-01', '07:03:30'),
    ('AID03116', '2024-05-01', '22:22:00'),
    ('AID03202', '2024-05-01', '04:00:30'),
    ('AID03203', '2024-05-01', '02:21:00'),
    ('AID03210', '2024-05-01', '23:58:30'),
    ('AID04105', '2024-05-01', '01:49:00'),
    ('AID04206', '2024-05-02', '04:19:30'),
    ('AID04212', '2024-05-02', '07:44:00'),
    ('AID04216', '2024-05-01', '06:43:30'),
    ('AID04218', '2024-05-17', '17:04:00'),
    ('AID05133', '2024-05-01', '06:36:30'),
    ('AID05227', '2024-05-01', '01:39:00'),
    ('AID05233', '2024-05-01', '01:39:00'),
    ('AID07104', '2024-05-11', '15:59:00'),
    ('AID07111', '2024-05-02', '00:02:00'),
    ('AID07124', '2024-05-01', '03:58:00'),
    ('AID07125', '2024-05-01', '23:32:00'),
    ('AID07203', '2024-05-01', '14:58:00'),
    ('AID07203', '2024-05-02', '07:44:00'),
    ('AID07206', '2024-05-01', '20:21:30'),
    ('AID07207', '2024-05-02', '07:44:00'),
    ('AID07212', '2024-05-01', '06:37:30'),
    ('AID08106', '2024-05-02', '08:22:00'),
    ('AID08202', '2024-05-01', '15:56:00'),
    ('AID08207', '2024-05-01', '06:40:30'),
    ('AID08217', '2024-05-01', '19:04:00'),
    ('AID09109', '2024-05-01', '07:50:00'),
    ('AID10106', '2024-05-01', '19:30:00'),
    ('AID10110', '2024-05-01', '01:04:30'),
    ('AID10120', '2024-05-02', '02:21:00'),
]


def build(months: list[str]) -> None:
    # Validate every requested input before replacing any output.
    for month in months:
        if len(month) != 6 or not month.isascii() or not month.isdigit():
            raise ValueError(f"expected YYYYMM, got {month!r}")
        source = L1_DIR / "s1" / f"{month}.parquet"
        if not source.is_file():
            raise FileNotFoundError(source)

    out_dir = L2_DIR / "s1"
    out_dir.mkdir(parents=True, exist_ok=True)
    CHECKS_DIR.mkdir(parents=True, exist_ok=True)
    with duckdb.connect() as con:
        con.execute("SET threads=4")
        con.execute("SET memory_limit='2GB'")
        con.execute("SET preserve_insertion_order=true")
        for month in months:
            started = clock.perf_counter()
            source = L1_DIR / "s1" / f"{month}.parquet"
            out = out_dir / f"{month}.parquet"
            part = out.with_suffix(".parquet.part")
            audit = CHECKS_DIR / f"l2_s1_{month}_valid_counts.csv"
            audit_part = audit.with_suffix(".csv.part")
            month_start = f"{month[:4]}-{month[4:]}-01"
            in_month = (f"cast(date as date) >= DATE '{month_start}' AND "
                        f"cast(date as date) < DATE '{month_start}' + INTERVAL 1 MONTH")
            before_lane_filter = f"valid IS DISTINCT FROM 'N' AND ({in_month})"
            before_station_filter = f"({before_lane_filter}) AND NOT lane_block_excluded"
            station_excluded = ("detector_id = 'TDS90023' AND "
                                "cast(date AS DATE) >= DATE '2024-05-01' AND "
                                "cast(date AS DATE) < DATE '2024-06-01'")
            retained = f"({before_station_filter}) AND NOT ({station_excluded})"
            print(f"{month}: removing bundle/index, excluding valid=N and dates outside month...",
                  flush=True)
            try:
                data = con.read_parquet(str(source))
                data.create_view("source_s1", replace=True)
                con.execute("""CREATE OR REPLACE TEMP TABLE lane_bad_blocks AS
                    SELECT detector_id, date, period_from FROM source_s1
                    WHERE detector_id='AID02215' AND date='2024-05-30'
                        AND period_from='08:25:00'
                    GROUP BY detector_id, date, period_from
                    UNION ALL
                    SELECT detector_id, date, period_from FROM source_s1
                    WHERE detector_id='TDS90026' AND date LIKE '2025-%'
                    GROUP BY detector_id, date, period_from HAVING count(*)=3""")
                con.executemany("INSERT INTO lane_bad_blocks VALUES (?, ?, ?)",
                                INCOMPLETE_LANE_BLOCKS)
                con.execute("""CREATE OR REPLACE TEMP VIEW flagged_s1 AS
                    SELECT r.*, b.detector_id IS NOT NULL AS lane_block_excluded
                    FROM source_s1 r LEFT JOIN lane_bad_blocks b
                    USING (detector_id, date, period_from)""")
                n_in, n_dropped, n_outside, n_lane_dropped, n_station_dropped, n_filled, n_occupancy_zeroed = con.execute(f"""SELECT count(*),
                    count(*) FILTER (WHERE valid = 'N'),
                    count(*) FILTER (WHERE valid IS DISTINCT FROM 'N' AND NOT ({in_month})),
                    count(*) FILTER (WHERE {before_lane_filter} AND lane_block_excluded),
                    count(*) FILTER (WHERE {before_station_filter} AND ({station_excluded})),
                    count(*) FILTER (WHERE {retained}
                        AND direction IS NULL
                        AND detector_id IN ('AID09115', 'AID09116', 'AID90008', 'AID90009')),
                    count(*) FILTER (WHERE {retained} AND occupancy = '-1')
                    FROM flagged_s1""").fetchone()
                con.table("flagged_s1").filter(retained).project(
                    """* EXCLUDE (bundle, index, valid, lane_block_excluded) REPLACE (
                        CASE
                            WHEN direction IS NULL AND detector_id IN ('AID09115', 'AID09116')
                                THEN 'East'
                            WHEN direction IS NULL AND detector_id IN ('AID90008', 'AID90009')
                                THEN 'West'
                            ELSE direction
                        END AS direction,
                        -- User-approved substitute for an undefined abnormal value.
                        -- Keep the L1 VARCHAR type; no other values are changed.
                        CASE WHEN occupancy = '-1' THEN '0' ELSE occupancy END AS occupancy
                    )""").write_parquet(str(part), compression="zstd")
                n_out = con.read_parquet(str(part)).count('*').fetchone()[0]
                if n_in != n_dropped + n_outside + n_lane_dropped + n_station_dropped + n_out:
                    raise ValueError(f"{month}: input/excluded/output row counts do not balance")
                with audit_part.open("w", encoding="utf-8-sig", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=[
                        "month", "source", "exclusion", "rows_in", "rows_excluded", "rows_out",
                        "direction_rows_filled", "occupancy_minus1_to_zero_rows",
                        "occupancy_replacement_reason", "month_start_inclusive",
                        "rows_excluded_outside_month_after_offline",
                        "rows_excluded_lane_blocks_after_other_filters", "lane_exclusion_reason",
                        "rows_excluded_station_month_after_other_filters", "station_month_exclusion_reason"])
                    writer.writeheader()
                    writer.writerow({"month": month, "source": str(source),
                                     "exclusion": "valid=N (Detector Offline)",
                                     "rows_in": n_in, "rows_excluded": n_dropped, "rows_out": n_out,
                                     "month_start_inclusive": month_start,
                                     "rows_excluded_outside_month_after_offline": n_outside,
                                     "rows_excluded_lane_blocks_after_other_filters": n_lane_dropped,
                                     "lane_exclusion_reason": (
                                         "AID02215 2024-05-30 08:25:00: two lanes become four "
                                         "conflicting records then revert. TDS90026 2025: "
                                         "exclude three-row blocks during recurring 3/4-lane "
                                         "reporting switches; reconstruction is unsupported. "
                                         "Also exclude the 40 listed isolated incomplete lane blocks. "
                                         "Project exclusions; raw L1 retained."),
                                     "rows_excluded_station_month_after_other_filters": n_station_dropped,
                                     "station_month_exclusion_reason": (
                                         "User decision: exclude all TDS90023 records dated "
                                         "2024-05-01 through 2024-05-31. Persistent occupancy=100 "
                                         "and inconsistent joint speed/volume reporting, unlike "
                                         "nearby same-direction stations. July/August 2025 retained. "
                                         "Exact equipment cause unconfirmed; raw L1 retained."),
                                     "direction_rows_filled": n_filled,
                                     "occupancy_minus1_to_zero_rows": n_occupancy_zeroed,
                                     "occupancy_replacement_reason": (
                                         "User decision: replace occupancy=-1 with 0. "
                                         "The dictionary does not define -1; inspected examples "
                                         "show brief abnormal reporting, often simultaneous across "
                                         "lanes, with zero volume. 0 is a project substitute, "
                                         "not a verified physical measurement; L1 retains originals.")})
                part.replace(out)
                audit_part.replace(audit)
            finally:
                part.unlink(missing_ok=True)
                audit_part.unlink(missing_ok=True)
            print(f"{month}: input={n_in:,}, excluded valid=N={n_dropped:,}, "
                  f"excluded outside month after offline={n_outside:,}, "
                  f"excluded lane blocks after other filters={n_lane_dropped:,}, "
                  f"excluded station-month after other filters={n_station_dropped:,}, "
                  f"output={n_out:,}, direction filled={n_filled:,}, "
                  f"occupancy -1 to 0={n_occupancy_zeroed:,}; audit={audit}", flush=True)
            print(f"{month}: wrote {out} in {clock.perf_counter() - started:.2f}s", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("months", nargs="+", help="YYYYMM, e.g. 202405")
    build(ap.parse_args().months)


if __name__ == "__main__":
    main()
