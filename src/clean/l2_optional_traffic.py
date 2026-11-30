"""Typed, auditable L2 for S9/S10/S11; see docs/cleaning_optional_traffic.md.

Run: .venv/bin/python -m src.clean.l2_optional_traffic [202405 202507 202508]
L1 is unchanged. Ambiguous S9 duplicates and offline S11 observations are
preserved in separate audit Parquets, not silently averaged or interpolated.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path
import tempfile

import duckdb

from src.config import INTERIM_DIR

MONTHS = ['202405', '202507', '202508']
L1 = INTERIM_DIR / 'l1'
L2 = INTERIM_DIR / 'l2'
CHECKS = INTERIM_DIR / 'checks'
KEY9 = 'detector_id, time, lane_id'
COUNTS: list[tuple] = []


def require(con, query, message):
    rows = con.sql(f'SELECT * FROM ({query}) LIMIT 10').fetchall()
    if rows:
        raise ValueError(f'{message}: {rows}')


def size(con, table):
    return con.sql(f'SELECT count(*) FROM {table}').fetchone()[0]


def copy(con, query, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix+'.part')
    con.execute(f'COPY ({query}) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)', [str(part)])
    part.replace(path)


def require_nonnull(con, table):
    columns = con.sql(f'DESCRIBE {table}').fetchall()
    for name, *_ in columns:
        q = '"'+name.replace('"', '""')+'"'
        require(con, f'SELECT {q} FROM {table} WHERE {q} IS NULL', f'{table}.{name}: NULL')


def clean_s9(con):
    """Input views l1/fetches. Output tables l2, quarantine, duplicates, lane_sets."""
    strings = ['date','period_from','period_to','detector_id','direction','lane_id','speed','volume','occupancy','sd','valid']
    require(con, 'SELECT * FROM l1 WHERE '+ ' OR '.join(f'{n} IS NULL OR trim({n})=\'\'' for n in strings), 'S9 missing field')
    require(con, "SELECT * FROM l1 WHERE trim(valid) NOT IN ('Y','N')", 'S9 unknown valid')
    require(con, "SELECT * FROM l1 WHERE trim(direction) NOT IN ('North','South','East','West','North East','North West','South East','South West')", 'S9 unknown direction')
    require(con, "SELECT * FROM l1 WHERE trim(lane_id) NOT IN ('Fast Lane','Middle Lane','Slow Lane')", 'S9 unknown lane')
    con.sql('''CREATE OR REPLACE TEMP TABLE typed AS
      SELECT l1.*, cast(trim(date) AS DATE)+cast(trim(period_from) AS TIME) AS raw_time,
        cast(trim(period_to) AS TIME) AS period_end,
        cast(trim(speed) AS DOUBLE) AS speed_value,cast(trim(volume) AS DOUBLE) AS volume_value,
        cast(trim(occupancy) AS DOUBLE) AS occupancy_value,cast(trim(sd) AS DOUBLE) AS sd_value,
        f.fetch_time
      FROM l1 LEFT JOIN fetches f USING(bundle,index)''')
    require_nonnull(con, 'typed')
    require(con, '''SELECT * FROM typed WHERE speed_value<0 OR volume_value<0 OR occupancy_value<0
      OR occupancy_value>100 OR sd_value<0 OR NOT isfinite(speed_value) OR NOT isfinite(volume_value)
      OR NOT isfinite(occupancy_value) OR NOT isfinite(sd_value)
      OR volume_value<>trunc(volume_value) OR occupancy_value<>trunc(occupancy_value)''', 'S9 invalid value')
    require(con, "SELECT * FROM typed WHERE second(raw_time) NOT IN (0,30) OR microsecond(raw_time)%1000000<>0 OR cast(raw_time+INTERVAL 30 SECOND AS TIME)<>period_end", 'S9 not 30-second period')
    con.sql('''CREATE OR REPLACE TEMP TABLE typed_time AS
      SELECT *,CASE WHEN raw_time BETWEEN fetch_time-INTERVAL 60 MINUTE AND fetch_time THEN raw_time
        WHEN trim(period_from) IN ('00:00:00','00:00:30')
          AND raw_time+INTERVAL 1 DAY BETWEEN fetch_time-INTERVAL 60 MINUTE AND fetch_time
          THEN raw_time+INTERVAL 1 DAY ELSE NULL END AS corrected_time FROM typed''')
    require(con, 'SELECT * FROM typed_time WHERE corrected_time IS NULL', 'S9 unexplained fetch/measurement time')
    con.sql('''CREATE OR REPLACE TEMP TABLE t AS SELECT bundle,index,lane_position,
       corrected_time AS time,fetch_time,trim(detector_id) AS detector_id,trim(direction) AS direction,
       trim(lane_id) AS lane_id,speed_value AS speed,volume_value AS volume,occupancy_value AS occupancy,
       sd_value AS sd,trim(valid)='Y' AS valid,
       speed_value AS reported_speed,raw_time<>corrected_time AS midnight_corrected,
       volume_value=0 AS zero_volume_speed_unmeasured,
       speed_value=0 AND volume_value>0 AS zero_speed_with_volume,
       speed_value>130 AS high_speed_suspect
       FROM typed_time''')
    con.sql(f'''CREATE OR REPLACE TEMP TABLE duplicate_keys AS
      SELECT {KEY9},count(*) AS n,count(DISTINCT (direction,speed,volume,occupancy,sd,valid)) AS variants
      FROM t GROUP BY {KEY9} HAVING count(*)>1''')
    con.sql(f'''CREATE OR REPLACE TEMP TABLE quarantine AS
      SELECT t.*,'S9_CONFLICTING_LANE_DUPLICATE' AS l2_rule FROM t
      SEMI JOIN (SELECT * FROM duplicate_keys WHERE variants>1) USING({KEY9})''')
    con.sql(f'''CREATE OR REPLACE TEMP TABLE ranked AS SELECT t.*,
      row_number() OVER(PARTITION BY {KEY9} ORDER BY bundle,index,lane_position) AS duplicate_rank,
      count(*) OVER(PARTITION BY {KEY9}) AS duplicate_count FROM t
      ANTI JOIN (SELECT * FROM duplicate_keys WHERE variants>1) USING({KEY9})''')
    con.sql("CREATE OR REPLACE TEMP TABLE duplicates AS SELECT * EXCLUDE(duplicate_rank,duplicate_count),'S9_IDENTICAL_DUPLICATE_REMOVED' AS l2_rule FROM ranked WHERE duplicate_rank>1")
    con.sql('''CREATE OR REPLACE TEMP TABLE lane_sets AS
      SELECT detector_id,time,string_agg(lane_id,' | ' ORDER BY lane_id) AS lane_set,
      count(*) AS n_lanes FROM ranked WHERE duplicate_rank=1 GROUP BY detector_id,time''')
    con.sql(f'''CREATE OR REPLACE TEMP TABLE l2 AS
      SELECT r.* EXCLUDE(duplicate_rank), s.n_lanes AS n_observed_lanes,
      v.lane_set_varies,
      bc.detector_id IS NOT NULL AS partial_after_conflict_quarantine,
      concat_ws(',',CASE WHEN midnight_corrected THEN 'S9_MIDNIGHT_DATE' END,
         CASE WHEN duplicate_count>1 THEN 'S9_IDENTICAL_DUPLICATE_CANONICAL' END,
         CASE WHEN bc.detector_id IS NOT NULL THEN 'S9_BLOCK_PARTIAL_AFTER_CONFLICT' END) AS l2_rule
      FROM ranked r JOIN lane_sets s USING(detector_id,time)
      JOIN (SELECT detector_id,count(DISTINCT lane_set)>1 AS lane_set_varies FROM lane_sets GROUP BY detector_id) v USING(detector_id)
      LEFT JOIN (SELECT DISTINCT detector_id,time FROM duplicate_keys WHERE variants>1) bc USING(detector_id,time)
      WHERE duplicate_rank=1''')
    require_nonnull(con, 'l2')
    require(con, f'SELECT {KEY9},count(*) FROM l2 GROUP BY {KEY9} HAVING count(*)>1', 'S9 duplicate output key')
    assert size(con,'l1')==size(con,'l2')+size(con,'quarantine')+size(con,'duplicates')


def clean_s11(con):
    """Input l1/fetches. l2 contains online readings; offline remains in quarantine."""
    require(con, "SELECT * FROM l1 WHERE valid IS NULL OR trim(valid) NOT IN ('Y','N')", 'S11 unknown valid')
    con.sql('''CREATE OR REPLACE TEMP TABLE t AS
       SELECT l1.bundle,l1.index,cast(trim(date) AS DATE)+cast(trim(time) AS TIME) AS time,
          trim(segment_id) AS segment_id,cast(trim(speed) AS DOUBLE) AS speed,
          trim(valid)='Y' AS valid,trim(irn_version) AS irn_version,
          trim(speed) AS reported_speed_text,f.fetch_time,
          strpos(trim(speed),'.')=0 AS integer_speed_suspect,
          cast(trim(speed) AS DOUBLE)=121.0 AS possible_cap_121,
          minute(cast(trim(time) AS TIME))%2=0 AS off_odd_minute_grid
       FROM l1 LEFT JOIN fetches f USING(bundle,index)''')
    require_nonnull(con, 't')
    require(con, "SELECT * FROM t WHERE segment_id='' OR NOT regexp_full_match(segment_id,'[0-9]+') OR irn_version='' OR NOT isfinite(speed) OR speed<0", 'S11 invalid value')
    require(con, "SELECT * FROM t WHERE second(time)<>0 OR microsecond(time)%1000000<>0 OR time>fetch_time OR time<fetch_time-INTERVAL 60 MINUTE", 'S11 invalid observation time')
    require(con, 'SELECT segment_id,time,count(*) FROM t GROUP BY segment_id,time HAVING count(*)>1', 'S11 duplicate observation')
    con.sql("CREATE OR REPLACE TEMP TABLE quarantine AS SELECT *,'S11_OFFLINE_NOT_OBSERVED_SPEED' AS l2_rule FROM t WHERE NOT valid")
    con.sql("CREATE OR REPLACE TEMP VIEW l2 AS SELECT *,concat_ws(',',CASE WHEN integer_speed_suspect THEN 'S11_Y_INTEGER_SPEED_SUSPECT' END,CASE WHEN possible_cap_121 THEN 'S11_POSSIBLE_CAP_121' END,CASE WHEN off_odd_minute_grid THEN 'S11_OFF_GRID_TIME' END) AS l2_rule FROM t WHERE valid")
    require_nonnull(con,'l2')
    assert size(con,'l1')==size(con,'l2')+size(con,'quarantine')


def clean_s10(con, version):
    strings=['AID_ID_Number','District','Road_EN','Road_TC','Road_SC','Direction']
    require(con,'SELECT * FROM l1 WHERE '+' OR '.join(f'{n} IS NULL OR trim({n})=\'\'' for n in strings),'S10 missing required field')
    con.sql(f'''CREATE OR REPLACE TEMP TABLE l2 AS SELECT file,row,'{version}' AS version,
       trim(AID_ID_Number) AS AID_ID_Number,trim(District) AS District,
       trim(Road_EN) AS Road_EN,trim(Road_TC) AS Road_TC,trim(Road_SC) AS Road_SC,
       cast(Easting AS DOUBLE) AS Easting,cast(Northing AS DOUBLE) AS Northing,
       cast(Latitude AS DOUBLE) AS Latitude,cast(Longitude AS DOUBLE) AS Longitude,
       trim(Direction) AS Direction,cast(Rotation AS DOUBLE) AS Rotation,
       regexp_extract(Road_EN,'(North East|North West|South East|South West|East|West|North|South)bound',1) AS direction_in_name,
       trim(Direction)<>regexp_extract(Road_EN,'(North East|North West|South East|South West|East|West|North|South)bound',1) AS direction_name_conflict,
       CASE WHEN trim(Direction)<>regexp_extract(Road_EN,'(North East|North West|South East|South West|East|West|North|South)bound',1)
       THEN 'S10_DIRECTION_NAME_CONFLICT_UNRESOLVED' ELSE '' END AS l2_rule FROM l1''')
    require_nonnull(con,'l2')
    require(con,"SELECT * FROM l2 WHERE Direction NOT IN ('North','South','East','West','North East','North West','South East','South West') OR Latitude NOT BETWEEN -90 AND 90 OR Longitude NOT BETWEEN -180 AND 180 OR Rotation<0 OR Rotation>=360 OR Rotation<>trunc(Rotation) OR NOT isfinite(Latitude) OR NOT isfinite(Longitude) OR NOT isfinite(Easting) OR NOT isfinite(Northing) OR NOT isfinite(Rotation) OR direction_in_name=''",'S10 unexpected coordinates/direction name')
    require(con,'SELECT AID_ID_Number,count(*) FROM l2 GROUP BY AID_ID_Number HAVING count(*)>1','S10 duplicate ID in version')
    assert size(con,'l1')==size(con,'l2')


def read_input(con, source, month):
    con.read_parquet(str(L1/source/f'{month}.parquet')).create_view('l1',replace=True)
    if source in ('s9','s11'):
        p=CHECKS/f'{source}_files.csv'
        con.read_csv(str(p),all_varchar=True).create_view('file_checks',replace=True)
        con.sql('''CREATE OR REPLACE TEMP VIEW fetches AS SELECT bundle,cast(index AS INTEGER) AS index,
         strptime(fetch_time,'%Y%m%d-%H%M') AS fetch_time FROM file_checks''')
        require(con,'SELECT bundle,index,count(*) FROM fetches GROUP BY bundle,index HAVING count(*)>1','duplicate fetch key')


def rain_check(con, source, month):
    """Row-weighted exclusion rates; S11 uses territory rain, not detector-local rain."""
    con.read_parquet(str(L2/'s4/rainstorm.parquet')).create_view('warn',replace=True)
    if source=='s9':
        con.read_parquet(str(L2/'s10/20240101.parquet')).create_view('loc_raw',replace=True)
        con.sql('CREATE OR REPLACE TEMP VIEW loc AS SELECT AID_ID_Number AS detector_id,District AS district FROM loc_raw')
        require(con,'SELECT t.detector_id FROM t ANTI JOIN loc USING(detector_id)','S9 detector without S10')
        con.sql('''CREATE OR REPLACE TEMP TABLE groups_audit AS SELECT time,district,valid,
          CASE WHEN d.variants>1 THEN 'conflicting_duplicate' WHEN duplicate_rank>1 THEN 'identical_duplicate_removed'
            ELSE 'retained' END AS status,count(*) AS n
          FROM (SELECT t.*,row_number() OVER(PARTITION BY detector_id,time,lane_id ORDER BY bundle,index,lane_position) AS duplicate_rank FROM t) t
          JOIN loc USING(detector_id) LEFT JOIN duplicate_keys d USING(detector_id,time,lane_id) GROUP BY ALL''')
        con.read_parquet(str(L2/'s3/rain.parquet')).create_view('rain_raw',replace=True)
        con.sql('CREATE OR REPLACE TEMP VIEW rain AS SELECT period_start,period_end,district,high>0 AS raining FROM rain_raw')
        rain_join='g.district=r.district AND g.time>=r.period_start AND g.time<r.period_end'
        basis='detector district from S10 20240101'
    else:
        con.sql("CREATE OR REPLACE TEMP TABLE groups_audit AS SELECT time,'' AS district,valid,CASE WHEN valid THEN 'retained' ELSE 'offline_quarantine' END AS status,count(*) AS n FROM t GROUP BY ALL")
        con.read_parquet(str(L2/'s3/rain.parquet')).create_view('rain_raw',replace=True)
        con.sql('CREATE OR REPLACE TEMP VIEW rain AS SELECT period_start,period_end,max(high)>0 AS raining FROM rain_raw GROUP BY period_start,period_end')
        rain_join='g.time>=r.period_start AND g.time<r.period_end'
        basis='any district rain; S11 has no district until spatial integration'
    con.sql('''CREATE OR REPLACE TEMP TABLE marked AS SELECT g.*,
       EXISTS(SELECT 1 FROM warn w WHERE g.time>=w.start AND g.time<w."end") AS warning
       FROM groups_audit g''')
    con.execute(f'''COPY (SELECT '{source}' AS source,'{month}' AS month,status,valid,
       '{basis}' AS rain_basis,sum(n) AS rows,coalesce(sum(n) FILTER(WHERE warning),0) AS warning_rows,
       coalesce(sum(n) FILTER(WHERE raining),0) AS rain_rows,coalesce(sum(n) FILTER(WHERE r.period_start IS NULL),0) AS rain_unknown_rows
       FROM marked g LEFT JOIN rain r ON {rain_join} GROUP BY status,valid ORDER BY status,valid)
       TO ? (HEADER,FORMAT CSV)''',[str(CHECKS/f'l2_{source}_{month}_rain_check.csv')])


def write_counts(path):
    part=path.with_suffix('.csv.part')
    with part.open('w',newline='') as f:
        w=csv.writer(f);w.writerow(['source','month_or_version','check','n']);w.writerows(COUNTS)
    part.replace(path)


def run(months=MONTHS,sources=('s9','s11')):
    CHECKS.mkdir(exist_ok=True,parents=True)
    COUNTS.clear()
    # A targeted re-run replaces only its own source/month groups.
    counts_path=CHECKS/'l2_optional_traffic_counts.csv'
    selected={(source,month) for source in sources for month in months}
    selected.update(('s10',p.stem) for p in (L1/'s10').glob('*.parquet'))
    if counts_path.exists():
        with counts_path.open(newline='') as f:
            for r in csv.DictReader(f):
                if (r['source'],r['month_or_version']) not in selected:
                    COUNTS.append((r['source'],r['month_or_version'],r['check'],int(r['n'])))
    con=duckdb.connect()
    con.execute('SET threads=2');con.execute("SET memory_limit='1.5GB'")
    temp=tempfile.TemporaryDirectory(prefix='hk-l2-optional-traffic-')
    con.execute(f"SET temp_directory='{temp.name}'")
    for p in sorted((L1/'s10').glob('*.parquet')):
        read_input(con,'s10',p.stem);clean_s10(con,p.stem)
        copy(con,'SELECT * FROM l2',L2/'s10'/p.name)
        COUNTS.extend([('s10',p.stem,'input',size(con,'l1')),('s10',p.stem,'output',size(con,'l2')),
           ('s10',p.stem,'direction_name_conflict',con.sql('SELECT count(*) FROM l2 WHERE direction_name_conflict').fetchone()[0])])
    write_counts(counts_path)
    for source,cleaner in [('s9',clean_s9),('s11',clean_s11)]:
        if source not in sources:
            continue
        if source=='s11':
            con.execute('DROP TABLE IF EXISTS l2')
        for month in months:
            print(f'{source} {month}: start',flush=True)
            read_input(con,source,month);cleaner(con)
            copy(con,'SELECT * FROM l2',L2/source/f'{month}.parquet')
            copy(con,'SELECT * FROM quarantine',CHECKS/f'l2_{source}_{month}_quarantine.parquet')
            for label,table in [('input','l1'),('output','l2'),('quarantine','quarantine')]:
                COUNTS.append((source,month,label,size(con,table)))
            if source=='s9':
                copy(con,'SELECT * FROM duplicates',CHECKS/f'l2_s9_{month}_duplicates.parquet')
                copy(con,'SELECT * FROM lane_sets',CHECKS/f'l2_s9_{month}_lane_sets.parquet')
                COUNTS.append((source,month,'identical_duplicates_removed',size(con,'duplicates')))
            fields=['midnight_corrected','zero_volume_speed_unmeasured','zero_speed_with_volume','high_speed_suspect','lane_set_varies','partial_after_conflict_quarantine'] if source=='s9' else ['integer_speed_suspect','possible_cap_121','off_odd_minute_grid']
            for flag in fields:COUNTS.append((source,month,flag,con.sql(f'SELECT count(*) FROM l2 WHERE {flag}').fetchone()[0]))
            if source=='s9':
                COUNTS.append((source,month,'conflicting_blocks',con.sql('SELECT count(DISTINCT (detector_id,time)) FROM quarantine').fetchone()[0]))
            rain_check(con,source,month)
            write_counts(counts_path)
            print(f'{source} {month}: '+str([x[2:] for x in COUNTS if x[:2]==(source,month)]),flush=True)
    write_counts(counts_path)
    con.close()
    temp.cleanup()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('months',nargs='*',default=MONTHS)
    parser.add_argument('--sources',nargs='+',choices=['s9','s11'],default=['s9','s11'])
    args=parser.parse_args();run(args.months,args.sources)
