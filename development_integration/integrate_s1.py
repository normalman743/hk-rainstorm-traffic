"""Reproducible S1 5/15 minute integration; read-only L3v2 source.
Run: python integrate_s1.py --db input/l3v2/data.duckdb --out output
Dependencies: duckdb, pandas, numpy, matplotlib, pyarrow.
"""
import argparse, datetime as dt, json, time
from pathlib import Path
import duckdb

def literal(s): return "'" + str(s).replace("'", "''") + "'"

def run(db, out):
    out = Path(out).resolve(); out.mkdir(exist_ok=True, parents=True)
    stage=out/'stage'; stage.mkdir(exist_ok=True)
    c=duckdb.connect(str(out/'work.duckdb'))
    c.execute("SET memory_limit='4GB'"); c.execute('SET threads=2')
    c.execute(f"SET temp_directory={literal(out/'spill')}")
    c.execute("SET max_temp_directory_size='3GB'")
    c.execute('SET preserve_insertion_order=false')
    c.execute(f"ATTACH {literal(Path(db).resolve())} AS src (READ_ONLY)")
    bad_rain_windows=c.execute("SELECT count(*) FROM src.s3_hard WHERE period_to-period_from<>INTERVAL '1 hour' OR extract(minute FROM period_from)<>45 OR extract(second FROM period_from)<>0").fetchone()[0]
    if bad_rain_windows: raise ValueError('Unexpected rainfall window: revise matching rule')
    months=c.execute("SELECT DISTINCT date_trunc('month',time)::DATE FROM src.s1 ORDER BY 1").fetchall()
    source_info={'source':str(Path(db).resolve()),'source_bytes':Path(db).stat().st_size,
                 's1_rows':c.execute('SELECT count(*) FROM src.s1').fetchone()[0],
                 'months':[str(x[0]) for x in months], 'variant':'s1 (ordinary)',
                 'coverage_definition':'unique accepted lane-30s rows / (estimated lanes * interval seconds/30)',
                 'lane_estimation':'per detector-month: mode of per-active-day maximum simultaneous lane count; ties choose smaller',
                 'quality_default':'coverage>=0.8, finite positive-flow weighted speed, speed vehicle weight>=5, no excess lane configuration',
                 'scope':'S1 temporal/lane integration plus S2 location, S3_hard observed rainfall, S4 warnings, S5 typhoons, S6 holiday flags; retrospective only'}
    (out/'source_info.json').write_text(json.dumps(source_info,indent=2))
    audits=[]
    for (month,) in months:
        end=(month.replace(day=28)+dt.timedelta(days=4)).replace(day=1)
        day=month
        while day<end:
            tag=day.strftime('%Y%m%d'); p=stage/f'{tag}.parquet'; ap=stage/f'{tag}_audit.json'
            if p.exists() and ap.exists():
                audits.append(json.loads(ap.read_text())); day+=dt.timedelta(days=1); continue
            t=time.time(); nxt=day+dt.timedelta(days=1)
            c.execute(f"CREATE OR REPLACE TEMP TABLE d_raw AS SELECT * FROM src.s1 WHERE time>=TIMESTAMP '{day}' AND time<TIMESTAMP '{nxt}'")
            raw=c.execute('SELECT count(*) FROM d_raw').fetchone()[0]
            # Full-row distinct first; conflicting measurement vectors at the same key are excluded, never averaged.
            c.execute('CREATE OR REPLACE TEMP TABLE d_distinct AS SELECT DISTINCT * FROM d_raw')
            unique=c.execute('SELECT count(*) FROM d_distinct').fetchone()[0]
            c.execute('''CREATE OR REPLACE TEMP TABLE d_keys AS
                SELECT time,detector_id,lane_position,count(*) AS variants,
                 first(speed) AS speed,first(volume) AS volume,first(occupancy) AS occupancy,first(sd) AS sd
                FROM d_distinct GROUP BY time,detector_id,lane_position''')
            conflicts=c.execute('SELECT count(*),coalesce(sum(variants),0) FROM d_keys WHERE variants>1').fetchone()
            offgrid=c.execute("SELECT count(*) FROM d_keys WHERE variants=1 AND (epoch(time)%30<>0 OR lane_position IS NULL OR detector_id IS NULL)").fetchone()[0]
            c.execute('''CREATE OR REPLACE TEMP TABLE d_clean AS SELECT * FROM d_keys
                WHERE variants=1 AND epoch(time)%30=0 AND lane_position IS NOT NULL AND detector_id IS NOT NULL''')
            c.execute('''CREATE OR REPLACE TEMP TABLE d30 AS
              SELECT time,detector_id,count(*) AS n_lane_rows,
                sum(speed*volume) FILTER(WHERE isfinite(speed) AND speed>=0 AND isfinite(volume) AND volume>0) AS speed_sum,
                sum(volume) FILTER(WHERE isfinite(speed) AND speed>=0 AND isfinite(volume) AND volume>0) AS speed_weight,
                sum(volume) FILTER(WHERE isfinite(volume) AND volume>=0) AS volume_observed,
                sum(occupancy) FILTER(WHERE isfinite(occupancy) AND occupancy BETWEEN 0 AND 100) AS occupancy_sum,
                count(*) FILTER(WHERE isfinite(occupancy) AND occupancy BETWEEN 0 AND 100) AS occupancy_n,
                count(*) FILTER(WHERE isfinite(speed) AND speed>=0 AND isfinite(volume) AND volume>0) AS speed_n,
                count(*) FILTER(WHERE volume=0) AS zero_volume_n,
                count(*) FILTER(WHERE speed>160) AS high_speed_n
              FROM d_clean GROUP BY time,detector_id''')
            c.execute('CREATE OR REPLACE TEMP TABLE day_lanes AS SELECT detector_id,max(n_lane_rows) AS daily_max_lanes FROM d30 GROUP BY detector_id')
            c.execute(f'''COPY (
             SELECT detector_id,time_bucket(INTERVAL '5 minutes',time) AS interval_start,
               sum(n_lane_rows)::BIGINT AS n_lane_rows,count(*)::INTEGER AS n_periods,
               max(n_lane_rows)::SMALLINT AS max_lanes_in_period,
               sum(speed_sum) AS speed_sum,sum(speed_weight) AS speed_weight,
               sum(volume_observed) AS volume_observed,
               sum(occupancy_sum) AS occupancy_sum,sum(occupancy_n)::BIGINT AS occupancy_n,
               sum(speed_n)::BIGINT AS speed_n,sum(zero_volume_n)::BIGINT AS zero_volume_n,
               sum(high_speed_n)::BIGINT AS high_speed_n,
               sum(speed_sum*speed_sum/nullif(speed_weight,0)) AS speed_sq_weighted_sum,
               max(daily_max_lanes)::SMALLINT AS daily_max_lanes
             FROM d30 JOIN day_lanes USING(detector_id) GROUP BY detector_id,interval_start
            ) TO {literal(p)} (FORMAT PARQUET,COMPRESSION ZSTD)''')
            a={'date':str(day),'raw_rows':raw,'exact_duplicate_rows_removed':raw-unique,
               'conflicting_keys_removed':conflicts[0],'conflicting_distinct_rows_removed':int(conflicts[1]),
               'offgrid_or_null_key_rows_removed':offgrid,
               'accepted_rows':c.execute('SELECT count(*) FROM d_clean').fetchone()[0]}
            ap.write_text(json.dumps(a)); audits.append(a)
            print('DAY',day,raw,'rows',round(time.time()-t,1),'sec',flush=True)
            day=nxt
    import pandas as pd
    pd.DataFrame(audits).to_csv(out/'input_audit.csv',index=False)
    c.execute(f"CREATE OR REPLACE VIEW sparse5 AS SELECT * FROM read_parquet({literal(stage/'[0-9]*.parquet')})")
    c.execute('''CREATE OR REPLACE TABLE lane_expectation AS
      WITH daily AS (SELECT date_trunc('month',interval_start)::DATE AS study_month,
       detector_id,interval_start::DATE AS date,max(daily_max_lanes) AS n FROM sparse5 GROUP BY 1,2,3),
      freq AS (SELECT study_month,detector_id,n,count(*) AS days FROM daily GROUP BY 1,2,3),
      ranked AS (SELECT *,row_number() OVER(PARTITION BY study_month,detector_id ORDER BY days DESC,n) AS rn FROM freq)
      SELECT study_month,detector_id,n::SMALLINT AS expected_lanes,days AS modal_days FROM ranked WHERE rn=1''')
    c.execute('''CREATE OR REPLACE TABLE device_month AS
      SELECT l.*,s.version AS location_version,s.district,s.road_name,s.latitude,s.longitude,s.rotation,
       CASE WHEN s.version<=l.study_month THEN 'latest_snapshot_on_or_before_month' ELSE 'earliest_future_snapshot_fallback' END AS location_rule
      FROM lane_expectation l LEFT JOIN LATERAL (
       SELECT * FROM src.s2 s WHERE s.detector_id=l.detector_id
       ORDER BY CASE WHEN s.version<=l.study_month THEN 0 ELSE 1 END,
       CASE WHEN s.version<=l.study_month THEN epoch(s.version) END DESC,
       s.version ASC,s.road_name ASC LIMIT 1
      ) s ON true''')
    c.execute(f"COPY device_month TO {literal(out/'detector_month_mapping.csv')} (HEADER)")
    # One row per time slot for context: observed rainfall attached by interval midpoint, never represented as 5-min measurements.
    for mins, (month,) in [(mins, month) for mins in [5,15] for month in months]:
        end=(month.replace(day=28)+dt.timedelta(days=4)).replace(day=1)
        print('INTEGRATE',mins,month,flush=True)
        c.execute(f'''CREATE OR REPLACE TABLE slots AS
         SELECT m.study_month,t.interval_start,t.interval_start+INTERVAL '{mins} minutes' AS interval_end,
          t.interval_start+INTERVAL '{mins/2} minutes' AS midpoint
         FROM (SELECT DISTINCT study_month FROM lane_expectation) m,
          LATERAL generate_series(m.study_month::TIMESTAMP,
            m.study_month::TIMESTAMP+INTERVAL '1 month'-INTERVAL '{mins} minutes',INTERVAL '{mins} minutes') t(interval_start)''')
        c.execute('''CREATE OR REPLACE TABLE slot_flags AS
         SELECT t.*,
          coalesce((SELECT max(CASE upper(w.colour) WHEN 'A' THEN 1 WHEN 'R' THEN 2 WHEN 'B' THEN 3 WHEN 'AMBER' THEN 1 WHEN 'RED' THEN 2 WHEN 'BLACK' THEN 3 ELSE 0 END)
              FROM src.s4 w WHERE w.period_from<t.interval_end AND w.period_to>t.interval_start),0)::TINYINT AS warning_max,
          coalesce((SELECT max(signal) FROM src.s5 w WHERE w.period_from<t.interval_end AND w.period_to>t.interval_start),0)::TINYINT AS typhoon_max,
          EXISTS(SELECT 1 FROM src.s6 h WHERE h.date=t.interval_start::DATE) AS is_holiday,
          extract(isodow FROM t.interval_start)>=6 AS is_weekend
         FROM slots t''')
        c.execute(f'''CREATE OR REPLACE TABLE agg AS
          SELECT detector_id,time_bucket(INTERVAL '{mins} minutes',interval_start) AS interval_start,
           sum(n_lane_rows)::BIGINT AS n_lane_rows,sum(n_periods)::INTEGER AS n_periods,
           max(max_lanes_in_period)::SMALLINT AS max_lanes_in_period,
           sum(speed_sum) AS speed_sum,sum(speed_weight) AS speed_weight,
           sum(volume_observed) AS volume_observed,sum(occupancy_sum) AS occupancy_sum,
           sum(occupancy_n)::BIGINT AS occupancy_n,sum(speed_n)::BIGINT AS speed_n,
           sum(zero_volume_n)::BIGINT AS zero_volume_n,sum(high_speed_n)::BIGINT AS high_speed_n,
           sum(speed_sq_weighted_sum) AS speed_sq_weighted_sum
          FROM sparse5 WHERE interval_start>=TIMESTAMP '{month}' AND interval_start<TIMESTAMP '{end}'
          GROUP BY 1,2''')
        # Rainfall join by district+hour window midpoint; invalid overlapping matches fail a uniqueness assertion below.
        c.execute(f'''CREATE OR REPLACE TABLE final_base AS
         SELECT {mins}::SMALLINT AS interval_minutes,m.study_month,m.detector_id,
          t.interval_start,t.interval_end,m.expected_lanes,m.location_version,m.location_rule,
          m.district,m.road_name,m.latitude,m.longitude,m.rotation,
          coalesce(a.n_lane_rows,0) AS n_lane_rows,coalesce(a.n_periods,0) AS n_periods,
          coalesce(a.max_lanes_in_period,0) AS max_lanes_in_period,
          a.speed_sum,a.speed_weight,a.speed_sum/nullif(a.speed_weight,0) AS speed_kmh,
          a.volume_observed,a.occupancy_sum,a.occupancy_n,a.occupancy_sum/nullif(a.occupancy_n,0) AS occupancy_pct,
          coalesce(a.speed_n,0) AS speed_n,coalesce(a.zero_volume_n,0) AS zero_volume_n,coalesce(a.high_speed_n,0) AS high_speed_n,
          a.speed_sq_weighted_sum,
          coalesce(a.n_lane_rows,0)/(m.expected_lanes*{mins*2}.0) AS coverage_raw,
          coalesce(a.n_lane_rows,0)/(m.expected_lanes*{mins*2}.0)>=0.8 AND a.speed_weight>=5
            AND a.max_lanes_in_period<=m.expected_lanes AS quality_ok,
          t.warning_max,t.typhoon_max,t.is_holiday,t.is_weekend,
          CASE WHEN t.is_holiday THEN 'holiday' WHEN t.is_weekend THEN 'weekend' ELSE 'weekday' END AS day_type,
          r.period_from AS rain_period_from,r.period_to AS rain_period_to,
          r.low AS rain_low_1h_mm,r.high AS rain_high_1h_mm,(r.low+r.high)/2 AS rain_mid_1h_mm,
          r.high=0 AND t.warning_max=0 AND t.typhoon_max<8 AND NOT t.is_holiday AS dry_reference_candidate
         FROM device_month m JOIN slot_flags t USING(study_month)
         LEFT JOIN agg a USING(detector_id,interval_start)
         LEFT JOIN src.s3_hard r ON r.district=m.district
          AND r.period_from=time_bucket(INTERVAL '1 hour',t.midpoint-INTERVAL '45 minutes')+INTERVAL '45 minutes'
         WHERE m.study_month=DATE '{month}' ''')
        dup=c.execute('SELECT count(*)-count(DISTINCT (detector_id,interval_start)) FROM final_base').fetchone()[0]
        if dup: raise ValueError(f'Join multiplied rows: {dup}')
        c.execute(f"COPY final_base TO {literal(out/f's1_integrated_{mins}min_{month:%Y%m}.parquet')} (FORMAT PARQUET,COMPRESSION ZSTD)")
        print('EXPORTED',mins,c.execute('SELECT count(*) FROM final_base').fetchone()[0],flush=True)
        c.execute('DROP TABLE final_base'); c.execute('DROP TABLE agg')
    for mins in [5,15]:
        c.execute(f"COPY (SELECT * FROM read_parquet({literal(out/f's1_integrated_{mins}min_[0-9]*.parquet')})) TO {literal(out/f's1_integrated_{mins}min.parquet')} (FORMAT PARQUET,COMPRESSION ZSTD)")
    c.execute('CHECKPOINT'); c.close()
    print('INTEGRATION COMPLETE',flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--db',required=True);p.add_argument('--out',default='output')
    a=p.parse_args();run(a.db,a.out)
