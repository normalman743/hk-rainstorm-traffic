"""Match the two onset cohorts to an as-issued local half-hour rainfall forecast."""
from pathlib import Path
import duckdb
import pandas as pd

root = Path(__file__).resolve().parents[2]
results = root / 'report/results'
db = duckdb.connect(str(root/'data/interim/l3v2/data.duckdb'), read_only=True)
db.execute("set threads=4")
onset = pd.read_csv(results/'strict_rain_onset.csv',parse_dates=['first_hour'])
db.register('onset',onset)
# Materialize the small geographic subset before joining timestamps.
db.execute("""create temp table nearby as select * from s7 where latitude between 22.28 and 22.35
 and longitude between 114.15 and 114.27""")
matched = db.sql("""
with cases as (
 select detector_id,episode,first_hour,
 max(loss) filter(where offset_min=0)-max(loss) filter(where offset_min=-30) extra_loss_pp,
 max(v) filter(where offset_min=-30)-max(v) filter(where offset_min=0) speed_drop_kmh
 from onset group by all
), locations as (
 select distinct detector_id,latitude,longitude from s2 where detector_id in (select detector_id from cases)
), points as (
 select distinct latitude,longitude from nearby where latitude between 22.28 and 22.35 and longitude between 114.15 and 114.27
), grid as (
 select l.detector_id,p.*, 111.2*sqrt((p.latitude-l.latitude)^2+
 ((p.longitude-l.longitude)*cos(radians(l.latitude)))^2) km
 from locations l cross join points p qualify row_number() over(partition by l.detector_id order by km,p.latitude,p.longitude)=1
), forecasts as (
 select g.detector_id,g.km,s.* from nearby s join grid g using(latitude,longitude)
), candidates as (
 select c.*,f.issued_at,f.period_to,f.latitude,f.longitude,f.km,f.rainfall,
 date_diff('minute',greatest(c.first_hour,f.period_to-interval '30 minutes'),
 least(c.first_hour+interval '30 minutes',f.period_to)) overlap_min
 from cases c left join forecasts f on f.detector_id=c.detector_id and f.issued_at<=c.first_hour
 and f.issued_at>c.first_hour-interval '30 minutes' and f.period_to>c.first_hour
 and f.period_to-interval '30 minutes'<c.first_hour+interval '30 minutes'
)
select * from candidates qualify row_number() over(partition by detector_id,episode order by issued_at desc nulls last,overlap_min desc,period_to)=1
order by detector_id,first_hour
""").df()
matched.to_csv(results/'strict_rain_s7_onset.csv',index=False)
for device,group in matched.groupby('detector_id'):
    g=group.dropna(subset=['rainfall'])
    print(device,len(group),len(g),'km',g.km.unique(),'overlap',g.overlap_min.tolist())
    print(g[['rainfall','extra_loss_pp','speed_drop_kmh']].corr(method='spearman'))
    print(g[['first_hour','rainfall','extra_loss_pp','speed_drop_kmh']].round(2).to_string(index=False))
