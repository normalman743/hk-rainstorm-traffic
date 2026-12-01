from pathlib import Path
import duckdb
root=Path(__file__).resolve().parent
c=duckdb.connect(str(root/'integrated.duckdb'))
c.execute("set threads=4;set memory_limit='3GB'")
c.execute("""create or replace view incident_road_candidates as
with roads as (select distinct strftime(interval_start,'%Y%m') study_month, road from incident_15)
select r.study_month,r.road,l.segment_id,count(*) over(partition by r.study_month,r.road) candidate_segments
from roads r join segment_location l on l.study_month=r.study_month and upper(trim(l.road_name))=upper(trim(r.road))
where trim(r.road) not in ('','-99')""")
parts=[]
for view in ('detector_15','lamp_integrated_15','segment_integrated_15','forecast_15','incident_15','weather_calendar'):
 extra={'detector_15':',count(forecast_30min_mm) forecast_match,count(daily_rain_mm) daily_rain_match','lamp_integrated_15':',count(version) location_match,count(forecast_30min_mm) forecast_match','segment_integrated_15':',count(SHAPE) geometry_match'}.get(view,'')
 df=c.execute(f"select strftime(interval_start,'%Y-%m') as study_month,count(*) n {extra} from {view} group by 1 order by 1").fetchdf()
 df.insert(0,'dataset',view)
 parts.append(df)
import pandas as pd
pd.concat(parts,ignore_index=True).to_csv(root/'checks.csv',index=False)
print((root/'checks.csv').read_text())
print(c.execute("select count(*) from forecast_15 where issued_at>interval_start or period_to<interval_start+interval '15 minutes' or period_to-interval '30 minutes'>interval_start").fetchone())
