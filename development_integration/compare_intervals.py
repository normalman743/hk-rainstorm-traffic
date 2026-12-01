"""Descriptive paired comparison. Not a forecasting benchmark or incident ground truth."""
import argparse,json,math
from pathlib import Path
import duckdb,pandas as pd,numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

def lit(x):return "'"+str(x).replace("'","''")+"'"

def run(out,coverage=.8,dest=None):
 input_dir=Path(out).resolve();out=Path(dest).resolve() if dest else input_dir;out.mkdir(exist_ok=True,parents=True)
 c=duckdb.connect(str(out/'comparison.duckdb'))
 c.execute("SET memory_limit='4GB'");c.execute('SET threads=2')
 c.execute('SET preserve_insertion_order=false')
 c.execute(f"SET temp_directory={lit(out/'compare_spill')}")
 for m in [5,15]:c.execute(f'''CREATE OR REPLACE VIEW f{m} AS SELECT * REPLACE(
  (coverage_raw>={coverage} AND speed_weight>=5 AND max_lanes_in_period<=expected_lanes) AS quality_ok)
  FROM read_parquet({lit(input_dir/f"s1_integrated_{m}min_[0-9]*.parquet")})''')
 # Common quarter-hour dry baseline for both resolutions: removes baseline-definition differences.
 c.execute('''CREATE OR REPLACE TABLE baseline AS
  SELECT study_month,detector_id,day_type,
   (extract(hour FROM interval_start)*4+floor(extract(minute FROM interval_start)/15))::SMALLINT AS quarter_slot,
   median(speed_kmh) AS baseline_speed_kmh,count(DISTINCT interval_start::DATE)::SMALLINT AS baseline_days
  FROM f15 WHERE quality_ok AND dry_reference_candidate AND typhoon_max<8
  GROUP BY 1,2,3,4''')
 c.execute(f"COPY baseline TO {lit(out/'dry_speed_baseline.parquet')} (FORMAT PARQUET,COMPRESSION ZSTD)")
 for m in [5,15]:
  c.execute(f'''CREATE OR REPLACE VIEW e{m} AS SELECT f.*,b.baseline_speed_kmh,b.baseline_days,
    f.speed_kmh/nullif(b.baseline_speed_kmh,0) AS speed_ratio
   FROM f{m} f LEFT JOIN baseline b ON f.study_month=b.study_month AND f.detector_id=b.detector_id
    AND f.day_type=b.day_type AND b.quarter_slot=extract(hour FROM f.interval_start)*4+floor(extract(minute FROM f.interval_start)/15)''')
 # Monthly full-grid quality summaries, including entirely absent detector-days within each observed detector-month cohort.
 summary=[]
 for m in [5,15]:
  df=c.execute(f'''SELECT {m} AS interval_minutes,study_month,count(*) AS expected_slots,
   count(*) FILTER(WHERE n_lane_rows>0) AS observed_slots,
   count(*) FILTER(WHERE speed_kmh IS NOT NULL) AS speed_available_slots,
   count(*) FILTER(WHERE quality_ok) AS quality_slots,
   count(*) FILTER(WHERE quality_ok AND warning_max>0) AS warning_quality_slots,
   count(*) FILTER(WHERE warning_max>0) AS warning_expected_slots,
   count(*) FILTER(WHERE max_lanes_in_period>expected_lanes) AS lane_excess_slots,
   count(*) FILTER(WHERE district IS NULL) AS unmatched_location_slots,
   count(*) FILTER(WHERE rain_period_from IS NULL) AS unmatched_rain_slots,
   median(coverage_raw) AS median_coverage,avg(coverage_raw) AS mean_coverage,
   count(*) FILTER(WHERE quality_ok AND baseline_days>=3 AND baseline_speed_kmh>=20) AS baseline_eligible_slots
   FROM e{m} GROUP BY study_month ORDER BY study_month''').df()
  summary.append(df)
 metrics=pd.concat(summary,ignore_index=True)
 for col in ['observed','speed_available','quality','baseline_eligible']:
  metrics[col+'_pct']=100*metrics[col+'_slots']/metrics.expected_slots
 metrics['warning_quality_pct']=100*metrics.warning_quality_slots/metrics.warning_expected_slots
 metrics.to_csv(out/'comparison_by_month.csv',index=False)
 # Coverage threshold sensitivity, with denominator full grid at each scale.
 sensitivity=[]
 for m in [5,15]:
  for threshold in [.5,.8,1.]:
   r=c.execute(f'''SELECT count(*),count(*) FILTER(WHERE coverage_raw>={threshold} AND speed_weight>=5 AND max_lanes_in_period<=expected_lanes),
    count(*) FILTER(WHERE warning_max>0),count(*) FILTER(WHERE warning_max>0 AND coverage_raw>={threshold} AND speed_weight>=5 AND max_lanes_in_period<=expected_lanes)
    FROM f{m}''').fetchone()
   sensitivity.append(dict(interval_minutes=m,coverage_threshold=threshold,expected_slots=r[0],accepted_slots=r[1],accepted_pct=100*r[1]/r[0],warning_expected_slots=r[2],warning_accepted_slots=r[3],warning_accepted_pct=100*r[3]/r[2]))
 pd.DataFrame(sensitivity).to_csv(out/'coverage_threshold_sensitivity.csv',index=False)
 print('SUMMARY COMPLETE',flush=True)
 # Build common parent blocks. Require all three 5-min slots to pass quality plus >=3 dry reference days.
 c.execute('''CREATE OR REPLACE TABLE paired AS
  WITH siblings AS (
   SELECT detector_id,time_bucket(INTERVAL '15 minutes',interval_start) AS parent_start,
    count(*) AS n5,bool_and(quality_ok) AS all5quality,
    sum(speed_sum) AS speed_sum5,sum(speed_weight) AS speed_weight5,
    sum(speed_sq_weighted_sum) AS sum_wv2,
    sum(speed_sum*speed_sum/nullif(speed_weight,0)) AS sum_w_group_v2,
    min(speed_ratio) AS minimum_ratio5,max(speed_kmh) AS maximum_speed5,
    count(*) FILTER(WHERE speed_ratio<0.7) AS nslow5,
    bool_or(speed_ratio<0.7 AND extract(minute FROM interval_start)%15=0) AS slow_at0,
    bool_or(speed_ratio<0.7 AND extract(minute FROM interval_start)%15=5) AS slow_at5,
    bool_or(speed_ratio<0.7 AND extract(minute FROM interval_start)%15=10) AS slow_at10
   FROM e5 GROUP BY 1,2)
  SELECT f.*,s.* EXCLUDE(detector_id,parent_start),
   f.speed_ratio<0.7 AS slow15,
   (s.slow_at0 AND s.slow_at5) OR (s.slow_at5 AND s.slow_at10) AS has_adjacent_slow5,
   greatest(0,s.sum_wv2-s.sum_w_group_v2) AS sse5,
   greatest(0,s.sum_wv2-s.speed_sum5*s.speed_sum5/nullif(s.speed_weight5,0)) AS sse15
  FROM e15 f JOIN siblings s ON f.detector_id=s.detector_id AND f.interval_start=s.parent_start
  WHERE f.quality_ok AND s.all5quality AND s.n5=3 AND f.baseline_days>=3 AND f.baseline_speed_kmh>=20 AND f.typhoon_max<8''')
 paired=[]
 for condition,label in [('true','all'),('warning_max>0','warning'),('warning_max=0','no_warning'),('warning_max>0 AND high_speed_n=0','warning_no_raw_speed_above160')]:
  r=c.execute(f'''SELECT count(*) AS parents,
    sum(nslow5) AS slow_5min_slots,sum(CASE WHEN NOT slow15 THEN nslow5 ELSE 0 END) AS masked_slow_5min_slots,
    count(*) FILTER(WHERE nslow5>0) AS parents_with_slow5,
    count(*) FILTER(WHERE nslow5>0 AND NOT slow15) AS masked_parent_count,
    count(*) FILTER(WHERE has_adjacent_slow5) AS parents_with_adjacent_slow5,
    count(*) FILTER(WHERE has_adjacent_slow5 AND NOT slow15) AS masked_adjacent_parent_count,
    sqrt(sum(sse5)/nullif(sum(speed_weight5),0)) AS reconstruction_rmse5,
    sqrt(sum(sse15)/nullif(sum(speed_weight5),0)) AS reconstruction_rmse15
    FROM paired WHERE {condition}''').df().iloc[0].to_dict()
  r['stratum']=label
  r['masked_slow5_pct']=100*r['masked_slow_5min_slots']/r['slow_5min_slots'] if r['slow_5min_slots'] else None
  r['masked_adjacent_parent_pct']=100*r['masked_adjacent_parent_count']/r['parents_with_adjacent_slow5'] if r['parents_with_adjacent_slow5'] else None
  paired.append(r)
 pd.DataFrame(paired).to_csv(out/'paired_comparison.csv',index=False)
 c.execute(f'''COPY (SELECT study_month,count(*) AS paired_warning_parents,
  sum(nslow5) AS slow5_slots,sum(CASE WHEN NOT slow15 THEN nslow5 ELSE 0 END) AS masked_slow5_slots,
  count(*) FILTER(WHERE has_adjacent_slow5) AS adjacent_slow_parents,
  count(*) FILTER(WHERE has_adjacent_slow5 AND NOT slow15) AS masked_adjacent_slow_parents
  FROM paired WHERE warning_max>0 GROUP BY 1 ORDER BY 1)
  TO {lit(out/'paired_warning_by_month.csv')} (HEADER)''')
 # Same fully observed parent exposure for road rankings: >=60 warning-minutes, typhoon>=8 excluded.
 c.execute('''CREATE OR REPLACE TABLE ranks5 AS SELECT e.detector_id,median(e.speed_ratio)-1 AS sensitivity5,count(*) AS n5
  FROM e5 e JOIN paired p ON e.detector_id=p.detector_id AND time_bucket(INTERVAL '15 minutes',e.interval_start)=p.interval_start
  WHERE p.warning_max>0 GROUP BY e.detector_id HAVING count(*)>=12''')
 c.execute('''CREATE OR REPLACE TABLE ranks15 AS SELECT detector_id,median(speed_ratio)-1 AS sensitivity15,count(*) AS n15
  FROM paired WHERE warning_max>0 GROUP BY detector_id HAVING count(*)>=4''')
 ranks=c.execute('SELECT * FROM ranks5 JOIN ranks15 USING(detector_id)').df()
 rho=ranks.sensitivity5.rank().corr(ranks.sensitivity15.rank()) if len(ranks)>1 else None
 topn=min(20,len(ranks)); overlap=len(set(ranks.nsmallest(topn,'sensitivity5').detector_id)&set(ranks.nsmallest(topn,'sensitivity15').detector_id))
 ranks.sort_values('sensitivity5').to_csv(out/'warning_sensitivity_rank_comparison.csv',index=False)
 c.execute(f'''COPY (SELECT p.detector_id,p.interval_start AS parent_start,p.road_name,p.district,p.warning_max,
    p.baseline_speed_kmh,p.speed_kmh AS speed15,p.speed_ratio AS ratio15,p.minimum_ratio5,p.nslow5,p.has_adjacent_slow5,
    e.interval_start,e.speed_kmh AS speed5,e.speed_ratio AS ratio5,e.coverage_raw,e.speed_weight,e.occupancy_pct
   FROM (SELECT * FROM paired WHERE warning_max>0 AND nslow5>0 AND NOT slow15 AND maximum_speed5<=130
    ORDER BY has_adjacent_slow5 DESC,minimum_ratio5 LIMIT 30) p
   JOIN e5 e ON p.detector_id=e.detector_id AND p.interval_start=time_bucket(INTERVAL '15 minutes',e.interval_start)
   ORDER BY p.has_adjacent_slow5 DESC,p.minimum_ratio5,p.detector_id,p.interval_start,e.interval_start)
   TO {lit(out/'real_slowdown_examples.csv')} (HEADER)''')
 # Conservation/uniqueness checks; don't silently accept joins that multiply rows.
 mismatch=c.execute('''WITH a AS(SELECT detector_id,time_bucket(INTERVAL '15 minutes',interval_start) AS t,
   sum(n_lane_rows) AS n,sum(speed_sum) AS s,sum(speed_weight) AS w,sum(volume_observed) AS v FROM f5 GROUP BY 1,2)
  SELECT count(*) FROM a JOIN f15 b ON a.detector_id=b.detector_id AND a.t=b.interval_start
   WHERE a.n<>b.n_lane_rows OR abs(coalesce(a.s,0)-coalesce(b.speed_sum,0))>1e-5
    OR abs(coalesce(a.w,0)-coalesce(b.speed_weight,0))>1e-5 OR abs(coalesce(a.v,0)-coalesce(b.volume_observed,0))>1e-5''').fetchone()[0]
 checks={'conservation_mismatched_parent_blocks':mismatch,
         'ranking_common_detectors':len(ranks),'ranking_spearman':rho,'top_n':topn,'top_n_overlap':overlap,
         'baseline_min_days':3,'baseline_min_kmh':20,'exploratory_slowdown_ratio':0.7,
         'ranking_min_warning_minutes':60}
 assert mismatch==0, checks
 for m in [5,15]:
  r=c.execute(f'SELECT count(*),count(DISTINCT(detector_id,interval_start)),sum(n_lane_rows) FROM f{m}').fetchone()
  checks[f'rows_{m}min']=r[0];checks[f'unique_keys_{m}min']=r[1];checks[f'accepted_lane_rows_{m}min']=r[2]
  assert r[0]==r[1]
 (out/'verification.json').write_text(json.dumps(checks,indent=2))
 # Full aggregate summary weighted by expected time slots, not unweighted averaging of monthly percentages.
 totals=[]
 for m in [5,15]:
  d=metrics[metrics.interval_minutes==m];v={'interval_minutes':m}
  for col in ['expected_slots','observed_slots','speed_available_slots','quality_slots','warning_quality_slots','warning_expected_slots','baseline_eligible_slots','lane_excess_slots','unmatched_location_slots','unmatched_rain_slots']:v[col]=int(d[col].sum())
  for name in ['observed','speed_available','quality','baseline_eligible']:v[name+'_pct']=100*v[name+'_slots']/v['expected_slots']
  v['warning_quality_pct']=100*v['warning_quality_slots']/v['warning_expected_slots']
  totals.append(v)
 pd.DataFrame(totals).to_csv(out/'comparison_overall.csv',index=False)
 plot(out,c,metrics,ranks,coverage)
 (out/'summary.json').write_text(json.dumps({'coverage_threshold':coverage,'overall':totals,'paired':paired,'checks':checks},indent=2,default=str))
 c.close();print(json.dumps({'overall':totals,'paired':paired,'checks':checks},default=str),flush=True)

def plot(out,c,monthly,ranks,coverage=.8):
 plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False})
 fig,ax=plt.subplots(1,2,figsize=(11,4.3),layout='constrained')
 labels=[str(x)[:7] for x in sorted(monthly.study_month.unique())];x=np.arange(len(labels))
 for i,m in enumerate([5,15]):
  d=monthly[monthly.interval_minutes==m].sort_values('study_month')
  ax[0].bar(x+(i-.5)*.32,d.quality_pct,width=.32,label=f'{m} min')
 ax[0].set_xticks(x,labels);ax[0].set_ylabel('Usable slots (% of full monthly grid)');ax[0].legend();ax[0].set_title(f'Quality: coverage >={coverage:.0%}, >=5 vehicles')
 if len(ranks):
  ax[1].scatter(ranks.sensitivity5*100,ranks.sensitivity15*100,s=12,alpha=.5)
  low=min(ranks.sensitivity5.min(),ranks.sensitivity15.min())*100;high=max(ranks.sensitivity5.max(),ranks.sensitivity15.max())*100
  ax[1].plot([low,high],[low,high],'--',color='gray');ax[1].set_xlabel('5-min sensitivity (%)');ax[1].set_ylabel('15-min sensitivity (%)')
 paired_months=c.execute('SELECT DISTINCT study_month FROM paired WHERE warning_max>0 ORDER BY 1').fetchall()
 month_label=', '.join(str(r[0])[:7] for r in paired_months)
 ax[1].set_title(f'Warning rankings: {len(ranks)} detectors\npaired months: {month_label}',fontsize=10)
 fig.savefig(out/'comparison.png',dpi=180);plt.close(fig)
 ex=pd.read_csv(out/'real_slowdown_examples.csv')
 if len(ex[ex.baseline_speed_kmh>=40]):ex=ex[ex.baseline_speed_kmh>=40]
 if len(ex):
  r=ex.iloc[0];id=r.detector_id;start=pd.Timestamp(r.parent_start)-pd.Timedelta(minutes=60);end=start+pd.Timedelta(minutes=150)
  fig,ax=plt.subplots(figsize=(11,4),layout='constrained')
  for m in [5,15]:
   d=c.execute(f'''SELECT interval_start,speed_kmh,baseline_speed_kmh*0.7 AS threshold,quality_ok
    FROM e{m} WHERE detector_id={lit(id)} AND interval_start>={lit(start)}::TIMESTAMP AND interval_start<={lit(end)}::TIMESTAMP ORDER BY 1''').df()
   d.loc[~d.quality_ok.fillna(False),'speed_kmh']=np.nan
   ax.step(d.interval_start,d.speed_kmh,where='post',label=f'{m}-min speed',linewidth=1.5)
   if m==5:ax.step(d.interval_start,d.threshold,where='post',label='0.7 x dry reference',linestyle=':',color='gray')
  ax.axvspan(pd.Timestamp(r.parent_start),pd.Timestamp(r.parent_start)+pd.Timedelta(minutes=15),alpha=.15,color='red')
  ax.set_ylabel('Speed (km/h)');ax.set_title(f'Real example: {id} | {r.parent_start} | {r.district}');ax.legend(ncol=3)
  fig.savefig(out/'real_example.png',dpi=180);plt.close(fig)

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--out',default='output');p.add_argument('--coverage',type=float,default=.8);p.add_argument('--dest');a=p.parse_args();run(a.out,a.coverage,a.dest)
