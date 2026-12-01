"""python build.py path/to/integrated.duckdb ; outputs alongside script."""
import re,sys,unicodedata
from pathlib import Path
from collections import Counter
import pandas as pd
import duckdb
root=Path(__file__).resolve().parent
q=duckdb.connect().execute
q("set threads=4; set memory_limit='3GB'")
src=str(Path(sys.argv[1]).resolve()).replace("'","''")
q(f"attach '{src}' as base (read_only)")
def road(s):
    s=unicodedata.normalize('NFKC',str(s or '')).casefold()
    tokens=re.findall(r'[a-z0-9]+',s)
    abbr={'rd':'road','st':'street','hwy':'highway','ave':'avenue','blvd':'boulevard'}
    return ' '.join(abbr.get(t,t) for t in tokens)
def extract(s):
    return re.split(r'\s+near\s+|\s+-\s+',s or '',maxsplit=1,flags=re.I)[0]
loc=q('select distinct study_month,detector_id,road_name from base.traffic_base').fetchdf()
loc['road_key']=loc.road_name.map(lambda s:road(extract(s)))
inc=q("select distinct date_trunc('month',interval_start)::date study_month,road from base.incident_15").fetchdf()
lookup=[]
for month,events in inc.groupby('study_month'):
    devices=loc.loc[loc.study_month==month]
    names=sorted(set(devices.road_key)-{'','99'})
    for surface in events.road:
        value=road(surface)
        terms=set(value.split())
        # At least one shared informative token; exact keys always pass.
        generic={'road','street','highway','avenue','tunnel','flyover','east','west','north','south','central','the','of','to','from','lane','junction','bridge'}
        candidates=[n for n in names if n==value or ((terms & set(n.split()))-generic)]
        scores=sorted([(len(terms & set(n.split()))/len(terms | set(n.split())),n) for n in candidates],reverse=True)
        best,nearest=scores[0] if scores else (0,'')
        status='exact' if nearest and value==nearest else ('review' if best>=0.6 else 'unmatched')
        lookup.append([month,surface,value,nearest,best,status,len(candidates),len(names),scores[1][0] if len(scores)>1 else None])
links=pd.DataFrame(lookup,columns=['study_month','road','normalized','candidate','jaccard','status','candidate_pairs','possible_pairs','runner_up'])
links.to_csv(root/'road_linkage.csv',index=False)
loc.to_csv(root/'detector_road.csv',index=False)
q("create table accepted as select distinct study_month,road,candidate road_key from links where status='exact'")
q("""create table events as select a.study_month,a.road_key,i.interval_start,count(distinct i.incident_number) reported_incidents,count(distinct i.incident_number) filter(where i.traffic_status<>'NORMAL') nonnormal_incidents,count(distinct i.direction) filter(where trim(i.direction)<>'') reported_directions from base.incident_15 i join accepted a on a.study_month=date_trunc('month',i.interval_start) and i.road=a.road group by 1,2,3""")
q("""create table result as with traffic as (
select t.study_month,l.road_key,t.interval_start,count(*) grid_detectors,count(*) filter(where t.quality_ok) quality_detectors,
sum(t.speed_sum) filter(where quality_ok)/nullif(sum(t.speed_weight) filter(where quality_ok),0) quality_speed_kmh,
sum(t.volume_observed) filter(where quality_ok) summed_detector_volume
from base.traffic_base t join loc l using(study_month,detector_id) semi join accepted a on l.road_key=a.road_key and l.study_month=a.study_month
group by 1,2,3)
select t.*,coalesce(reported_incidents,0) reported_incidents,coalesce(nonnormal_incidents,0) nonnormal_incidents,coalesce(reported_directions,0) reported_directions from traffic t left join events using(study_month,road_key,interval_start)""")
assert q("select count(*)=count(distinct(study_month,road_key,interval_start)) and sum(case when quality_detectors=0 and quality_speed_kmh is not null then 1 else 0 end)=0 from result").fetchone()[0]
assert q('select sum(reported_incidents) from result').fetchone()==q('select sum(reported_incidents) from events').fetchone()
q(f"copy (select * from result order by study_month,road_key,interval_start) to '{root}/road_15min.parquet' (format parquet,compression zstd)")
print(links.status.value_counts(),links[['candidate_pairs','possible_pairs']].sum(),q("select study_month,count(distinct road_key),count(*),count(*) filter(where nonnormal_incidents>0), count(quality_speed_kmh) from result group by 1 order by 1").fetchall())
print(links[links.status=='review'][['road','candidate','jaccard']].head(8))
