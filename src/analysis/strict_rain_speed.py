"""First descriptive analysis on strict L3v2. Run from the repository root."""
from pathlib import Path

import duckdb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

root = Path(__file__).resolve().parents[2]
db = duckdb.connect(str(root / "data/interim/l3v2/data.duckdb"), read_only=True)
db.execute("set threads=4")
db.execute("""
create temp table hours as
select detector_id, time_bucket(interval '1 hour',time,interval '45 minutes') t,
       sum(speed*volume)/nullif(sum(volume),0) speed
from s1_hard group by 1,2
having count(distinct time)>=30 and sum(volume)>0;
create temp table location as
select m, detector_id, district from
(values (date '2024-05-01'),(date '2025-07-01'),(date '2025-08-01')) months(m)
join s2 on version<=m
qualify row_number() over(partition by m,detector_id order by version desc)=1;
create temp table weather as
select r.*, lag(high) over win prev_high, lag(period_to) over win prev_end
from s3_hard r window win as(partition by district order by period_from);
create temp table clock as
with grid as (select period_from t,max(high)>0 wet from weather group by 1),
lags as (select *,lag(t) over(order by t) prev,
max(t) filter(where wet) over(order by t rows between unbounded preceding and 1 preceding) lastwet from grid)
select t,sum(case when prev is null or t-prev>interval '1 hour' or
(wet and t-lastwet>interval '6 hours') then 1 else 0 end) over(order by t) episode from lags;
create temp table obs as
select h.*, w.low,w.high,c.episode,year(t) yr,hour(t) hr,
case when exists(select 1 from s6 where date=cast(t as date)) or isodow(t)=7 then 7
when isodow(t)=6 then 6 else 1 end kind,
w.high=0 and w.prev_high=0 and w.prev_end=t and not exists
(select 1 from s4 where period_from<t+interval '1 hour' and period_to>t) dry
from hours h join location l on h.detector_id=l.detector_id and date_trunc('month',t)=l.m
join weather w on w.district=l.district and w.period_from=t join clock c using(t)
where not exists(select 1 from s5 where signal>=8 and period_from<t+interval '1 hour' and period_to>t)
and date_trunc('month',t)=date_trunc('month',t+interval '59 minutes');
create temp table ref as select detector_id,yr,hr,kind,median(speed) base,count(*) n
from obs where dry group by all having count(*)>=5 and median(speed)>0;
create temp table wet as select o.*,100*(base-speed)/base pct,base-speed loss,
case when (low+high)/2<=5 then 1 when (low+high)/2<=10 then 2 when (low+high)/2<=20 then 3
when (low+high)/2<=40 then 4 else 5 end bin
from obs o join ref using(detector_id,yr,hr,kind) where high>0;
create temp table detectors as select bin,detector_id,episode,median(loss) loss,median(pct) pct from wet group by all;
create temp table events as select bin,episode,median(loss) loss,median(pct) pct,count(*) devices from detectors group by all
""")
out = root / "report/results"
events = db.sql("select * from events order by bin,episode").df()
summary = db.sql("""select bin,count(*) episodes,countif(pct>0) slower,median(loss) kmh,median(pct) pct,
quantile_cont(pct,.25) q25,quantile_cont(pct,.75) q75 from events group by bin order by bin""").df()
counts = db.sql("select bin,count(*) detector_hours,count(distinct detector_id) devices from wet group by bin").df()
summary = summary.merge(counts,on="bin")
print(summary.to_string(index=False),flush=True)
print(db.sql("select (select count(*) from obs where high>0) eligible,count(*) paired_rows,count(distinct episode) events,count(distinct detector_id) devices from wet").fetchall())
print(db.sql("select bin,countif(devices<5) small,countif(devices>=5 and pct>0) slower5,median(pct) filter(where devices>=5) pct5 from events group by bin order by bin").fetchall())
events.to_csv(out / "strict_rain_speed_events.csv",index=False)
summary.to_csv(out / "strict_rain_speed_summary.csv",index=False)
fig,ax=plt.subplots(figsize=(8,4.6))
ax.boxplot([events.loc[events.bin==i,'pct'] for i in range(1,6)],showfliers=True)
ax.axhline(0,color='gray',linewidth=.8)
ax.set_xticks(range(1,6),['(0,5]','(5,10]','(10,20]','(20,40]','>40'])
ax.set(xlabel='District hourly rainfall range midpoint (mm)',ylabel='Speed loss vs dry baseline (%)',title='Speed loss across rain episodes')
fig.text(.5,.01,'Strict S1/S3 | May 2024, July–August 2025 | One value per episode per rainfall band',ha='center',fontsize=8)
fig.tight_layout(rect=(0,.04,1,1))
fig.savefig(root / "report/figures/strict_rain_speed.png",dpi=180)

# Compare locations exposed to the same district bulletin at the same hour.
road_events = db.sql("""
with ranked as (
 select w.*, l.district, median(pct) over peers district_loss,
        count(*) over peers peer_count
 from wet w join location l on l.detector_id=w.detector_id and l.m=date_trunc('month',w.t)
 where bin>=3 window peers as (partition by w.t,l.district)
)
select detector_id, district, episode,min(t) first_hour, count(*) as wet_hours,
       median(pct) speed_loss_pct,median(pct-district_loss) excess_pp
from ranked where peer_count>=5 group by all
""").df()
episodes = sorted(road_events.episode.unique())
mid = (len(episodes)+1)//2
road_events['early'] = road_events.episode.isin(episodes[:mid])
rows=[]
for (device,district), group in road_events.groupby(['detector_id','district']):
    early=group[group.early].excess_pp
    late=group[~group.early].excess_pp
    if min(len(early),len(late))>=3:
        rows.append(dict(detector_id=device,district=district,early_n=len(early),late_n=len(late),
                         early_pp=early.median(),late_pp=late.median(),loss_pct=group.speed_loss_pct.median(),
                         above_district=int((group.excess_pp>0).sum())))
roads=pd.DataFrame(rows).sort_values(['early_pp','detector_id'],ascending=[False,True])
names=db.sql("""select detector_id,arg_max(road_name,version) road_name from s2
where version<='2025-08-01' group by detector_id""").df()
roads=roads.merge(names,on='detector_id',how='left')
roads.to_csv(out/'strict_rain_road_comparison.csv',index=False)
road_events.to_csv(out/'strict_rain_road_events.csv',index=False)
top=roads.head(20)
print('Episodes, split, devices, rank rho, top20 positive, top20 overlap, early and late medians for early top20:')
print(len(episodes),mid,len(roads),roads.early_pp.rank().corr(roads.late_pp.rank()),(top.late_pp>0).sum(),
      len(set(top.detector_id)&set(roads.nlargest(20,'late_pp').detector_id)),top.early_pp.median(),top.late_pp.median())
print(top.head(6).to_string(index=False))
print(road_events.loc[~road_events.early,'first_hour'].min())
