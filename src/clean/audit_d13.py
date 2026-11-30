"""Read-only D13 reproduction and date-grouped masking validation for TDS90036.

Run .venv/bin/python -m src.clean.audit_d13. Never rebuilds L2/L3.
The experiment masks observed Slow Lanes of complete blocks and learns ratios
only from other dates in the same source month. It assesses reconstruction, not
prospective forecasting or proof about the genuinely missing lane.
"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile

import duckdb
import numpy as np
import pandas as pd

from src.config import INTERIM_DIR

MONTHS=['202405','202507','202508']
METRICS=['speed','volume','occupancy','sd']
OUT=INTERIM_DIR/'checks'


def blocks(con):
    frames=[]
    for month in MONTHS:
        path=INTERIM_DIR/'l1/s1'/f'{month}.parquet'
        con.read_parquet(str(path)).create_view('raw',replace=True)
        frame=con.sql(f'''WITH t AS (
          SELECT cast(date AS DATE)+(period_from IN ('00:00:00','00:00:30'))::INTEGER
            +cast(period_from AS TIME) AS time,lane_id,cast(speed AS DOUBLE) AS speed,
            cast(volume AS DOUBLE) AS volume,
            CASE WHEN occupancy='-1' AND volume='0' THEN 0 ELSE cast(occupancy AS DOUBLE) END AS occupancy,
            occupancy='-1' AND volume='0' AS d21_repaired,
            cast(sd AS DOUBLE) AS sd,valid='Y' AS valid FROM raw WHERE detector_id='TDS90036')
          SELECT '{month}' AS source_month,time,count(*) AS n_lanes,
            count(DISTINCT lane_id) AS n_unique_lanes,
            string_agg(lane_id,'|' ORDER BY lane_id) AS lanes,
            count(*) FILTER(WHERE lane_id<>'Slow Lane') AS n_other,
            count(*) FILTER(WHERE lane_id<>'Slow Lane' AND volume=0) AS n_other_zero_volume,
            count(*) FILTER(WHERE lane_id<>'Slow Lane' AND volume<2) AS n_other_volume_lt2,
            count(*) FILTER(WHERE d21_repaired) AS n_d21_repaired,
            avg(speed) FILTER(WHERE lane_id<>'Slow Lane') AS speed_o,
            sum(volume) FILTER(WHERE lane_id<>'Slow Lane') AS volume_o,
            sum(occupancy) FILTER(WHERE lane_id<>'Slow Lane') AS occupancy_o,
            avg(sd) FILTER(WHERE lane_id<>'Slow Lane') AS sd_o,
            sum(speed*volume) FILTER(WHERE lane_id<>'Slow Lane') AS spvol_o,
            bool_and(valid) FILTER(WHERE lane_id<>'Slow Lane') AS valid_o,
            max(speed) FILTER(WHERE lane_id='Slow Lane') AS speed_s,
            max(volume) FILTER(WHERE lane_id='Slow Lane') AS volume_s,
            max(occupancy) FILTER(WHERE lane_id='Slow Lane') AS occupancy_s,
            max(sd) FILTER(WHERE lane_id='Slow Lane') AS sd_s,
            bool_and(valid) FILTER(WHERE lane_id='Slow Lane') AS valid_s
          FROM t GROUP BY time ORDER BY time''').df()
        if not ((frame.n_other==3)&(frame.n_lanes==frame.n_unique_lanes)&frame.n_lanes.isin([3,4])).all():
            raise ValueError('Unexpected TDS90036 lane structure')
        allowed={'Fast Lane|Middle Lane 1|Middle Lane 2','Fast Lane|Middle Lane 1|Middle Lane 2|Slow Lane'}
        if not set(frame.lanes)<=allowed:
            raise ValueError('Unexpected TDS90036 lane labels')
        frames.append(frame)
    df=pd.concat(frames,ignore_index=True)
    df['hour']=df.time.dt.hour;df['date']=df.time.dt.date.astype(str)
    return df


def ratios(train):
    records=[]
    for (month,hour),g in train.groupby(['source_month','hour']):
        record=dict(source_month=month,hour=int(hour),n_train=len(g),n_train_dates=g.date.nunique(),
                    n_invalid_other=int((~g.valid_o).sum()),n_invalid_slow=int((~g.valid_s).sum()),
                    n_speed_ratio_zero_slow_volume=int(((g.speed_o>0)&(g.volume_s==0)).sum()),
                    n_speed_ratio_other_zero_volume=int(((g.speed_o>0)&(g.n_other_zero_volume>0)).sum()),
                    n_sd_ratio_slow_lt_two_vehicles=int(((g.sd_o>0)&(g.volume_s<2)).sum()))
        for name in METRICS:
            other,slow=g[name+'_o'],g[name+'_s']
            if name in ['volume','occupancy']:
                record['r_'+name]=slow.sum()/other.sum() if other.sum()>0 else np.nan
            else:
                record['r_'+name]=(slow[other>0]/other[other>0]).median()
            record['baseline_'+name]=slow.median()
            record['n_ratio_'+name]=int((other>0).sum())
            if name in ['speed','sd']:
                observed_ratios=slow[other>0]/other[other>0]
                record['ratio_p10_'+name]=observed_ratios.quantile(.1)
                record['ratio_p90_'+name]=observed_ratios.quantile(.9)
        records.append(record)
    return pd.DataFrame(records)


def predict(test,params,method):
    merged=test.merge(params,on=['source_month','hour'],how='left',validate='many_to_one')
    out={}
    for name in METRICS:
        if method=='d13':out[name]=merged[name+'_o'].to_numpy()*merged['r_'+name].to_numpy()
        elif method=='hour_median':out[name]=merged['baseline_'+name].to_numpy()
        elif method=='other_lane_mean':out[name]=merged[name+'_o'].to_numpy()/(3 if name in ['volume','occupancy'] else 1)
        elif method=='zero':out[name]=np.zeros(len(merged))
        else:raise ValueError(method)
    return merged,out


def metric_values(truth,pred):
    good=np.isfinite(truth)&np.isfinite(pred)
    error=pred[good]-truth[good]
    return dict(n=int(good.sum()),n_unavailable=int((~good).sum()),
                mae=float(np.mean(np.abs(error))) if len(error)else None,
                rmse=float(np.sqrt(np.mean(error**2)))if len(error)else None,
                bias=float(np.mean(error))if len(error)else None,
                p90_abs=float(np.quantile(np.abs(error),.9))if len(error)else None)


def audit():
    OUT.mkdir(parents=True,exist_ok=True)
    con=duckdb.connect();con.execute('SET threads=1');con.execute("SET memory_limit='700MB'")
    with tempfile.TemporaryDirectory(prefix='hk-audit-d13-')as tmp:
        con.execute("SET temp_directory='"+tmp+"'")
        df=blocks(con)
        full=df[df.n_lanes==4].copy();missing=df[df.n_lanes==3].copy()
        params=ratios(full);params.to_csv(OUT/'audit_d13_hour_training.csv',index=False)
        expected,pred=predict(missing,params,'d13')
        l2s=[]
        for month in MONTHS:
            p=INTERIM_DIR/'l2/s1'/f'{month}.parquet'
            q=con.execute("SELECT time,speed,volume,occupancy,sd,valid,l2_rule FROM read_parquet(?) WHERE detector_id='TDS90036' AND lane_id='Slow Lane' AND contains(coalesce(l2_rule,''),'D13')",[str(p)]).df()
            q['source_month']=month;l2s.append(q)
        actual=pd.concat(l2s,ignore_index=True)
        check=expected[['source_month','time','valid_o']].copy()
        for name in METRICS:check['expected_'+name]=pred[name]
        check=check.merge(actual,on=['source_month','time'],how='outer',indicator=True,validate='one_to_one')
        if not (check['_merge']=='both').all():raise ValueError('D13 estimated key mismatch')
        errors={name:float(np.max(np.abs(check['expected_'+name]-check[name])))for name in METRICS}
        valid_mismatch=int((check.valid!=check.valid_o).sum())
        if max(errors.values())>1e-9 or valid_mismatch:
            print('REPRODUCTION ERRORS',errors,'valid',valid_mismatch,flush=True)
            print(check.head().to_string(),flush=True)
            raise ValueError('D13 reproduction mismatch')
        for name in METRICS:check['difference_'+name]=check[name]-check['expected_'+name]
        check.to_csv(OUT/'audit_d13_reproduction.csv',index=False)
        date_scope=check[['source_month','time']].copy()
        midnight=(date_scope.time.dt.hour==0)&(date_scope.time.dt.minute==0)&date_scope.time.dt.second.isin([0,30])
        date_scope['derived_original_date']=(date_scope.time-pd.to_timedelta(midnight.astype(int),unit='D')).dt.date.astype(str)
        date_scope['corrected_date']=date_scope.time.dt.date.astype(str)
        date_scope.groupby(['source_month','derived_original_date','corrected_date']).size().reset_index(name='n_blocks').to_csv(OUT/'audit_d13_date_scope.csv',index=False)

        # Deterministic 5-fold date groups within each source month; no same-date
        # training example appears in its own validation fold.
        full['fold']=-1
        for month,g in full.groupby('source_month'):
            dates=sorted(g.date.unique());mapping={d:i%5 for i,d in enumerate(dates)}
            full.loc[g.index,'fold']=g.date.map(mapping)
        folds=[];predictions=[]
        for fold in range(5):
            train=full[full.fold!=fold];test=full[full.fold==fold]
            if set(zip(train.source_month,train.date))&set(zip(test.source_month,test.date)):
                raise ValueError('Date group leakage')
            p=ratios(train);folds.append(p.assign(fold=fold))
            for method in ['d13','hour_median','other_lane_mean','zero']:
                m,values=predict(test,p,method)
                out=m[['source_month','time','hour','date','fold','valid_o','valid_s','volume_s','spvol_o','volume_o','occupancy_o']].copy()
                out['method']=method
                for name in METRICS:
                    out['true_'+name]=m[name+'_s'].to_numpy();out['pred_'+name]=values[name]
                predictions.append(out)
        pd.concat(folds,ignore_index=True).to_csv(OUT/'audit_d13_fold_training.csv',index=False)
        validation=pd.concat(predictions,ignore_index=True)
        results=[]
        for (month,method),g in validation.groupby(['source_month','method']):
            subsets={'all_complete_blocks':np.ones(len(g),dtype=bool),
                     'online_all_blocks':g.valid_o.to_numpy()&g.valid_s.to_numpy(),
                     'online_with_slow_vehicles':g.valid_o.to_numpy()&g.valid_s.to_numpy()&(g.volume_s.to_numpy()>0),
                     'online_with_slow_and_other_vehicles':g.valid_o.to_numpy()&g.valid_s.to_numpy()&(g.volume_s.to_numpy()>0)&(g.volume_o.to_numpy()>0)}
            for subset,mask in subsets.items():
                for name in METRICS:
                    if method=='zero'and name=='speed':continue
                    selected=mask.copy()
                    if name=='sd'and subset in ['online_with_slow_vehicles','online_with_slow_and_other_vehicles']:selected&=g.volume_s.to_numpy()>=2
                    scores=metric_values(g['true_'+name].to_numpy()[selected],g['pred_'+name].to_numpy()[selected])
                    results.append(dict(month=month,method=method,subset=subset,field=name,**scores))
            # Detector-level speed and total volume consequences, excluding empty
            # traffic: observed other-lane weighted speed is known in every fold.
            actual_volume=g.volume_o.to_numpy()+g.true_volume.to_numpy()
            true_speed=np.divide(g.spvol_o.to_numpy()+g.true_speed.to_numpy()*g.true_volume.to_numpy(),actual_volume,
                                 out=np.full(len(g),np.nan),where=actual_volume>0)
            estimated_volume=g.volume_o.to_numpy()+g.pred_volume.to_numpy()
            est_speed=np.divide(g.spvol_o.to_numpy()+g.pred_speed.to_numpy()*g.pred_volume.to_numpy(),estimated_volume,
                                out=np.full(len(g),np.nan),where=estimated_volume>0)
            if method=='zero':
                # This is omitting the masked lane altogether, not imputing a
                # zero speed into a positive-volume lane.
                est_speed=np.divide(g.spvol_o.to_numpy(),g.volume_o.to_numpy(),out=np.full(len(g),np.nan),where=g.volume_o.to_numpy()>0)
            true_occ=(g.occupancy_o.to_numpy()+g.true_occupancy.to_numpy())/4
            est_occ=(g.occupancy_o.to_numpy()+g.pred_occupancy.to_numpy())/4
            if method=='zero':est_occ=g.occupancy_o.to_numpy()/3
            for subset in ['online_all_blocks','online_with_slow_vehicles','online_with_slow_and_other_vehicles']:
                mask=subsets[subset]
                for field,truth,estimate in [('detector_speed',true_speed,est_speed),('detector_total_volume',actual_volume,estimated_volume),('detector_mean_occupancy',true_occ,est_occ)]:
                    results.append(dict(month=month,method=method,subset=subset,field=field,**metric_values(truth[mask],estimate[mask])))
        pd.DataFrame(results).to_csv(OUT/'audit_d13_validation.csv',index=False)
        # Forecast validity is not inferred from imputation success: compare the
        # existing all-other-lanes-online proxy to the actually observed Slow flag.
        validity=full.groupby(['source_month','valid_o','valid_s']).size().reset_index(name='n')
        validity.to_csv(OUT/'audit_d13_validity.csv',index=False)
        state=df.groupby(['source_month','n_lanes']).agg(n=('time','size'),n_dates=('date','nunique')).reset_index()
        state.to_csv(OUT/'audit_d13_blocks.csv',index=False)
        summary=dict(complete_blocks=len(full),missing_blocks=len(missing),missing_dates=missing.date.nunique(),
           original_date_count=int(date_scope.derived_original_date.nunique()),
           source_month_missing=missing.groupby('source_month').size().to_dict(),max_reproduction_abs_error=errors,
           valid_reproduction_mismatches=valid_mismatch,
           actual_estimate_bounds={name:dict(min=float(check[name].min()),max=float(check[name].max()))for name in METRICS},
           validity_mismatch_complete=int((full.valid_o!=full.valid_s).sum()),
           complete_online_slow_positive_other_zero=int((full.valid_o&full.valid_s&(full.volume_s>0)&(full.volume_o==0)).sum()),
           prerequisite_d21_repairs=int(df.n_d21_repaired.sum()),
           training_contamination=dict(invalid_other_blocks=int((~full.valid_o).sum()),
               invalid_slow_blocks=int((~full.valid_s).sum()),
               speed_ratio_zero_slow_volume_blocks=int(((full.speed_o>0)&(full.volume_s==0)).sum()),
               speed_ratio_other_zero_volume_blocks=int(((full.speed_o>0)&(full.n_other_zero_volume>0)).sum()),
               sd_ratio_slow_lt_two_vehicles_blocks=int(((full.sd_o>0)&(full.volume_s<2)).sum())),
           warning='Masked complete blocks are not ground truth for genuinely missing blocks. Date grouping prevents same-day fitting, but uses other past/future dates and is not prospective forecasting.')
        (OUT/'audit_d13_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
        print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
        con.close()


if __name__=='__main__':audit()
