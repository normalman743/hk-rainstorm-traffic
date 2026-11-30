"""Validate and type S7 L1 nowcasts without inventing observations.

    .venv/bin/python -m src.clean.l2_s7

Writes three data/interim/l2/s7/YYYYMM.parquet files, preserving the full
forecast domain. Rows above the user-selected 158 mm half-hour screening limit
and bad rows are quarantined in the checks
CSV; malformed files already absent from L1 remain absent. Times are HKT.
No imputation, cap, regional crop or source/L1 edit is performed.
"""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd

from src.config import INTERIM_DIR

MONTHS = ('202405', '202507', '202508')
L1_DIR = INTERIM_DIR / 'l1/s7'
OUT_DIR = INTERIM_DIR / 'l2/s7'
CHECKS = INTERIM_DIR / 'checks'
RESOURCE = 'Gridded_rainfall_nowcast.csv'
# User-selected project screening rule, not an official physical maximum.
RAIN_MAX_MM = 158.0
# Audited O11 rows. New corruption is diagnosed but not silently excluded.
KNOWN_CORRUPT_ROWS = {
    ('20250701.zip',1424,'202507230512','202507230642','21.817','114202','0.00'),
    ('20250701.zip',1424,'2025072230512','202507230642','21.708','113.949','0.00'),
    ('20250701.zip',1424,'202507230512','20250723042','21.600','113.676','0.00'),
    ('20250701.zip',1424,'202507230512','202507230642','21.491','113.4004','0.00'),
    ('20250701.zip',1424,'20257230512','202507230642','21.383','113.151','0.00'),
    ('20250701.zip',1424,'202507230512','202507230712','23.040','114.1663','0.01'),
    ('20250801.zip',1457,'202508151300','202508151400','22..825','115.038','0.00'),
    ('20250801.zip',1673,'202508240812','202508240912','21.546','114.1143','0.02'),
}


def issue_from_stats(value: str) -> datetime:
    """A corrupted time string is never repaired; identify its file's valid issue."""
    valid = set()
    for token in value.split(';'):
        if len(token) == 12 and token.isdigit():
            try:
                valid.add(datetime.strptime(token, '%Y%m%d%H%M'))
            except ValueError:
                pass
    if len(valid) != 1:
        raise ValueError(f'Cannot identify one unambiguous issue: {value!r}')
    return valid.pop()


def warning_level(t: datetime, warnings: list[tuple]) -> int:
    return max((level for start, end, level in warnings if start <= t < end), default=0)


def validation_sql(raw_view: str = 'raw') -> str:
    """Numeric coordinates are checked against exact reference cells, not rounded."""
    return f"""WITH typed AS (
        SELECT *,
          CASE WHEN regexp_full_match(updated, '[0-9]{{12}}')
            THEN try_strptime(updated, '%Y%m%d%H%M') END AS updated_time,
          CASE WHEN regexp_full_match(ending, '[0-9]{{12}}')
            THEN try_strptime(ending, '%Y%m%d%H%M') END AS ending_time,
          try_cast(latitude AS DOUBLE) AS lat,
          try_cast(longitude AS DOUBLE) AS lon,
          try_cast(rainfall AS DOUBLE) AS rain_mm
        FROM {raw_view}), checked AS (
        SELECT t.*, m.expected_updated, m.fetch_time, m.warning_at_issue,
          g.grid_cell_id,
          date_diff('minute', updated_time, ending_time) AS lead_minutes,
          concat_ws(';',
            CASE WHEN updated_time IS NULL OR updated_time != m.expected_updated
              THEN 'invalid_issue_time' END,
            CASE WHEN ending_time IS NULL OR
              date_diff('minute', updated_time, ending_time) NOT IN (30,60,90,120)
              THEN 'invalid_forecast_end' END,
            CASE WHEN g.grid_cell_id IS NULL THEN 'not_reference_grid_cell' END,
            CASE WHEN rain_mm IS NULL OR NOT isfinite(rain_mm) OR rain_mm < 0
              OR NOT regexp_full_match(rainfall, '[0-9]+\\.[0-9]{{2}}')
              THEN 'invalid_rainfall' END,
            CASE WHEN isfinite(rain_mm) AND rain_mm > {RAIN_MAX_MM}
              THEN 'rainfall_above_project_limit' END) AS reject_reason,
          NOT (regexp_full_match(latitude, '[0-9]+\\.[0-9]{{3}}') AND
               regexp_full_match(longitude, '[0-9]+\\.[0-9]{{3}}')) AS coordinate_noncanonical
        FROM typed t JOIN file_meta m USING(bundle, index)
          LEFT JOIN reference_grid g ON t.lat=g.lat AND t.lon=g.lon)
        SELECT * FROM checked"""


def _write_csv(path: Path, columns: list[str], rows: list[tuple]) -> None:
    with path.open('w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(columns); w.writerows(rows)


def build() -> None:
    con = duckdb.connect()
    con.execute("SET threads=2")
    con.execute("SET memory_limit='1.5GB'")
    CHECKS.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory='{INTERIM_DIR / 'duckdb_tmp_s7_l2'}'")
    warnings = con.execute(f"SELECT start, \"end\", level FROM read_parquet('{INTERIM_DIR / 'l2/s4/rainstorm.parquet'}')").fetchall()
    with (CHECKS/'s7_files.csv').open() as f:
        files = list(csv.DictReader(f))
    with (CHECKS/'s7_file_stats.csv').open() as f:
        stats = list(csv.DictReader(f))
    metadata = []
    for r in stats:
        issue = issue_from_stats(r['updated'])
        fetch = datetime.strptime(r['fetch_time'], '%Y%m%d-%H%M')
        if fetch < issue:
            raise ValueError(f'Forecast issued after capture: {r}')
        metadata.append((r['bundle'], int(r['index']), issue, fetch, warning_level(issue, warnings)))
    meta = pd.DataFrame(metadata, columns=['bundle', 'index', 'expected_updated', 'fetch_time', 'warning_at_issue'])
    assert not meta.duplicated(['bundle', 'index']).any()
    # A valid issue occurs in one parsed file. Exact row uniqueness can therefore
    # be tested with the per-file compact key (index, lead, grid cell).
    assert not meta.expected_updated.duplicated().any()
    con.register('file_meta', meta)
    first = con.execute(f"SELECT bundle,index,ending FROM read_parquet('{L1_DIR / '202405.parquet'}') LIMIT 1").fetchone()
    con.execute(f"""CREATE TEMP TABLE reference_grid AS SELECT
        row_number() OVER(ORDER BY latitude::DOUBLE,longitude::DOUBLE)-1 AS grid_cell_id,
        latitude::DOUBLE AS lat,longitude::DOUBLE AS lon
        FROM read_parquet('{L1_DIR / '202405.parquet'}')
        WHERE bundle=? AND index=? AND ending=?""", list(first))
    assert con.execute('SELECT count(*), count(DISTINCT(lat,lon)), count(DISTINCT lat), count(DISTINCT lon) FROM reference_grid').fetchone() == (14641,14641,121,121)
    counts, audits, anomalies = [], [], []
    anomaly_cols = None
    for month in MONTHS:
        print(f'S7 {month}: validating L1', flush=True)
        con.execute(f"CREATE OR REPLACE TEMP VIEW raw AS SELECT * EXCLUDE(file_row_number), file_row_number AS source_row FROM read_parquet('{L1_DIR / (month+'.parquet')}', file_row_number=true)")
        raw_n=con.execute('SELECT count(*) FROM raw').fetchone()[0]
        con.execute('CREATE OR REPLACE TEMP VIEW validated AS '+validation_sql())
        monthly = con.execute("""SELECT count(*), count(*) FILTER(reject_reason!=''),
            count(*) FILTER(reject_reason='' AND coordinate_noncanonical),
            count(*) FILTER(rain_mm>=1000),
            count(*) FILTER(reject_reason='rainfall_above_project_limit') FROM validated""").fetchone()
        n, rejected, normalized, extreme, screened = monthly
        assert n==raw_n, 'file metadata join changed the number of source rows'
        for key, value in [('input_rows',n),('quarantined_rows',rejected),('output_rows',n-rejected),
                           ('coordinate_format_normalized_rows',normalized),('suspect_rainfall_ge_1000_rows',extreme),
                           ('rainfall_above_project_limit_rows',screened)]:
            counts.append((month,key,value))
        result = con.execute("SELECT * FROM validated WHERE reject_reason!='' OR coordinate_noncanonical ORDER BY bundle,index,source_row")
        anomaly_cols = [d[0] for d in result.description]
        observed_anomalies=result.fetchall()
        for a in observed_anomalies:
            r=dict(zip(anomaly_cols,a))
            if r['reject_reason'] and r['reject_reason'] != 'rainfall_above_project_limit':
                raw_key=tuple(r[k] for k in ('bundle','index','updated','ending','latitude','longitude','rainfall'))
                if raw_key not in KNOWN_CORRUPT_ROWS:
                    raise ValueError(f'Previously unaudited S7 corruption requires review: {raw_key}')
        anomalies.extend(observed_anomalies)
        fs = con.execute("""SELECT bundle,index,min(expected_updated),min(fetch_time),min(warning_at_issue),
            count(*),count(*) FILTER(reject_reason!=''),count(*) FILTER(rain_mm>=1000)
            FROM validated GROUP BY bundle,index ORDER BY bundle,index""").fetchall()
        incomplete = pd.DataFrame([(b,i,reject>0) for b,i,_,_,_,_,reject,_ in fs], columns=['bundle','index','forecast_incomplete'])
        con.register('incomplete_files', incomplete)
        audits.extend(fs)
        dest=OUT_DIR/f'{month}.parquet'
        part=dest.with_suffix('.parquet.part')
        con.execute(f"""COPY (SELECT bundle,index,source_row,updated_time,ending_time,
            lead_minutes::SMALLINT AS lead_minutes,grid_cell_id::INTEGER AS grid_cell_id,
            lat AS latitude,lon AS longitude,rain_mm,
            fetch_time AS archive_time,rain_mm>=1000 AS suspect_extreme,
            forecast_incomplete,
            CASE WHEN coordinate_noncanonical THEN 'S7_coordinate_numeric_equivalent' ELSE '' END AS l2_rule
            FROM validated JOIN incomplete_files USING(bundle,index) WHERE reject_reason='')
            TO '{part}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        # Exact key checks, one lead at a time to bound DISTINCT memory.
        for lead in (30,60,90,120):
            seen,unique=con.execute(f"""SELECT count(*),count(DISTINCT (index::BIGINT*14641+grid_cell_id))
                FROM read_parquet('{part}') WHERE lead_minutes={lead}""").fetchone()
            if seen!=unique:
                raise ValueError(f'{month} lead {lead}: {seen-unique} duplicate cells, requires explicit decision')
        out_n=con.execute(f"SELECT count(*) FROM read_parquet('{part}')").fetchone()[0]
        assert out_n==n-rejected
        schema=con.execute(f"DESCRIBE SELECT * FROM read_parquet('{part}')").fetchall()
        null_expr=','.join(f'count(*) FILTER("{r[0]}" IS NULL)' for r in schema)
        assert not any(con.execute(f"SELECT {null_expr} FROM read_parquet('{part}')").fetchone())
        part.replace(dest)
        assert con.execute(f"SELECT count(*) FROM read_parquet('{dest}') WHERE rain_mm > {RAIN_MAX_MM}").fetchone()[0] == 0
        print(f'S7 {month}: {n:,} in; {rejected} quarantined ({screened} above {RAIN_MAX_MM} mm); {out_n:,} out', flush=True)
    # Unparsed files are a separate, explicit L1 coverage limit, never silently filled.
    unparsed=[]
    for r in files:
        if r['parsed']=='True':continue
        fetch=datetime.strptime(r['fetch_time'],'%Y%m%d-%H%M')
        unparsed.append((r['bundle'],int(r['index']),r['member'],fetch,warning_level(fetch,warnings),r['problem']))
    _write_csv(CHECKS/'l2_s7_counts.csv',['month','check','n'],counts)
    _write_csv(CHECKS/'l2_s7_anomalies.csv',anomaly_cols,anomalies)
    _write_csv(CHECKS/'l2_s7_files.csv',['bundle','index','issue_time','archive_time','warning_at_issue','input_rows','quarantined_rows','extreme_rows'],audits)
    _write_csv(CHECKS/'l2_s7_unparsed_files.csv',['bundle','index','member','archive_time','warning_at_capture','problem'],unparsed)
    distribution=[]
    for month in MONTHS:
        a=[r for r in audits if r[0].startswith(month)]
        for level in (0,1,2,3):
            selected=[r for r in a if r[4]==level]
            distribution.append((month,level,len(selected),sum(r[5] for r in selected),sum(r[6] for r in selected),
                                 sum(r[7] for r in selected),sum(1 for r in unparsed if r[0].startswith(month) and r[4]==level)))
    _write_csv(CHECKS/'l2_s7_warning_distribution.csv',['month','warning_level','parsed_files_at_issue','input_rows','quarantined_rows','extreme_rows','unparsed_files_at_capture'],distribution)
    print(f'S7 done: {sum(r[2] for r in counts if r[1]=="output_rows"):,} rows; {len(unparsed)} L1-unparsed files remain excluded',flush=True)


if __name__=='__main__':
    build()
