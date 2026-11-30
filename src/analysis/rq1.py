"""Unified current RQ1 metrics, using the prepared L3v3 analysis sample.

Run: python rq1.py
Input preparation (if needed): python -m src.analysis.l3v3 --stage prepare

The input parquet already contains quality filtering and the detector/month/
day-type/quarter-slot dry baseline. This script computes all three metrics
directly, without reading previously computed detector scores.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy.stats import linregress

ROOT = Path(__file__).resolve().parent
MIN_SLOTS = 20
RAIN_THRESHOLD = 10
METRICS = ['s_warn', 's_rain', 's_warn_adj_rain']


def calculate(sample: pd.DataFrame, database: Path):
    """Return detector metrics, unique hourly exposures, and regression metadata.

    s_warn = median(ratio | warning_max >= 2) - 1
    s_rain = median(ratio | rain_mid_1h_mm >= 10) - 1
    s_warn_adj_rain = s_warn - beta * (exposure - mean exposure)

    Exposure is mean district rainfall during Red/Black warning samples,
    deduplicated by detector and original hourly rainfall observation interval.
    It is NOT restricted to rainfall >= 10. Each base metric needs 20 slots.
    beta is an across-detector OLS slope, not a causal rainfall effect.
    """
    if sample.duplicated(['detector_id', 'interval_start']).any():
        raise ValueError('Duplicate detector/time keys in analysis sample')
    det = sample.sort_values('interval_start').groupby('detector_id').agg(
        road=('road_name', 'last'), district=('district', 'last'),
        latitude=('latitude', 'last'), longitude=('longitude', 'last'))
    for name, mask in [('warn', sample.warning_max >= 2),
                       ('rain', sample.rain_mid_1h_mm >= RAIN_THRESHOLD)]:
        groups = sample[mask].groupby('detector_id')
        det[f'n_{name}'] = groups.size().reindex(det.index, fill_value=0)
        det[f'events_{name}'] = groups.event.nunique().reindex(det.index, fill_value=0)
        det[f's_{name}'] = (groups.ratio.median() - 1).where(groups.size() >= MIN_SLOTS)

    selected = sample.loc[sample.warning_max >= 2,
                          ['detector_id', 'interval_start', 'study_month', 'rain_mid_1h_mm']]
    with duckdb.connect(str(database), read_only=True) as con:
        con.register('selected', selected)
        rain = con.sql('''select s.*, t.rain_period_from, t.rain_period_to,
            t.district, t.rain_low_1h_mm, t.rain_high_1h_mm,
            t.rain_mid_1h_mm db_rain, t.warning_max, t.study_month db_month
            from selected s left join traffic_base t using(detector_id, interval_start)
        ''').df()
    if (len(rain) != len(selected)
            or not np.allclose(rain.rain_mid_1h_mm, rain.db_rain, equal_nan=True)
            or not (rain.study_month == rain.db_month).all()
            or not (rain.warning_max >= 2).all()):
        raise ValueError('Prepared sample does not match the source database')
    valid = (np.isfinite(rain.db_rain) & (rain.db_rain >= 0)
             & ((rain.rain_period_to - rain.rain_period_from) == pd.Timedelta(hours=1))
             & (rain.rain_low_1h_mm <= rain.db_rain)
             & (rain.db_rain <= rain.rain_high_1h_mm))
    if not np.allclose(rain.loc[valid, 'db_rain'],
                       (rain.loc[valid, 'rain_low_1h_mm'] + rain.loc[valid, 'rain_high_1h_mm']) / 2):
        raise ValueError('Rainfall values are not interval midpoints')
    keys = ['detector_id', 'rain_period_from', 'rain_period_to']
    conflicts = rain[valid].groupby(keys)[['db_rain', 'district', 'study_month']].nunique()
    if (conflicts > 1).any().any():
        raise ValueError('Conflicting values for the same hourly observation')
    hours = rain[valid].drop_duplicates(keys).copy()
    exposure = hours.groupby('detector_id').agg(
        exposure_mean_hourly_rain=('db_rain', 'mean'), n_unique_hours=('db_rain', 'size'))
    det = det.join(exposure)
    fit = det.dropna(subset=['s_warn', 'exposure_mean_hourly_rain'])
    det['s_warn_adj_rain'] = np.nan
    summary = {'analysis_rows': len(sample), 'fit_detectors': len(fit),
               'invalid_rain_slots': int((~valid).sum()),
               'exposure_definition': 'Mean hourly district rainfall under Red/Black; deduplicated by detector/hour interval',
               'slope': None, 'intercept': None, 'exposure_mean': None}
    if len(fit) >= MIN_SLOTS and fit.exposure_mean_hourly_rain.nunique() > 1:
        e = fit.exposure_mean_hourly_rain
        reg = linregress(e, fit.s_warn)
        det['s_warn_adj_rain'] = det.s_warn - reg.slope * (det.exposure_mean_hourly_rain - e.mean())
        summary.update(slope=float(reg.slope), intercept=float(reg.intercept),
                       exposure_mean=float(e.mean()), r_squared=float(reg.rvalue ** 2))
    else:
        summary['adjustment_unavailable'] = 'Need >=20 eligible detectors and varying exposure'
    return det, hours, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=ROOT / 'report/l3v3_15min/50/rq1_input.parquet')
    parser.add_argument('--database', type=Path, default=ROOT / 'data/l3v3_15min/hk_15min/data.duckdb')
    parser.add_argument('--output', type=Path, default=ROOT / 'report/rq1_unified')
    args = parser.parse_args()
    det, hours, summary = calculate(pd.read_parquet(args.input), args.database)
    args.output.mkdir(parents=True, exist_ok=True)
    det.sort_values('s_warn').to_csv(args.output / 'rq1_detectors.csv')
    hours.to_csv(args.output / 'deduplicated_hourly_observations.csv', index=False)
    for metric in METRICS:
        ranking = det.dropna(subset=[metric]).reset_index().sort_values([metric, 'detector_id'])
        ranking.insert(0, 'rank', range(1, len(ranking) + 1))
        ranking.to_csv(args.output / f'ranking_{metric}.csv', index=False)
    summary.update(input=str(args.input.resolve()), database=str(args.database.resolve()))
    (args.output / 'summary.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    print(f'RQ1 complete: {args.output}')


if __name__ == '__main__':
    main()
