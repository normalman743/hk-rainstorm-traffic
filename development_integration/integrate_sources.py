"""Run from project root with input/l3v2/data.duckdb and output/s1_integrated_15min_*.parquet."""
import duckdb, numpy as np, pandas as pd
from scipy.spatial import cKDTree
from pathlib import Path
from datetime import timedelta
out=Path('integration15')
out.mkdir(exist_ok=True)
c=duckdb.connect(str(out/'integrated.duckdb'))
q=c.execute
q("set threads=4; set memory_limit='3GB'; set preserve_insertion_order=false")
q("attach 'input/l3v2/data.duckdb' as raw (read_only)")
q("create table traffic_base as select * from 'output/s1_integrated_15min_*.parquet'")
q("""create table slots as select distinct interval_start,interval_end,study_month from traffic_base""")
q("""create table weather_calendar as select s.*,r.district,r.period_from rain_period_from,r.period_to rain_period_to,r.low rain_low_mm,r.high rain_high_mm,h.period_from is not null rain_observed,
(select max(case colour when 'A' then 1 when 'R' then 2 when 'B' then 3 end) from raw.s4 where period_from<s.interval_end and period_to>s.interval_start) warning_level,
(select max(signal) from raw.s5 where period_from<s.interval_end and period_to>s.interval_start) cyclone_signal,
p.summary holiday_name,d.rain_mm daily_rain_mm,d.trace daily_trace
from slots s cross join (select distinct district from raw.s3) a
left join raw.s3 r on r.district=a.district and s.interval_start>=r.period_from and s.interval_start<r.period_to
left join raw.s3_hard h on r.period_from=h.period_from and r.district=h.district
left join raw.s6 p on p.date=s.interval_start::date left join raw.s8 d on d.date=s.interval_start::date""".replace('s.*,r.district','s.*,a.district'))
q("""create table lamp_location as with active as (select distinct date_trunc('month',time)::date study_month, detector_id from raw.s9)
select a.*,l.* exclude(detector_id) from active a left join raw.s10 l using(detector_id)
qualify row_number() over(partition by a.study_month,a.detector_id order by case when version<=study_month then 0 else 1 end, abs(version-study_month))=1""")
q("""create table lamp_15 as select detector_id,time_bucket(interval '15 minutes',time) interval_start,
sum(speed*volume) filter(where isfinite(speed) and speed>=0 and isfinite(volume) and volume>0)/nullif(sum(volume) filter(where isfinite(speed) and speed>=0 and isfinite(volume) and volume>0),0) speed_kmh,
sum(volume) filter(where isfinite(volume) and volume>=0) volume_observed,avg(occupancy) filter(where occupancy between 0 and 100) occupancy_pct,count(*) lane_rows,count(distinct time) observed_times,count(distinct lane_id) observed_lane_labels from raw.s9 group by 1,2""")
q("""create table segment_location as select * from raw.s12""")
q("""create table segment_15(segment_id varchar,interval_start timestamp,speed_kmh double,n_updates bigint)""")
for day, in q("select distinct interval_start::date d from slots order by d").fetchall():
 q("""insert into segment_15 select segment_id,time_bucket(interval '15 minutes',time),avg(speed) filter(where isfinite(speed) and speed>=0),count(*) from raw.s11 where time>=? and time<? group by 1,2""",[day,day+timedelta(days=1)])
q("""create table incident_15 as select s.interval_start,i.*,epoch(least(period_to,s.interval_end)-greatest(period_from,s.interval_start))/60 overlap_minutes from slots s join raw.s13 i on period_from<s.interval_end and period_to>s.interval_start and period_to>period_from""")
q("""create table incident_city as select interval_start,count(distinct incident_number) reported_events,count(distinct incident_number) filter(where traffic_status<>'NORMAL') nonnormal_events from incident_15 group by 1""")
print('mapping forecast cells',flush=True)
grid=q("select distinct latitude,longitude from raw.s7 where latitude between -90 and 90 and longitude between -180 and 180 order by 1,2").fetchdf()
loc=q("""select distinct study_month,detector_id,latitude,longitude from traffic_base union select study_month,detector_id,latitude,longitude from lamp_location""").fetchdf().dropna()
def xyz(df):
 a,b=np.radians(df[['latitude','longitude']].to_numpy()).T
 return np.c_[np.cos(a)*np.cos(b),np.cos(a)*np.sin(b),np.sin(a)]
dist,idx=cKDTree(xyz(grid)).query(xyz(loc))
loc['grid_lat']=grid.latitude.to_numpy()[idx]
loc['grid_lon']=grid.longitude.to_numpy()[idx]
loc['distance_km']=2*6371*np.arcsin(dist/2)
q("create table forecast_mapping as select * from loc")
q("""create table forecast_15 as with relevant as (
select f.*,time_bucket(interval '15 minutes',period_to) bucket_end from raw.s7 f semi join (select distinct grid_lat,grid_lon from forecast_mapping) g on latitude=grid_lat and longitude=grid_lon),
candidates as (select latitude,longitude,issued_at,period_to,rainfall,bucket_end-i*interval '15 minutes' interval_start from relevant cross join (values(1),(2)) n(i))
select latitude,longitude,interval_start,issued_at,period_to,
case when min(rainfall)=max(rainfall) then min(rainfall) end forecast_30min_mm
from candidates semi join slots using(interval_start) where issued_at<=interval_start and period_to-interval '30 minutes'<=interval_start and interval_start+interval '15 minutes'<=period_to
group by 1,2,3,4,5 qualify row_number() over(partition by latitude,longitude,interval_start order by issued_at desc,period_to asc)=1""")
q("""create view detector_15 as select t.*,w.rain_low_mm rain_low_ordinary,w.rain_high_mm rain_high_ordinary,w.rain_observed,w.daily_rain_mm,w.daily_trace,w.holiday_name,
m.distance_km,f.issued_at forecast_issued_at,f.period_to forecast_period_to,f.forecast_30min_mm,coalesce(i.nonnormal_events,0) city_nonnormal_events
from traffic_base t left join weather_calendar w using(interval_start,district)
left join forecast_mapping m on t.study_month=m.study_month and t.detector_id=m.detector_id and t.latitude=m.latitude and t.longitude=m.longitude
left join forecast_15 f on f.interval_start=t.interval_start and f.latitude=m.grid_lat and f.longitude=m.grid_lon left join incident_city i on i.interval_start=t.interval_start""")
q("""create view lamp_integrated_15 as select l.*,p.* exclude(detector_id),w.* exclude(interval_start,study_month,district),f.issued_at,f.period_to forecast_period_to,f.forecast_30min_mm from lamp_15 l left join lamp_location p on p.detector_id=l.detector_id and p.study_month=date_trunc('month',l.interval_start) left join weather_calendar w on w.interval_start=l.interval_start and w.district=p.district left join forecast_mapping m on m.study_month=p.study_month and m.detector_id=p.detector_id and m.latitude=p.latitude and m.longitude=p.longitude left join forecast_15 f on f.interval_start=l.interval_start and f.latitude=m.grid_lat and f.longitude=m.grid_lon""")
q("""create view segment_integrated_15 as select s.*,l.road_name,l.SHAPE from segment_15 s left join segment_location l on s.segment_id=l.segment_id and strftime(s.interval_start,'%Y%m')=l.study_month""")
for view,key in [('detector_15','detector_id'),('lamp_integrated_15','detector_id'),('segment_integrated_15','segment_id')]:
 n,unique=q(f"select count(*),count(distinct (interval_start,{key})) from {view}").fetchone()
 assert n==unique
 print(view,n,flush=True)
assert q('select sum(n_updates) from segment_15').fetchone()==q('select count(*) from raw.s11').fetchone()
assert q('select sum(lane_rows) from lamp_15').fetchone()==q('select count(*) from raw.s9').fetchone()
assert q('select count(*) from detector_15').fetchone()==q('select count(*) from traffic_base').fetchone()
for t in ['forecast_15','incident_15','weather_calendar']:
 print(t,q('select count(*) from '+t).fetchone(),flush=True)
q('checkpoint')
