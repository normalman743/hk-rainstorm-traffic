"""Batch pipeline for the forecast data, any months: raw bundles -> L1 -> L2 -> L3 (15 and 5 min).

    python -m src.pipeline 202404 202405 ... 202510          # every stage that is not done yet
    python -m src.pipeline <months> --from l2                 # start at a stage
    python -m src.pipeline <months> --force                   # redo every stage

Reuses the existing steps unchanged; only the sources the forecast needs (S1, S3, S7):
    check  the raw monthly bundles of S1, S3 and S7 are on disk (download them with
           `python -m hkgovdata.download run plans/forecast_wet_season.json --out data/raw --yes`)
    l1     src.clean.manifest (S1, S3, S7 only), s1_periods + s1_parse (S1), s3_parse, s7_parse
    l2     data/cleaning/l2_s1.py <months> (the agreed S1 rules), data/cleaning/l2_s3.py; then
           data/interim/l2/s3/rain.parquet, the format src.l3 and src.analysis.forecast read
           (period_start / period_end), from l2_s3's rain_clean.parquet
    l3     src.l3 default and minutes=5 for the months (L3_MONTHS), as data/interim/l3/
    s7     removes data/interim/forecast/s7_points.parquet so that src.analysis.forecast
           extracts the S7 grid points again for all months
Each stage is skipped when its outputs for every month exist (unless --force or --from).
Not included: S13 (incident features added nothing, report/results/forecast_h30_features_xgboost.json),
S9, S11, S12. S2, S4, S5, S6 L2 are used as they are (they cover 2024-2025).
A log line per step with its time; the steps print their own progress.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

import duckdb

from src.config import INTERIM_DIR, ROOT

RAW = ROOT / "data" / "raw"
L1, L2, L3 = INTERIM_DIR / "l1", INTERIM_DIR / "l2", INTERIM_DIR / "l3"
BUNDLES = {  # source -> folder of its monthly bundles under data/raw
    "S1": "resource.data.one.gov.hk/td/traffic-detectors/rawSpeedVol-all.xml/bundle",
    "S3": "rss.weather.gov.hk/rss/CurrentWeather.xml/bundle",
    "S7": "data.weather.gov.hk/weatherAPI/hko_data/F3/Gridded_rainfall_nowcast.csv/bundle",
}
RESOURCES = ["rawSpeedVol-all.xml", "CurrentWeather.xml", "Gridded_rainfall_nowcast.csv"]
STAGES = ["check", "l1", "l2", "l3", "s7"]


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def run(cmd: list[str], env: dict | None = None) -> None:
    log("$ " + " ".join(cmd))
    start = time.time()
    subprocess.run(cmd, check=True, cwd=ROOT, env={**os.environ, **(env or {})})
    log(f"  done in {time.time() - start:.0f} s")


def py(*args: str) -> list[str]:
    return [sys.executable, *args]


def check(months: list[str]) -> list[str]:
    missing = [f"{src} {m}" for src, folder in BUNDLES.items() for m in months
               if not (RAW / folder / f"{m}01.zip").is_file()]
    for m in missing:
        log(f"  missing raw bundle: {m}")
    if missing:
        raise SystemExit("download first: python -m hkgovdata.download run plans/forecast_wet_season.json "
                         "--out data/raw --yes")
    log(f"  raw bundles present for {len(months)} months")
    return missing


def done(paths) -> bool:
    return all(p.is_file() for p in paths)


def l1(months: list[str]) -> None:
    run(py("-m", "src.clean.manifest", *months, "--source", *RESOURCES))
    run(py("-m", "src.clean.s1_periods", "--source", "s1"))
    run(py("-m", "src.clean.s1_parse", "--source", "s1"))
    run(py("-m", "src.clean.s3_parse"))
    run(py("-m", "src.clean.s7_parse"))


def l1_done(months: list[str]) -> bool:
    return done([L1 / d / f"{m}.parquet" for d in ("s1", "s3_bulletins", "s3_rain", "s7") for m in months])


def l2(months: list[str], force: bool) -> None:
    todo = [m for m in months if force or not (L2 / "s1" / f"{m}.parquet").is_file()]
    for i, m in enumerate(todo, 1):  # one month per call: progress and resumable
        log(f"  S1 L2 month {i}/{len(todo)}: {m}")
        run(py("data/cleaning/l2_s1.py", m))
    run(py("data/cleaning/l2_s3.py"))
    out = L2 / "s3" / "rain.parquet"
    with duckdb.connect() as con:
        # rain_clean uses short district names ("North"); S2 rain_district, which src.l3 joins on, has
        # "North District" for five of them.
        con.sql(f"""copy (select r.period_from as period_start, r.period_to as period_end,
                                 coalesce(s.rain_district, r.district) as district,
                                 r.low, r.high, cast(null as varchar) as l2_rule
                          from read_parquet('{L2 / 's3' / 'rain_clean.parquet'}') r
                          left join (select distinct rain_district
                                     from read_parquet('{L2 / 's2' / 'detectors.parquet'}')) s
                            on s.rain_district in (r.district, r.district || ' District')
                          order by all)
                    to '{out}' (format parquet)""")
        n, a, b = con.sql(f"select count(*), min(period_start), max(period_end) from read_parquet('{out}')").fetchall()[0]
        unmatched = con.sql(f"""select distinct rain_district from read_parquet('{L2 / 's2' / 'detectors.parquet'}')
                                except select district from read_parquet('{out}')""").fetchall()
        if unmatched:
            raise ValueError(f"S2 rain districts without rain rows: {unmatched}")
    log(f"  {out.name}: {n:,} rows, {a} .. {b}")


def l2_done(months: list[str]) -> bool:
    return done([L2 / "s1" / f"{m}.parquet" for m in months] + [L2 / "s3" / "rain.parquet"])


def l3(months: list[str]) -> None:
    env = {"L3_MONTHS": ",".join(months)}
    run(py("-m", "src.l3"), env)
    run(py("-m", "src.l3", "minutes=5"), env)
    with duckdb.connect() as con:
        for name in ("default", "minutes=5"):
            got = con.sql(f"""select strftime(slot, '%Y%m') as m, count(*) as n, count(distinct detector_id) as d
                              from read_parquet('{L3 / (name + '.parquet')}') group by 1 order by 1""").fetchall()
            log(f"  l3 {name}: " + ", ".join(f"{m} {n:,} rows / {d} detectors" for m, n, d in got))
            absent = sorted(set(months) - {m for m, _, _ in got})
            if absent:
                raise SystemExit(f"l3 {name} has no rows for {absent}")


def l3_done(months: list[str]) -> bool:
    if not done([L3 / "default.parquet", L3 / "minutes=5.parquet"]):
        return False
    with duckdb.connect() as con:
        got = {r[0] for r in con.sql(f"""select distinct strftime(slot, '%Y%m')
                                         from read_parquet('{L3 / 'default.parquet'}')""").fetchall()}
    return set(months) <= got


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("months", nargs="+", help="YYYYMM")
    ap.add_argument("--from", dest="start", choices=STAGES, default="check")
    ap.add_argument("--force", action="store_true", help="redo every stage")
    args = ap.parse_args()
    months = sorted(args.months)
    stages = STAGES[STAGES.index(args.start):]
    t0 = time.time()
    log(f"pipeline: {len(months)} months {months[0]}..{months[-1]}, stages {stages}")
    for i, stage in enumerate(stages, 1):
        log(f"== [{i}/{len(stages)}] {stage}")
        redo = args.force or args.start == stage
        if stage == "check":
            check(months)
        elif stage == "l1":
            l1(months) if redo or not l1_done(months) else log("  skipped: L1 present for every month")
        elif stage == "l2":
            l2(months, args.force)  # S1 L2 only with --force (it needs L1 S1); S3 is always redone
        elif stage == "l3":
            l3(months) if redo or not l3_done(months) else log("  skipped: L3 covers every month")
        elif stage == "s7":
            cache = INTERIM_DIR / "forecast" / "s7_points.parquet"
            cache.unlink(missing_ok=True)
            log(f"  removed {cache.name} (re-extracted by src.analysis.forecast for all months)")
    log(f"pipeline done in {(time.time() - t0) / 60:.1f} min")
    print("PIPELINE_DONE", flush=True)


if __name__ == "__main__":
    main()
