"""Reproducible RQ1/RQ2 on the supplied L3v3 DuckDB, without changing legacy outputs.

Run: python -m src.analysis.l3v3 [--stage prepare|rq1|rq2|all] [--threshold 80 50]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
import warnings
from pathlib import Path

import duckdb
import lightgbm as lgb
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import scipy
import sklearn
from scipy.stats import spearmanr
from sklearn.model_selection import GroupKFold
from sklearn.metrics import average_precision_score

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / 'data/hk_15min/data.duckdb'
OUT = ROOT / 'report'
SEED = 5001
KEYS = 'study_month, detector_id, day_type, quarter_slot'
TIME = ['quarter_slot', 'day_type', 'is_holiday']
ROAD = ['latitude', 'longitude', 'rotation', 'district', 'expected_lanes', 'base_speed', 'base_occupancy']
RAIN = ['rain_mid_1h_mm', 'rain_high_1h_mm', 'rain_lag1']
WARN = ['warning_max']
FEATURES = {'time': TIME, 'time+road': TIME+ROAD, '+rain': TIME+ROAD+RAIN,
            '+warning': TIME+ROAD+WARN, '+rain+warning': TIME+ROAD+RAIN+WARN}
PARAMS = dict(n_estimators=300, learning_rate=.05, num_leaves=63, min_child_samples=200,
              subsample=.8, subsample_freq=1, colsample_bytree=.8, random_state=SEED,
              n_jobs=8, verbosity=-1, deterministic=True, force_col_wise=True)


def dump(path, value):
    def clean(v):
        if isinstance(v, dict): return {k:clean(x) for k,x in v.items()}
        if isinstance(v, (list,tuple)): return [clean(x) for x in v]
        if isinstance(v, (float,np.floating)): return float(v) if np.isfinite(v) else None
        if isinstance(v, np.integer): return int(v)
        return v
    Path(path).write_text(json.dumps(clean(value), ensure_ascii=False, indent=2, default=str,allow_nan=False), encoding='utf-8')


def log(s):
    print(s, flush=True)


def prepare():
    OUT.mkdir(parents=True, exist_ok=True)
    c = duckdb.connect(str(DB), read_only=True)
    c.execute('set threads=8')
    # Read-only connection; all derived tables are temporary.
    c.execute('''create temp table days as
      select cast(interval_start as date) date from traffic_base where typhoon_max<8
      group by 1 having max(warning_max)>0 or max(rain_mid_1h_mm)>=10''')
    days = c.sql('select * from days order by date').df()
    days['event'] = (days.date.diff() != pd.Timedelta(days=1)).cumsum().astype(int)
    days.to_csv(OUT/'event_days.csv', index=False)
    c.register('events', days)
    c.execute('''create temp table weather as select distinct district,interval_start,
      rain_high_1h_mm,rain_mid_1h_mm from traffic_base''')
    assert c.sql('select count(*)-count(distinct (district,interval_start)) from weather').fetchall()[0][0] == 0
    c.execute('''create temp table x as select t.*,
      cast(t.interval_start as date) date,
      (hour(t.interval_start)*4+minute(t.interval_start)//15)::int quarter_slot,
      p.rain_mid_1h_mm rain_lag1, p.rain_high_1h_mm rain_high_lag1, e.event
      from traffic_base t left join weather p
      on t.district=p.district and t.interval_start=p.interval_start+interval '1 hour'
      left join events e on cast(t.interval_start as date)=e.date''')
    audit = c.sql('''select study_month, count(*) total, count(*) filter(where quality_ok) quality80,
      count(*) filter(where coverage_raw>=.5 and speed_weight>=5 and max_lanes_in_period<=expected_lanes) quality50,
      count(*) filter(where rain_mid_1h_mm is null) missing_rain,
      count(*) filter(where quality_ok and warning_max>=2) severe80,
      quantile_cont(coverage_raw,.5) median_coverage from x group by 1 order by 1''').df()
    audit.to_csv(OUT/'coverage.csv', index=False)
    audit_all = {'rows': c.sql('select count(*) from x').fetchall()[0][0],
                 'duplicate_keys': c.sql('select count(*)-count(distinct (detector_id,interval_start)) from x').fetchall()[0][0],
                 'events': int(days.event.nunique()), 'event_days':len(days)}
    assert audit_all['duplicate_keys'] == 0
    for threshold in (80, 50):
        dest=OUT/str(threshold); dest.mkdir(exist_ok=True)
        quality = 'quality_ok' if threshold==80 else 'coverage_raw>=.5 and speed_weight>=5 and max_lanes_in_period<=expected_lanes'
        c.execute(f'''create or replace temp view eligible as select * from x where {quality}
          and isfinite(speed_kmh) and speed_kmh>=0 and typhoon_max<8
          and rain_mid_1h_mm is not null''')
        counts = {}
        for task in ('rq1','rq2'):
            exclude_events = 'and event is null' if task=='rq2' else ''
            c.execute(f'''create or replace temp table baseline as select {KEYS},
              median(speed_kmh) base_speed, median(occupancy_pct) base_occupancy,
              count(distinct date) base_days from eligible
              where rain_high_1h_mm=0 and rain_high_lag1=0 and warning_max=0 {exclude_events}
              group by {KEYS} having count(distinct date)>=3 and median(speed_kmh)>0''')
            selection = 'where event is not null' if task=='rq2' else ''
            frame=c.sql(f'''select e.detector_id,e.interval_start,e.study_month,e.date,e.event,
              e.day_type,e.quarter_slot,e.is_holiday,e.expected_lanes,e.district,e.road_name,
              e.latitude,e.longitude,e.rotation,e.speed_kmh,e.occupancy_pct,e.warning_max,
              e.rain_mid_1h_mm,e.rain_high_1h_mm,e.rain_lag1,b.base_speed,b.base_occupancy,b.base_days,
              e.speed_kmh/b.base_speed ratio,e.occupancy_pct-b.base_occupancy occupancy_delta
              from eligible e join baseline b using ({KEYS}) {selection}
              order by e.interval_start,e.detector_id''').df()
            assert not frame.duplicated(['detector_id','interval_start']).any()
            assert np.isfinite(frame.ratio).all()
            frame.to_parquet(dest/f'{task}_input.parquet', index=False)
            counts[task] = {'rows':len(frame), 'detectors':frame.detector_id.nunique(),
              'days':frame.date.nunique(),'events':frame.event.nunique(),
              'severe':int((frame.warning_max>=2).sum()),
              'by_month':frame.groupby('study_month').agg(rows=('ratio','size'),
                severe=('warning_max',lambda s:int((s>=2).sum()))).reset_index().to_dict('records')}
            log(f'{threshold} {task}: {counts[task]}')
        dump(dest/'data_audit.json',counts)
    dump(OUT/'audit.json',audit_all)
    digest=hashlib.sha256()
    with DB.open('rb') as f:
        for block in iter(lambda:f.read(8*1024*1024),b''): digest.update(block)
    dump(OUT/'manifest.json', {'input':str(DB.relative_to(ROOT)), 'sha256':digest.hexdigest(),
      'python':platform.python_version(),'duckdb':duckdb.__version__, 'lightgbm':lgb.__version__,
      'sklearn':sklearn.__version__,'numpy':np.__version__,'pandas':pd.__version__,
      'scipy':scipy.__version__,'seed':SEED,'parameters':PARAMS,'feature_sets':FEATURES,
      'rq2_baseline':'same-month dry non-event days only; >=3 days; no event-day traffic in baseline',
      'target':'contemporaneous ratio; congested iff ratio < 0.7'})
    c.close()


def rq1(threshold):
    dest=OUT/str(threshold); df=pd.read_parquet(dest/'rq1_input.parquet')
    attr=df.sort_values('interval_start').groupby('detector_id').agg(
      road=('road_name','last'),district=('district','last'),latitude=('latitude','last'),longitude=('longitude','last'))
    det=attr.copy()
    for name,mask in [('warn',df.warning_max>=2),('rain',df.rain_mid_1h_mm>=10)]:
        g=df[mask].groupby('detector_id')
        det[f'n_{name}']=g.size()
        det[f'events_{name}']=g.event.nunique()
        det[f's_{name}']=g.ratio.median()-1
        det.loc[det[f'n_{name}'].fillna(0)<20,f's_{name}']=np.nan
    severe=df[df.warning_max>=2]
    det['occupancy_delta']=severe.groupby('detector_id').occupancy_delta.median()
    det['exposure']=severe.groupby('detector_id').rain_mid_1h_mm.median()
    e=det.dropna(subset=['s_warn','exposure'])
    slope,intercept=np.polyfit(e.exposure,e.s_warn,1) if len(e)>2 and e.exposure.nunique()>1 else (np.nan,np.nan)
    det['s_warn_adj']=det.s_warn-slope*(det.exposure-e.exposure.mean())
    # Same storm grouping as RQ2; never split adjacent rainy days across halves.
    stability={}
    for label,mask in [('warn',df.warning_max>=2),('rain',df.rain_mid_1h_mm>=10)]:
        halves=[]
        for half in (0,1):
            g=df[mask & (df.event%2==half)].groupby('detector_id').ratio.agg(['median','size'])
            halves.append(g.loc[g['size']>=20,'median'])
        both=pd.concat(halves,axis=1,keys=['a','b']).dropna()
        stability[label]={'detectors':len(both),'spearman':float(spearmanr(both.a,both.b).statistic) if len(both)>2 else None,
          'top50_overlap':len(set(both.a.nsmallest(50).index)&set(both.b.nsmallest(50).index))}
    # Mixed slopes retain the legacy RQ1 secondary measure, on a reproducible sample.
    from src.analysis.rq1 import mixed_slopes
    mixed={}
    compat=df.rename(columns={'rain_mid_1h_mm':'rain_mid','warning_max':'warn_level'})
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        det['slope']=mixed_slopes(compat,mixed)
    mixed['mixed_model']['warnings']=list(dict.fromkeys(str(w.message) for w in caught))
    det=det.sort_values('s_warn'); det.to_csv(dest/'rq1_detectors.csv')
    district=det.groupby('district').agg(n=('s_warn','count'),s_warn=('s_warn','median'),
      s_rain=('s_rain','median'),s_warn_adj=('s_warn_adj','median'),occupancy_delta=('occupancy_delta','median')).sort_values('s_warn')
    district.to_csv(dest/'rq1_districts.csv')
    # Event bootstrap for top detector medians, conditional on the fixed dry baseline.
    rng=np.random.default_rng(SEED); intervals=[]
    for detector in det.s_warn.dropna().head(12).index:
        parts=[g.ratio.to_numpy() for _,g in severe[severe.detector_id==detector].groupby('event')]
        if len(parts)>=3:
            boot=[np.median(np.concatenate([parts[k] for k in rng.integers(0,len(parts),len(parts))]))-1 for _ in range(1000)]
            lo,hi=np.quantile(boot,[.025,.975])
        else: lo=hi=np.nan
        intervals.append({'detector_id':detector,'lo':lo,'hi':hi,'events':len(parts)})
    pd.DataFrame(intervals,columns=['detector_id','lo','hi','events']).to_csv(dest/'rq1_top_intervals.csv',index=False)
    dump(dest/'rq1.json',{'rows':len(df),'ranked_warning':int(det.s_warn.notna().sum()),
      'ranked_rain':int(det.s_rain.notna().sum()),'median_warning_effect':float(det.s_warn.median()),
      'median_rain_effect':float(det.s_rain.median()),'median_occupancy_delta':float(det.occupancy_delta.median()),
      'exposure_slope':slope,'split_half':stability,**mixed,
      'top12':det.dropna(subset=['s_warn']).head(12).reset_index().to_dict('records')})
    log(f'{threshold} RQ1 complete')


def aggregate_stats(stats):
    n=stats['n'].sum(); tp=stats.tp.sum(); fp=stats.fp.sum(); fn=stats.fn.sum()
    return {'n':int(n),'mae':stats.ae.sum()/n if n else np.nan,
      'f1':2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0.,
      'precision':tp/(tp+fp) if tp+fp else 0.,'recall':tp/(tp+fn) if tp+fn else 0.,
      'prevalence':stats.positive.sum()/n if n else np.nan}


def rq2(threshold):
    dest=OUT/str(threshold); df=pd.read_parquet(dest/'rq2_input.parquet')
    for col in ['district','day_type']: df[col]=df[col].fillna('Unknown').astype('category')
    df['is_holiday']=df.is_holiday.astype(int)
    y=df.ratio.to_numpy(); truth=y<.7
    folds=min(5,df.event.nunique())
    if folds<2: raise ValueError('Insufficient independent events')
    splitter=GroupKFold(folds); allstats=[]; foldmap=[]; importance=[]; preds=[]
    for fold,(tr,te) in enumerate(splitter.split(df,groups=df.event)):
        assert not set(df.event.iloc[tr]) & set(df.event.iloc[te])
        for event in sorted(df.event.iloc[te].unique()): foldmap.append({'event':int(event),'fold':fold})
        started=time.time()
        for name,features in {'constant':[],**FEATURES}.items():
            if not features:
                pred=np.ones(len(te)); prob=np.zeros(len(te))
            else:
                reg=lgb.LGBMRegressor(objective='l1',**PARAMS).fit(df.iloc[tr][features],y[tr])
                clf=lgb.LGBMClassifier(is_unbalance=True,**PARAMS).fit(df.iloc[tr][features],truth[tr])
                pred=reg.predict(df.iloc[te][features]); prob=clf.predict_proba(df.iloc[te][features])[:,1]
                if name=='+rain+warning':
                    gain=reg.booster_.feature_importance('gain')
                    importance.extend({'fold':fold,'feature':f,'gain':float(g/gain.sum())} for f,g in zip(features,gain))
            classified=prob>=.5
            test=df.iloc[te]
            p=test[['detector_id','interval_start','event','warning_max','rain_mid_1h_mm']].copy()
            p['fold']=fold;p['model']=name;p['ratio']=y[te];p['pred']=pred;p['prob']=prob
            preds.append(p)
            for subset,mask in {'all':np.ones(len(te),bool),'wet':((test.rain_mid_1h_mm>0)|(test.warning_max>0)).to_numpy(),
                                'severe':(test.warning_max>=2).to_numpy()}.items():
                s=pd.DataFrame({'event':test.event.to_numpy()[mask], 'ae':np.abs(y[te][mask]-pred[mask]),
                  'tp':truth[te][mask]&classified[mask], 'fp':~truth[te][mask]&classified[mask],
                  'fn':truth[te][mask]&~classified[mask], 'positive':truth[te][mask]})
                for event,g in s.groupby('event'):
                    allstats.append({'fold':fold,'event':int(event),'model':name,'subset':subset,'n':len(g),
                      **g[['ae','tp','fp','fn','positive']].sum().to_dict()})
        log(f'{threshold} RQ2 fold {fold+1}/{folds}: {len(tr):,} train / {len(te):,} test, {time.time()-started:.0f}s')
        pd.DataFrame(allstats).to_csv(dest/'rq2_event_metrics.csv',index=False)
    stats=pd.DataFrame(allstats); summary=[]; rng=np.random.default_rng(SEED)
    predictions=pd.concat(preds,ignore_index=True)
    predictions.to_parquet(dest/'rq2_oof.parquet',index=False)
    for (name,subset),g in stats.groupby(['model','subset'],sort=False):
        row={'model':name,'subset':subset,**aggregate_stats(g),'events':len(g)}
        boots=[aggregate_stats(g.iloc[rng.integers(0,len(g),len(g))]) for _ in range(1000)]
        for metric in ['mae','f1']:
            row[metric+'_lo'],row[metric+'_hi']=np.quantile([b[metric] for b in boots],[.025,.975])
        pp=predictions[predictions.model==name]
        if subset=='wet': pp=pp[(pp.rain_mid_1h_mm>0)|(pp.warning_max>0)]
        if subset=='severe': pp=pp[pp.warning_max>=2]
        row['average_precision']=average_precision_score(pp.ratio<.7,pp.prob) if (pp.ratio<.7).any() else np.nan
        summary.append(row)
    pd.DataFrame(summary).to_csv(dest/'rq2_summary.csv',index=False)
    pd.DataFrame(foldmap).to_csv(dest/'rq2_event_folds.csv',index=False)
    pd.DataFrame(importance).to_csv(dest/'rq2_importance.csv',index=False)
    # Paired event bootstrap, all feature sets evaluated on identical rows.
    differences=[]
    for subset in ('wet','severe'):
        for comparison in ('time','time+road'):
            a=stats[(stats.model==comparison)&(stats.subset==subset)].set_index('event').sort_index()
            b=stats[(stats.model=='+rain+warning')&(stats.subset==subset)].set_index('event').sort_index()
            assert a.index.equals(b.index) and (a.n==b.n).all()
            values=[]
            for _ in range(1000):
                idx=rng.integers(0,len(a),len(a)); aa=aggregate_stats(a.iloc[idx]);bb=aggregate_stats(b.iloc[idx])
                values.append([aa['mae']-bb['mae'],bb['f1']-aa['f1']])
            low,high=np.quantile(values,[.025,.975],axis=0)
            aa=aggregate_stats(a); bb=aggregate_stats(b)
            differences.append({'subset':subset,'reference':comparison,'mae_reduction':aa['mae']-bb['mae'],
              'mae_lo':low[0],'mae_hi':high[0],'f1_gain':bb['f1']-aa['f1'],'f1_lo':low[1],'f1_hi':high[1]})
    pd.DataFrame(differences).to_csv(dest/'rq2_paired_differences.csv',index=False)
    log(f'{threshold} RQ2 complete')


def main():
    p=argparse.ArgumentParser();p.add_argument('--stage',choices=['prepare','rq1','rq2','all'],default='all')
    p.add_argument('--threshold',nargs='+',type=int,choices=[80,50],default=[80,50]);args=p.parse_args()
    if args.stage in ('prepare','all'): prepare()
    for threshold in args.threshold:
        if args.stage in ('rq1','all'): rq1(threshold)
        if args.stage in ('rq2','all'): rq2(threshold)


if __name__=='__main__': main()

