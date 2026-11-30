"""Half-hour speed around the first qualifying district window in each selected episode."""
from pathlib import Path
import duckdb
root = Path(__file__).resolve().parents[2]
db = duckdb.connect(str(root/'data/interim/l3v2/data.duckdb'),read_only=True)
db.execute("set threads=4")
episodes = db.read_csv(str(root/'report/results/strict_rain_road_events.csv'))
db.register('episodes', episodes)
result = db.sql("""
with traffic as (
 select detector_id,time_bucket(interval '30 minutes',time,interval '15 minutes') t,
 sum(volume*speed)/nullif(sum(volume),0) v
 from s1_hard where detector_id in ('AID07106','AID05109') group by 1,2
 having count(distinct time)>=15 and sum(volume)>0
), context as (
 select tr.*,r.district,r.high, r.period_from,r.period_to,
 case when exists(select 1 from s6 where date=t::date) or isodow(t)=7 then 7
 when isodow(t)=6 then 6 else 1 end kind
 from traffic tr join s3_hard r on t>=period_from and t<period_to
 and r.district=case detector_id when 'AID07106' then 'Kwun Tong' else 'Kowloon City' end
 where not exists(select 1 from s5 where signal>=8 and period_from<t+interval '30 minutes' and period_to>t)
), ref as (
 select detector_id,year(t) yr,t::time tod,kind, median(v) base
 from context c where high=0 and exists(select 1 from s3_hard p where p.district=c.district
 and p.period_to=c.period_from and p.high=0)
 and not exists(select 1 from s4 where period_from<t+interval '30 minutes' and period_to>t)
 group by all having count(*)>=5 and median(v)>0
), paired as (
 select e.detector_id,e.episode,e.first_hour, date_diff('minute',e.first_hour,c.t) offset_min,
 c.v,base,100*(1-c.v/base) loss
 from episodes e join context c on c.detector_id=e.detector_id
 and c.t between e.first_hour-interval '30 minutes' and e.first_hour+interval '30 minutes'
 join ref on ref.detector_id=c.detector_id and yr=year(c.t) and tod=c.t::time and ref.kind=c.kind
)
select * from paired qualify count(*) over(partition by detector_id,episode)=3
order by detector_id,episode,offset_min
""").df()
result.to_csv(root/'report/results/strict_rain_onset.csv',index=False)
for device,rows in result.groupby('detector_id'):
    p=rows.pivot(index='episode',columns='offset_min',values='loss')
    print(device,len(p),p.median().round(2).to_dict(),'pre slower',(p[-30]>0).sum(),'worse first',(p[0]>p[-30]).sum(),'paired diff',(p[0]-p[-30]).median())
