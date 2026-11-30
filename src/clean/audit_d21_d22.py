"""Read-only audit of existing D21/D22 decisions; never rebuilds L2/L3.

Run .venv/bin/python -m src.clean.audit_d21_d22. Outputs only checks/audit_d21_*
and checks/audit_d22_*; memory 700MB, one thread, isolated DuckDB spill directory.
"""
from __future__ import annotations

import csv
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile

import duckdb
import pandas as pd

from src.config import INTERIM_DIR

CHECKS=INTERIM_DIR/'checks'
MONTHS=('202405','202507','202508')


def csv_query(con,query,path):
    result=con.sql(query)
    with path.open('w',newline='',encoding='utf-8')as f:
        w=csv.writer(f);w.writerow(result.columns);w.writerows(result.fetchall())


def audit_d21(con):
    l1=[str(INTERIM_DIR/'l1/s1'/f'{m}.parquet')for m in MONTHS]
    l2=[str(INTERIM_DIR/'l2/s1'/f'{m}.parquet')for m in MONTHS]
    con.read_parquet(l1).create_view('raw',replace=True)
    con.read_parquet(l2).create_view('clean',replace=True)
    con.sql('''create temp table bad as select *,
      cast(date as DATE)+(period_from in ('00:00:00','00:00:30'))::INT+cast(period_from as TIME) as actual_time
      from raw where cast(occupancy as DOUBLE)<0''')
    summary={}
    result=con.sql('''select count(*) as negative_rows,
       count(*) filter(where occupancy<>'-1') as other_negative_rows,
       count(*) filter(where volume<>'0') as nonzero_volume,
       count(*) filter(where sd::DOUBLE<>0) as nonzero_sd,
       count(*) filter(where valid='N') as offline_rows,
       count(distinct detector_id) as detectors,
       count(distinct(bundle,index,period_from)) as file_periods,
       count(distinct actual_time) as distinct_times
       from bad''')
    summary.update(zip(result.columns,result.fetchone()))
    csv_query(con,'''select left(bundle,6) as month,count(*) as n,
      count(*) filter(where valid='N') as offline,
      count(*) filter(where sd::DOUBLE<>0) as nonzero_sd
      from bad group by all order by 1''',CHECKS/'audit_d21_months.csv')
    csv_query(con,'''select speed,volume,sd,valid,count(*) as n from bad group by all order by n desc''',CHECKS/'audit_d21_values.csv')
    csv_query(con,'''select detector_id,lane_id,count(*) as n,min(actual_time) as first_time,
      max(actual_time) as last_time,min(speed::DOUBLE) as min_speed,max(speed::DOUBLE) as max_speed,
      count(*) filter(where sd::DOUBLE<>0) as nonzero_sd from bad group by all order by n desc''',CHECKS/'audit_d21_lanes.csv')
    csv_query(con,'''select actual_time,count(*) as n,count(distinct detector_id) as detectors
      from bad group by actual_time order by n desc''',CHECKS/'audit_d21_times.csv')
    # Numerical occupancy definition does not imply volume=0 => occupancy=0.
    # Count the actual counterexamples, separately online and offline.
    csv_query(con,'''select left(bundle,6) as month,valid,count(*) as n,
      min(occupancy::DOUBLE) as min_occupancy,max(occupancy::DOUBLE) as max_occupancy,
      min(speed::DOUBLE) as min_speed,max(speed::DOUBLE) as max_speed
      from raw where volume='0' and occupancy::DOUBLE>0
      group by all order by all''',CHECKS/'audit_d21_zero_volume_positive_occupancy.csv')
    # Generate exact +/-30s source keys. Invert existing midnight dating rule so
    # neighbours are matched to raw keys without interpolating across absent rows.
    bad=con.sql('select * from bad order by actual_time,detector_id,lane_position').df()
    keys=[]
    for number,row in enumerate(bad.itertuples(index=False)):
        for offset in (-30,30):
            t=row.actual_time.to_pydatetime()+timedelta(seconds=offset)
            d=t.date()-timedelta(days=t.strftime('%H:%M:%S')in('00:00:00','00:00:30'))
            keys.append((number,offset,str(d),t.strftime('%H:%M:%S'),row.detector_id,row.lane_position))
    keys=pd.DataFrame(keys,columns=['bad_row','offset_seconds','date','period_from','detector_id','lane_position'])
    con.register('neighbour_keys',keys)
    con.sql('''create temp table neighbours as select k.*,r.lane_id,r.speed,r.volume,r.occupancy,r.sd,r.valid
      from neighbour_keys k left join raw r using(date,period_from,detector_id,lane_position)''')
    csv_query(con,'''select offset_seconds,count(*) as requested,
      count(*) filter(where occupancy is null) as absent_neighbour,
      count(*) filter(where occupancy='-1') as neighbour_minus_one,
      count(*) filter(where occupancy='0') as neighbour_zero,
      count(*) filter(where occupancy::DOUBLE>0) as neighbour_positive,
      count(*) filter(where volume::DOUBLE>0) as neighbour_positive_volume
      from neighbours group by offset_seconds order by 1''',CHECKS/'audit_d21_neighbour_counts.csv')
    csv_query(con,'select * from neighbours order by bad_row,offset_seconds',CHECKS/'audit_d21_neighbours.csv')
    csv_query(con,'''select b.bundle,b.index,b.detector_id,b.lane_id,b.lane_position,b.actual_time,
      b.speed,b.volume,b.occupancy as source_occupancy,b.sd,b.valid,
      c.time as output_time,c.occupancy as output_occupancy,c.l2_rule
      from bad b left join clean c on b.bundle=c.bundle and b.index=c.index
      and b.detector_id=c.detector_id and b.lane_id=c.lane_id and b.actual_time=c.time
      order by b.actual_time,b.detector_id,b.lane_position''',CHECKS/'audit_d21_output_mapping.csv')
    mapping=pd.read_csv(CHECKS/'audit_d21_output_mapping.csv')
    summary['output_matches']=int(mapping.output_time.notna().sum())
    summary['output_missing']=int(mapping.output_time.isna().sum())
    summary['matched_output_nonzero']=int((mapping.output_occupancy.dropna()!=0).sum())
    summary['matched_output_unflagged']=int((~mapping.loc[mapping.output_time.notna(),'l2_rule'].fillna('').str.contains('D21')).sum())
    with (CHECKS/'audit_d21_summary.json').open('w')as f:json.dump(summary,f,indent=2)
    print('D21',summary,flush=True)


def original_timestamp(row,prefix):
    raw=str(row[prefix+'_time']).strip()
    if not raw.isdigit()or not 1<=len(raw)<=4:
        raise ValueError('bad HHMM')
    hh,mm=divmod(int(raw),100)
    if hh>24 or mm>59 or hh==24 and mm:
        raise ValueError('bad HHMM bounds')
    return datetime(int(row[prefix+'_year']),int(row[prefix+'_month']),int(row[prefix+'_day']))+timedelta(hours=hh,minutes=mm)


def audit_d22(con):
    raw=con.execute('select * from read_parquet(?)',[str(INTERIM_DIR/'l1/s5/tc.parquet')]).df()
    actual=con.execute('select * from read_parquet(?)',[str(INTERIM_DIR/'l2/s5/tc.parquet')]).df().set_index('line')
    signals=raw[(raw.cyclone!='UUUU')&(raw.intensity!='MSN')].copy()
    rows=[]
    for row in signals.to_dict('records'):
        start,end=original_timestamp(row,'start'),original_timestamp(row,'end')
        sf,ef=str(row['start_flag']).strip(),str(row['end_flag']).strip()
        if sf not in ('X','S')or ef not in ('X','S'):raise ValueError('unknown time flag')
        corrected_start=start-timedelta(hours=sf=='S')
        corrected_end=end-timedelta(hours=ef=='S')
        hours,minutes=divmod(int(str(row['duration']).strip()),100)
        if minutes>59:raise ValueError('bad duration')
        duration=hours*60+minutes
        out=actual.loc[row['line']]
        same=out['start']==pd.Timestamp(corrected_start)and out['end']==pd.Timestamp(corrected_end)
        rows.append(dict(line=row['line'],name=str(row['name']).strip(),start_flag=sf,end_flag=ef,
          raw_start=start,raw_end=end,expected_start=corrected_start,expected_end=corrected_end,
          duration_minutes=duration,raw_duration_error_minutes=int((end-start).total_seconds()/60)-duration,
          corrected_duration_error_minutes=int((corrected_end-corrected_start).total_seconds()/60)-duration,
          touched=sf=='S'or ef=='S',l2_timestamp_matches=bool(same)))
    summary=dict(l1_rows=len(raw),signal_rows=len(rows),l2_rows=len(actual),
       summer_touched=sum(r['touched']for r in rows),
       mixed_flag_rows=sum(r['start_flag']!=r['end_flag']for r in rows),
       raw_duration_mismatch=sum(r['raw_duration_error_minutes']!=0 for r in rows),
       corrected_duration_mismatch=sum(r['corrected_duration_error_minutes']!=0 for r in rows),
       l2_timestamp_mismatch=sum(not r['l2_timestamp_matches']for r in rows),
       study_period_touched=sum(r['touched']and r['expected_start'].strftime('%Y%m')in MONTHS for r in rows))
    for filename,selected in [('audit_d22_all.csv',rows),('audit_d22_mixed_flags.csv',[r for r in rows if r['start_flag']!=r['end_flag']])]:
        with (CHECKS/filename).open('w',newline='')as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(selected)
    with (CHECKS/'audit_d22_summary.json').open('w')as f:json.dump(summary,f,indent=2)
    print('D22',summary,flush=True)


def audit_d21_blocks(con):
    """Local detector×30-second comparison only, not a rebuilt L3 experiment."""
    mapping=CHECKS/'audit_d21_output_mapping.csv'
    if not mapping.exists():
        raise FileNotFoundError('Run the base audit before --blocks-only')
    keys=pd.read_csv(mapping,usecols=['detector_id','actual_time']).drop_duplicates()
    keys['actual_time']=pd.to_datetime(keys.actual_time)
    con.register('requested_blocks',keys)
    con.read_parquet([str(INTERIM_DIR/'l2/s1'/f'{m}.parquet')for m in MONTHS]).create_view('source_clean',replace=True)
    con.sql('''create temp table affected as select c.*,
       list_contains(string_split(coalesce(c.l2_rule,''),','),'D21') as is_d21,
       list_contains(string_split(coalesce(c.l2_rule,''),','),'D13') as is_d13
       from source_clean c semi join requested_blocks k
       on c.detector_id=k.detector_id and c.time=k.actual_time''')
    con.sql('''create temp table block_comparison as select detector_id,time,
       count(*) as n_lanes,count(*)filter(where is_d21) as n_d21,
       count(*)filter(where is_d13) as n_d13,
       count(*)filter(where not is_d21 and not is_d13 and valid) as n_observed_occupancy,
       avg(occupancy) as current_mean_occupancy,
       avg(occupancy)filter(where not is_d21) as mean_excluding_d21,
       avg(occupancy)filter(where not is_d21 and not is_d13 and valid) as observed_mean_excluding_d21_d13,
       sum(volume) as current_volume,
       coalesce(sum(volume)filter(where not is_d21),0) as volume_excluding_d21,
       sum(speed*volume) as current_speed_numerator,
       coalesce(sum(speed*volume)filter(where not is_d21),0) as speed_numerator_excluding_d21
       from affected group by detector_id,time''')
    for name,path in [('detectors','s2/detectors'),('rain','s3/rain'),('warnings','s4/rainstorm')]:
        con.read_parquet(str(INTERIM_DIR/'l2'/f'{path}.parquet')).create_view(name,replace=True)
    con.sql('''create temp table block_weather as select b.*,d.rain_district,r.high as district_rain_high,
       case when r.high is null then 'unknown' when r.high>0 then 'rain' else 'no_rain' end as district_rain_state,
       coalesce((select max(level)from warnings w where w.start<=b.time and b.time<w.end),0) as warning_level,
       current_mean_occupancy-mean_excluding_d21 as difference_excluding_d21_pp,
       current_mean_occupancy-observed_mean_excluding_d21_d13 as difference_observed_pp
       from block_comparison b left join detectors d on d.AID_ID_Number=b.detector_id
       left join rain r on r.district=d.rain_district and r.period_start<=b.time and b.time<r.period_end''')
    summary=con.sql('''select count(*) as affected_blocks,
      count(*)filter(where n_d21=n_lanes) as all_d21_blocks,
      count(*)filter(where n_d21<n_lanes) as partial_d21_blocks,
      count(*)filter(where n_observed_occupancy=0) as no_observed_occupancy_blocks,
      count(*)filter(where n_d13>0) as d13_estimate_blocks,
      count(*)filter(where mean_excluding_d21 is not null) as comparable_excluding_d21,
      median(difference_excluding_d21_pp) as median_difference_excluding_d21_pp,
      quantile_cont(abs(difference_excluding_d21_pp),0.95) as p95_absolute_difference_excluding_d21_pp,
      min(difference_excluding_d21_pp) as max_downward_difference_excluding_d21_pp,
      count(*)filter(where observed_mean_excluding_d21_d13 is not null) as comparable_observed_blocks,
      median(difference_observed_pp) as median_difference_observed_pp,
      quantile_cont(abs(difference_observed_pp),0.95) as p95_absolute_difference_observed_pp,
      min(difference_observed_pp) as max_downward_difference_observed_pp,
      count(*)filter(where current_volume<>volume_excluding_d21) as changed_volume_blocks,
      count(*)filter(where current_speed_numerator<>speed_numerator_excluding_d21) as changed_speed_numerator_blocks,
      count(*)filter(where current_volume=0) as zero_volume_blocks
      from block_weather''')
    result=dict(zip(summary.columns,summary.fetchone()))
    csv_query(con,'select * from block_weather order by time,detector_id',CHECKS/'audit_d21_blocks.csv')
    csv_query(con,'''select strftime(time,'%Y%m') as month,warning_level,district_rain_state,
      count(*) as blocks,sum(n_d21) as d21_rows,
      count(*)filter(where n_d21=n_lanes) as all_d21_blocks,
      count(*)filter(where n_d21<n_lanes) as partial_d21_blocks,
      count(*)filter(where n_observed_occupancy=0) as no_observed_occupancy_blocks,
      median(difference_excluding_d21_pp) as median_difference_excluding_d21_pp,
      quantile_cont(abs(difference_excluding_d21_pp),0.95) as p95_abs_difference_excluding_d21_pp,
      median(difference_observed_pp) as median_difference_observed_pp,
      quantile_cont(abs(difference_observed_pp),0.95) as p95_abs_difference_observed_pp
      from block_weather group by all order by 1,2,3''',CHECKS/'audit_d21_block_weather.csv')
    with (CHECKS/'audit_d21_blocks_summary.json').open('w')as f:json.dump(result,f,indent=2)
    print('D21 block comparison',result,flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--blocks-only',action='store_true',help='reuse source audit keys; only run local block comparison')
    args=parser.parse_args()
    CHECKS.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='hk-audit-d21-d22-')as temp:
        c=duckdb.connect();c.execute('set threads=1');c.execute("set memory_limit='700MB'")
        c.execute('set temp_directory=?',[temp])
        if not args.blocks_only:
            audit_d22(c)
            audit_d21(c)
        audit_d21_blocks(c)
        c.close()


if __name__=='__main__':main()
