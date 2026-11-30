"""Forecast: the congestion level of each detector H minutes ahead during rain events, against
simple baselines, using only what is known at the time of the forecast.

    python -m src.analysis.forecast            # H = 30
    python -m src.analysis.forecast 60         # H = 60
    python -m src.analysis.forecast 30 lc      # also the learning curve (25 % / 50 % of events)
    python -m src.analysis.forecast 30 roads   # per detector / road, from the saved predictions
    python -m src.analysis.forecast stable     # roads where the model wins at 30 and 60 min
    python -m src.analysis.forecast 30 features   # feature enhancement: FEATURE_EXPERIMENTS
    python -m src.analysis.forecast 15 model      # value + confidence forecast (FINAL), CV without Aug
    python -m src.analysis.forecast 30 validate   # train before 2025-08, forecast 2025-08 (development)
    python -m src.analysis.forecast 30 final      # THE final test: train to 2025-08, forecast 2025-09..10, once

Timing. A forecast is made at T, the end of the last observed 15-min slot s; the target is the
slot starting at s + H (H = 30: the slot from T + 15 to T + 30). Known at T:
    traffic    slots s, s - 15, s - 30, s - 45 of the same detector; interpolated slots (P6) are
               treated as missing, because their value uses the slot after them
    neighbours slot s of the NEIGHBOURS nearest detectors, of the detector's district and of
               the whole territory (observed slots only)
    rain       S3 district rain of the hours ending at or before s (an hour ending HH:45 is
               published in the bulletin at HH+1:00, i.e. at s + 15 = T at the earliest)
    warning    the rainstorm warning level in force during slot s and minutes since the episode began
    nowcast    S7 gridded rainfall forecast of the latest issue at least S7_LAG minutes before T,
               for the half-hour window holding the target slot's midpoint, at the detector's
               nearest grid point and the maximum within S7_RADIUS_KM; the next window
    time/road  the target slot's time of day, day type, holiday; detector position, lanes,
               dry-weather speed and occupancy (P10 baseline)

Target: level of the speed ratio in the target slot: 0 normal (>= SLOW), 1 slow (CONGESTED to
SLOW), 2 congested (< CONGESTED). Data: target slots on event days as in RQ2 (a warning or
district rain >= RAIN_HEAVY somewhere; consecutive days form one event), TC signal < 8, not
interpolated. Cross-validation: GroupKFold by event (a storm is never in train and test).

Baselines (must be beaten):
    normal       always level 0 (the detector's dry-weather profile)
    persistence  level of the last observed slot (s, else the latest of s - 15 .. s - 45)
    recent_mean  level of the mean speed ratio over the observed slots among s - 45 .. s
    (no observed slot in s - 45 .. s: level 0)
Models: LightGBM multiclass, feature groups added one at a time. Decision rule: the level with
the highest weighted probability; the weights of `slow` and `congested` are chosen on
VAL_SHARE of the training events (model fitted on the rest), then the model is refitted on all
training events. `[argmax]`: the full model with unweighted probabilities. Blend: alpha x the
full model's probabilities + (1 - alpha) x the weather-only model's (better when the level
changes), alpha in ALPHAS chosen with the level weights on the same validation events.
Scores per subset of target slots: all; wet (rain in the district or a warning at the target);
severe (Red / Black at the target); change (the level at the target differs from the level at
s, s observed): accuracy, macro F1, per-level precision / recall / F1, confusion matrix, and
for models the average precision of `congested`.

Output: report/results/forecast_h<H>.json; out-of-fold predictions of the baselines and the
full model in data/interim/forecast/oof_h<H>.parquet.
"""

from __future__ import annotations

import itertools
import os
import sys
import time as clock

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import (average_precision_score, confusion_matrix, f1_score,
                             precision_recall_fscore_support)
from sklearn.model_selection import GroupKFold

from src.analysis.common import con_l3, save_json
from src.clean.l2_s1 import L2_DIR
from src.config import INTERIM_DIR
from src.l3 import L3_DIR, TC_MAX

OUT_DIR = INTERIM_DIR / "forecast"
RAIN_HEAVY = 10
SLOW = 0.85
CONGESTED = 0.7
LEVELS = ["normal", "slow", "congested"]
SLOT = 15
FOLDS = 5
SEED = 5001
NEIGHBOURS = 5
S7_RADIUS_KM = 3   # S7 grid points (about 2 km apart) within this distance of a detector
S7_LAG = 10        # minutes between an S7 issue time and its first use
VAL_SHARE = 0.2
WEIGHTS = (1, 1.5, 2, 3, 4, 6, 8)
LC_FRACTIONS = (0.25, 0.5)

TIME = ["slot_of_day", "day_type", "holiday"]
ROAD = ["latitude", "longitude", "base_speed", "base_occupancy", "n_lanes", "direction", "rain_district"]
TRAFFIC = ["ratio_0", "ratio_1", "ratio_2", "ratio_3", "flow_ratio_0", "flow_ratio_1",
           "occupancy_0", "ratio_mean", "ratio_trend", "slots_seen"]
NEIGHBOUR = ["nb_ratio_mean_0", "nb_ratio_min_0", "dist_ratio_mean_0", "dist_cong_share_0",
             "terr_ratio_mean_0", "terr_cong_share_0"]
RAIN = ["rain_known", "rain_known_lag1", "rain_3h", "rain_max_known"]
WARN = ["warn_level_now", "warn_minutes_now"]
NOWCAST = ["s7_target", "s7_target_area", "s7_next", "s7_lead"]
# Feature enhancement (`features` mode): groups added to the round-3 full set one at a time.
HISTORY = ["ratio_4", "ratio_5", "ratio_6", "ratio_7", "ratio_std_1h", "ratio_min_1h", "speed_0",
           "occupancy_1", "occupancy_trend", "flow_trend", "ratio_yday"]
SAME_ROAD = ["road_ratio_mean_0", "road_ratio_min_0", "road_ratio_trend", "road_n_0"]
NOWCAST2 = ["s7_now", "s7_sum_2h", "s7_trend", "s7_past_1h", "s7_terr_max"]
WARN2 = ["warn_change_30m", "warn_max_2h"]
# Engineered features (batch E), from common practice in traffic-speed forecasting:
# 5-min recent speeds, last week, incidents on the road, road type, longer rain history,
# cyclic time, rain x peak / busy-road interactions, and (in-fold) the detector's rain sensitivity.
ENGINEERED = ["ratio5_0", "ratio5_1", "ratio5_2", "ratio5_trend", "ratio_lastweek",
              "incidents_road", "accidents_road", "road_type", "rain_24h", "s7_wet_minutes_3h",
              "tod_sin", "tod_cos", "is_peak", "rain_x_peak", "rain_x_occ"]
SENSITIVITY = ["det_rain_sensitivity"]   # computed per fold from the training events only
SENSITIVITY_PRIOR = 50                   # shrinkage (slots) towards 0 for detectors with few wet slots
# Group F, from traffic-flow knowledge and common practice (added without ablation, 2026-11-23):
# F1 upstream / downstream on the same road along the travel direction (congestion travels
#    upstream: kinematic-wave theory); F2 recurrent-congestion prior and normal spread of the
#    detector at that time (historical + live); F3 data completeness of the last slot;
# F4 occupancy relative to normal (fundamental diagram); F5 5-min smoothing and acceleration.
UPDOWN_KM = 3
HIGH_CONFIDENCE = ["up_ratio_0", "down_ratio_0", "down_ratio_1", "down_trend", "up_km", "down_km",
                   "slow_prior", "dry_spread", "coverage_0", "occ_ratio_0", "ratio5_ewm", "ratio5_accel"]
# Group G1 (2026-11-24), capacity gap in rain: heavy rain lowers road capacity by about 10-15 %
# (rain capacity adjustment factors, roughly as in the Highway Capacity Manual), so what decides a
# breakdown is how close the current flow is to the capacity left in the forecast rain.
# cap_flow: the detector's 95 % dry flow, crit_occ: its median occupancy at >= 90 % of cap_flow
# (top of the fundamental diagram), both from dry slots of the months before VAL_MONTHS only.
CAP_QUANTILE = 0.95
CAP_FACTORS = ((6.4, 0.86), (2.5, 0.93), (0.0, 0.98))  # (S7 rain above, mm/h) -> capacity factor
CAPACITY = ["vc_0", "vc_rain", "occ_crit_0"]
CATEGORICAL = ["day_type", "direction", "rain_district", "road_type"]
FEATURE_SETS = {
    "time+road+rain+warning": TIME + ROAD + RAIN + WARN,
    "time+road+rain+warning+nowcast": TIME + ROAD + RAIN + WARN + NOWCAST,
    "+traffic": TIME + ROAD + TRAFFIC,
    "+traffic+neighbours": TIME + ROAD + TRAFFIC + NEIGHBOUR,
    "+traffic+neighbours+rain+warning": TIME + ROAD + TRAFFIC + NEIGHBOUR + RAIN + WARN,
    "+traffic+neighbours+rain+warning+nowcast": TIME + ROAD + TRAFFIC + NEIGHBOUR + RAIN + WARN + NOWCAST,
}
FULL = "+traffic+neighbours+rain+warning+nowcast"
WEATHER = "time+road+rain+warning+nowcast"
BLEND = "blend: full + weather-only"
ALPHAS = (0.0, 0.25, 0.5, 0.75, 1.0)  # weight of the full model's probabilities in the blend
_BASE = FEATURE_SETS[FULL]
# Round A-D (results: report/results/forecast_h30_features_abcd.json): A, B, C kept, D dropped.
_ABC = _BASE + HISTORY + SAME_ROAD + NOWCAST2
E_GROUPS = {
    "E1 5-min / last week": ["ratio5_0", "ratio5_1", "ratio5_2", "ratio5_trend", "ratio_lastweek"],
    "E2 incidents": ["incidents_road", "accidents_road"],
    "E3 road type / time / interactions": ["road_type", "tod_sin", "tod_cos", "is_peak", "rain_x_peak", "rain_x_occ"],
    "E4 rain history": ["rain_24h", "s7_wet_minutes_3h"],
    "E5 sensitivity": SENSITIVITY,
}
FEATURE_EXPERIMENTS = {
    "round 3 full": _BASE,
    "A+B+C": _ABC,
    **{f"+{name}": _ABC + feats for name, feats in E_GROUPS.items()},
    "+E all": _ABC + [f for feats in E_GROUPS.values() for f in feats],
}
LAST_EXPERIMENT = "+E all"
# Final hold-out: never used for feature or model selection (agreed 2026-11-23).
HOLDOUT_MONTH = "202508"
# Time-ordered split (agreed 2026-11-24, 14 wet-season months): train before VAL_MONTHS, validate on
# VAL_MONTHS (thresholds, development), final test on TEST_MONTHS once (trained on train + val).
VAL_MONTHS = ("202508",)
TEST_MONTHS = ("202509", "202510")
CONFIDENCE = (0.6, 0.7, 0.8, 0.9)  # thresholds on P(slow or congested) reported in `features` mode
LGB_PARAMS = dict(objective="multiclass", n_estimators=300, learning_rate=0.05, num_leaves=63,
                  min_child_samples=200, subsample=0.8, subsample_freq=1, colsample_bytree=0.8,
                  random_state=SEED, verbose=-1)


def level(ratio: pd.Series | np.ndarray) -> np.ndarray:
    r = np.asarray(ratio, dtype=float)
    return np.where(r >= SLOW, 0, np.where(r >= CONGESTED, 1, 2))


def _km(a: str, b: str) -> str:
    """Distance in km between two tables' latitude / longitude (equirectangular, fine at 3 km)."""
    return (f"111.2 * sqrt(({a}.latitude - {b}.latitude) ^ 2 + "
            f"(({a}.longitude - {b}.longitude) * cos(radians({a}.latitude))) ^ 2)")


def s7_points(con) -> None:
    """Table `near` (detector -> S7 grid points within S7_RADIUS_KM) and view `s7` (typed S7
    forecasts at those points), from the S7 L1 files (the typed L2 files are online-only on
    Drive). Extracted once into OUT_DIR / s7_points.parquet. Rows whose issue time, window
    end or rainfall do not parse (the corrupt rows audited in src.clean.l2_s7) are skipped."""
    path = OUT_DIR / "s7_points.parquet"
    con.sql("create or replace table det_xy as select distinct detector_id, latitude, longitude from t")
    l1 = INTERIM_DIR / "l1" / "s7" / "*.parquet"
    con.sql(f"create or replace view s7raw as select * from read_parquet('{l1}')")
    con.sql("""create or replace table grid as
        select distinct latitude as lat_s, longitude as lon_s, cast(latitude as double) as latitude,
               cast(longitude as double) as longitude
        from s7raw where updated = '202508050000'""")
    con.sql(f"""create or replace table near as
        select d.detector_id, g.lat_s, g.lon_s, {_km('d', 'g')} as km from det_xy d join grid g
        on abs(g.latitude - d.latitude) < 0.05 and abs(g.longitude - d.longitude) < 0.05
        where {_km('d', 'g')} <= {S7_RADIUS_KM}""")
    if con.sql("select count(distinct detector_id) from near").fetchall()[0][0] != \
            con.sql("select count(*) from det_xy").fetchall()[0][0]:
        raise ValueError("some detectors have no S7 grid point nearby")
    if not path.exists():
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        start = clock.time()
        con.sql(f"""copy (
            select distinct strptime(r.updated, '%Y%m%d%H%M') as issued_at,
                   strptime(r.ending, '%Y%m%d%H%M') as period_to, r.latitude as lat_s,
                   r.longitude as lon_s, cast(r.rainfall as double) as rainfall
            from s7raw r join (select distinct lat_s, lon_s from near) p
                 on r.latitude = p.lat_s and r.longitude = p.lon_s
            where length(r.updated) = 12 and length(r.ending) = 12
              and try_strptime(r.updated, '%Y%m%d%H%M') is not null
              and try_strptime(r.ending, '%Y%m%d%H%M') is not null
              and try_cast(r.rainfall as double) is not null) to '{path}' (format parquet)""")
        print(f"forecast: S7 points extracted in {clock.time() - start:.0f} s", flush=True)
    con.sql(f"create or replace view s7 as select * from read_parquet('{path}')")


def s7_features(con, horizon: int) -> None:
    """Table `s7f`: per detector and target slot of `g`, the S7 forecast of the latest issue at
    least S7_LAG minutes before the forecast time, for the half-hour window holding the target
    slot's midpoint (nearest grid point, and the maximum within S7_RADIUS_KM), the window after
    it (nearest point), and the lead time from issue to the target midpoint."""
    s7_points(con)
    con.sql("create or replace table issues as select distinct issued_at from s7")
    con.sql(f"""create or replace table tslot as
        select slot, slot - interval {horizon - SLOT + S7_LAG} minute as latest_issue,
               slot + interval 450 second as mid from (select distinct slot from g)""")
    con.sql("""create or replace table tsel as
        select t.slot, i.issued_at, epoch(t.mid - i.issued_at) / 60 as s7_lead,
               i.issued_at + to_minutes(30 * cast(ceil(epoch(t.mid - i.issued_at) / 1800) as int)) as period_to
        from tslot t asof join issues i on i.issued_at <= t.latest_issue""")
    con.sql("""create or replace table s7f as
        with w as (
            select n.detector_id, ts.slot, ts.s7_lead, n.km, a.rainfall as now, b.rainfall as nxt
            from tsel ts join s7 a on a.issued_at = ts.issued_at and a.period_to = ts.period_to
            join near n on n.lat_s = a.lat_s and n.lon_s = a.lon_s
            left join s7 b on b.issued_at = ts.issued_at and b.period_to = ts.period_to + interval 30 minute
                 and b.lat_s = a.lat_s and b.lon_s = a.lon_s)
        select detector_id, slot, any_value(s7_lead) as s7_lead, arg_min(now, km) as s7_target,
               max(now) as s7_target_area, arg_min(nxt, km) as s7_next
        from w group by detector_id, slot""")
    # Enhanced S7 features (NOWCAST2), all from the chosen issue or earlier ones, at the
    # detector's nearest grid point: the first window ("rain now"), the sum of the four windows,
    # the previous issue's forecast for the window holding the target midpoint (-> trend), the
    # mean first-window rain of the issues of the last hour (x 2: mm per hour, a radar proxy for
    # rain just observed) and the territory maximum for the target window.
    con.sql("""create or replace table nearest as select detector_id, lat_s, lon_s from near
               qualify row_number() over (partition by detector_id order by km, lat_s, lon_s) = 1""")
    con.sql("""create or replace table tsel2 as
        select ts.*, p.prev_issued,
               p.prev_issued + to_minutes(30 * cast(ceil(epoch(t.mid - p.prev_issued) / 1800) as int)) as prev_period_to
        from tsel ts join tslot t using (slot)
        join (select issued_at, lag(issued_at) over (order by issued_at) as prev_issued from issues) p
             using (issued_at)""")
    con.sql("""create or replace table s7x as
        select n.detector_id, ts.slot,
               max(s.rainfall) filter (where s.period_to = ts.issued_at + interval 30 minute) as s7_now,
               sum(s.rainfall) as s7_sum_2h
        from tsel2 ts cross join nearest n
        join s7 s on s.issued_at = ts.issued_at and s.lat_s = n.lat_s and s.lon_s = n.lon_s
        group by all""")
    con.sql("""create or replace table s7p as
        select n.detector_id, ts.slot, s.rainfall as s7_prev_target
        from tsel2 ts cross join nearest n
        join s7 s on s.issued_at = ts.prev_issued and s.period_to = ts.prev_period_to
             and s.lat_s = n.lat_s and s.lon_s = n.lon_s""")
    con.sql("""create or replace table s7o as
        select n.detector_id, ts.slot, 2 * avg(s.rainfall) as s7_past_1h
        from tsel ts join issues i on i.issued_at > ts.issued_at - interval 60 minute
             and i.issued_at <= ts.issued_at
        cross join nearest n
        join s7 s on s.issued_at = i.issued_at and s.period_to = i.issued_at + interval 30 minute
             and s.lat_s = n.lat_s and s.lon_s = n.lon_s
        group by all""")
    con.sql("""create or replace table s7w as
        select n.detector_id, ts.slot, 12 * count(*) filter (where s.rainfall >= 0.5) as s7_wet_minutes_3h
        from tsel ts join issues i on i.issued_at > ts.issued_at - interval 180 minute
             and i.issued_at <= ts.issued_at
        cross join nearest n
        join s7 s on s.issued_at = i.issued_at and s.period_to = i.issued_at + interval 30 minute
             and s.lat_s = n.lat_s and s.lon_s = n.lon_s
        group by all""")
    con.sql("""create or replace table s7t as
        select ts.slot, max(s.rainfall) as s7_terr_max
        from tsel ts join s7 s on s.issued_at = ts.issued_at and s.period_to = ts.period_to
        group by ts.slot""")


def data(horizon: int) -> pd.DataFrame:
    """One row per target slot with its features known at the forecast time."""
    if horizon % SLOT:
        raise ValueError(f"horizon must be a multiple of {SLOT} minutes: {horizon}")
    con = con_l3()
    days = con.sql(f"""select date from t where tc_signal < {TC_MAX}
                       group by date having max(warn_level) > 0 or max(rain_mid) >= {RAIN_HEAVY}
                       order by date""").df()
    days["event"] = (pd.to_datetime(days.date).diff() != pd.Timedelta(days=1)).cumsum()
    con.register("days", days)
    # District = rain_district (the 18 HKO names, D11): S2 `District` spells one district two ways
    # ("Central and Western" for 1 detector, "Central & Western" for 13).
    con.sql("""create table obs as select detector_id, slot, rain_district as district, ratio, flow_ratio, occupancy,
               speed, coverage, flow from t where not interpolated""")
    # G1: capacity and critical occupancy per detector (see CAPACITY).
    con.sql(f"""create table cap as
        with d as (select detector_id, flow, occupancy from t
                   where dry and not interpolated and strftime(slot, '%Y%m') < '{min(VAL_MONTHS)}'),
             q as (select detector_id, quantile_cont(flow, {CAP_QUANTILE}) as cap_flow from d group by 1)
        select q.detector_id, q.cap_flow,
               median(d.occupancy) filter (where d.flow >= 0.9 * q.cap_flow) as crit_occ
        from q join d using (detector_id) group by q.detector_id, q.cap_flow""")
    con.sql("""create table warn as
        select *, max(warn_level) over (order by slot range between interval 105 minute preceding
                                        and current row) as warn_max_2h
        from (select slot, any_value(warn_level) as warn_level, any_value(warn_minutes) as warn_minutes
              from t group by slot)""")
    # Same road (SAME_ROAD): the road name before " near " in the S2 site description, plus the
    # "...bound" word; the detector itself is left out of the mean.
    # F1: nearest detector upstream / downstream on the same road and bound within UPDOWN_KM,
    # along the S2 Rotation (bearing of travel; Easting / Northing in metres).
    con.sql(f"""create table det_geo as
        select d.detector_id, s.Easting as e, s.Northing as n, s.Rotation as rot,
               trim(split_part(any_value(t.road), ' near ', 1)) || ' | ' ||
               coalesce(regexp_extract(any_value(t.road), '- (\\w+bound)', 1), '') as road_key
        from (select distinct detector_id from t) d join t using (detector_id)
        join read_parquet('{L2_DIR / 's2' / 'detectors.parquet'}') s on s.AID_ID_Number = d.detector_id
        group by d.detector_id, s.Easting, s.Northing, s.Rotation""")
    con.sql(f"""create table updown as
        select a.detector_id, b.detector_id as nb,
               ((b.e - a.e) * sin(radians(a.rot)) + (b.n - a.n) * cos(radians(a.rot))) / 1000 as along_km
        from det_geo a join det_geo b on a.road_key = b.road_key and a.detector_id <> b.detector_id
        where sqrt((b.e - a.e) ^ 2 + (b.n - a.n) ^ 2) / 1000 <= {UPDOWN_KM}""")
    con.sql("""create table up1 as select detector_id, arg_max(nb, along_km) as up_id, -max(along_km) as up_km
               from updown where along_km < -0.05 group by detector_id""")
    con.sql("""create table down1 as select detector_id, arg_min(nb, along_km) as down_id, min(along_km) as down_km
               from updown where along_km > 0.05 group by detector_id""")
    # F2: share of slow (< SLOW) and spread of the speed ratio over the detector's dry slots of
    # the same day type and time of day (like the P10 baseline, from dry slots only).
    con.sql(f"""create table prior as
        select detector_id, day_type, slot_of_day, avg((ratio < {SLOW})::int) as slow_prior,
               quantile_cont(ratio, 0.75) - quantile_cont(ratio, 0.25) as dry_spread
        from t where dry and not interpolated group by all""")
    con.sql(r"""create table roadkey as
        select distinct detector_id, trim(split_part(road, ' near ', 1)) || ' | ' ||
               coalesce(regexp_extract(road, '- (\w+bound)', 1), '') as road_key from t""")
    con.sql("""create table roadf as select k.road_key, o.slot, sum(o.ratio) as s, count(*) as n,
               min(o.ratio) as mn from obs o join roadkey k using (detector_id) group by all""")
    # Batch E. 5-min speed ratios (L3 variant minutes=5; interpolated slots treated as missing).
    l3_5 = L3_DIR / "minutes=5.parquet"
    con.sql(f"""create table obs5 as select detector_id, slot, ratio from read_parquet('{l3_5}')
                where not interpolated""")
    # Road type from the S2 site description (the road name part).
    con.sql(r"""create table roadtype as
        select distinct detector_id,
               case when regexp_matches(lower(split_part(road, ' near ', 1)), 'tunnel') then 'tunnel'
                    when regexp_matches(lower(split_part(road, ' near ', 1)), 'flyover|bridge|viaduct') then 'elevated'
                    when regexp_matches(lower(split_part(road, ' near ', 1)), 'highway|corridor|bypass|expressway|hwy')
                         then 'expressway'
                    else 'road' end as road_type,
               lower(trim(split_part(road, ' near ', 1))) as road_lc from t""")
    # S13 incidents: one interval per incident and road, from its first message to the end of its
    # last status period; active at T if it started at or before T and was not over by T.
    con.sql(f"""create table inc as
        select incident_number, lower(trim(road)) as road_lc, any_value(cause) as cause,
               min(period_from) as start, max(period_to) as stop
        from read_parquet('{L2_DIR / 's13' / 'events_clean.parquet'}') group by incident_number, road_lc""")
    # Neighbours: the nearest detectors (any direction) by distance on the ground.
    con.sql("create table det as select distinct detector_id, latitude, longitude from t")
    con.sql(f"""create table nb as
        select a.detector_id, b.detector_id as nb_id from det a join det b on a.detector_id <> b.detector_id
        qualify row_number() over (partition by a.detector_id order by
            (a.latitude - b.latitude) ^ 2 + ((a.longitude - b.longitude) * cos(radians(a.latitude))) ^ 2)
            <= {NEIGHBOURS}""")
    con.sql("""create table nbf as select n.detector_id, o.slot, avg(o.ratio) as nb_ratio_mean,
               min(o.ratio) as nb_ratio_min from nb n join obs o on o.detector_id = n.nb_id group by all""")
    con.sql(f"""create table distf as select district, slot, avg(ratio) as dist_ratio_mean,
               avg((ratio < {CONGESTED})::int) as dist_cong_share from obs group by all""")
    con.sql(f"""create table terr as select slot, avg(ratio) as terr_ratio_mean,
               avg((ratio < {CONGESTED})::int) as terr_cong_share from obs group by slot""")
    # Rain per district and hour (hours run HH:45 -> HH:45, no gaps in L2), with the hour before,
    # the last three hours and the territory maximum.
    con.sql(f"""create table rain as
        select district, period_end, (low + high) / 2 as mid,
               lag((low + high) / 2) over w as mid_lag1,
               sum((low + high) / 2) over (w rows between 2 preceding and current row) as mid_3h,
               sum((low + high) / 2) over (w rows between 23 preceding and current row) as mid_24h,
               max(high) over (partition by period_end) as max_high
        from read_parquet('{L2_DIR / 's3' / 'rain.parquet'}')
        window w as (partition by district order by period_end)""")
    lags = "\n".join(
        f"left join obs o{k} on o{k}.detector_id = g.detector_id "
        f"and o{k}.slot = g.slot - interval {horizon + k * SLOT} minute" for k in range(8))
    con.sql(f"""create table g as
        select t.*, days.event, t.slot - interval {horizon} minute as s
        from t join days using (date) where tc_signal < {TC_MAX} and not interpolated""")
    s7_features(con, horizon)
    df = con.sql(f"""
        select g.detector_id, g.slot, g.date, g.event, g.road, g.rain_district as district, g.ratio, g.flow_ratio,
               g.rain_mid, g.warn_level, {', '.join('g.' + c for c in TIME + ROAD)},
               o0.ratio as ratio_0, o1.ratio as ratio_1, o2.ratio as ratio_2, o3.ratio as ratio_3,
               o0.flow_ratio as flow_ratio_0, o1.flow_ratio as flow_ratio_1, o0.occupancy as occupancy_0,
               nbf.nb_ratio_mean as nb_ratio_mean_0, nbf.nb_ratio_min as nb_ratio_min_0,
               distf.dist_ratio_mean as dist_ratio_mean_0, distf.dist_cong_share as dist_cong_share_0,
               terr.terr_ratio_mean as terr_ratio_mean_0, terr.terr_cong_share as terr_cong_share_0,
               w.warn_level as warn_level_now, w.warn_minutes as warn_minutes_now,
               r.period_end as rain_period_end, r.mid as rain_known, r.mid_lag1 as rain_known_lag1,
               r.mid_3h as rain_3h, r.max_high as rain_max_known,
               s7f.s7_target, s7f.s7_target_area, s7f.s7_next, s7f.s7_lead,
               {', '.join(f'o{k}.ratio as ratio_{k}' for k in range(4, 8))},
               o0.speed as speed_0, o1.occupancy as occupancy_1, y.ratio as ratio_yday,
               case when o0.ratio is null then rf0.s / rf0.n
                    else (rf0.s - o0.ratio) / nullif(rf0.n - 1, 0) end as road_ratio_mean_0,
               rf0.mn as road_ratio_min_0, rf0.n as road_n_0,
               rf0.s / rf0.n - rf2.s / rf2.n as road_ratio_trend,
               s7x.s7_now, s7x.s7_sum_2h, s7p.s7_prev_target, s7o.s7_past_1h, s7t.s7_terr_max,
               w.warn_level - w2.warn_level as warn_change_30m, w.warn_max_2h,
               {', '.join(f'f{k}.ratio as ratio5_{k}' for k in range(3))},
               lw.ratio as ratio_lastweek, rt.road_type, r.mid_24h as rain_24h, s7w.s7_wet_minutes_3h,
               up.ratio as up_ratio_0, dn.ratio as down_ratio_0, dn1.ratio as down_ratio_1,
               u1.up_km, d1.down_km, pr.slow_prior, pr.dry_spread, o0.coverage as coverage_0,
               o0.flow as flow_0, cap.cap_flow, cap.crit_occ,
               (select count(*) from inc i where i.road_lc = rt.road_lc
                    and i.start <= g.s + interval {SLOT} minute and i.stop > g.s + interval {SLOT} minute)
                    as incidents_road,
               (select count(*) from inc i where i.road_lc = rt.road_lc and i.cause = 'TRAFFIC_ACCIDENT'
                    and i.start <= g.s + interval {SLOT} minute and i.stop > g.s + interval {SLOT} minute)
                    as accidents_road
        from g
        {lags}
        {chr(10).join(f"left join obs5 f{k} on f{k}.detector_id = g.detector_id and f{k}.slot = g.s + interval {SLOT - 5 * (k + 1)} minute" for k in range(3))}
        left join obs lw on lw.detector_id = g.detector_id and lw.slot = g.slot - interval 7 day
        left join up1 u1 on u1.detector_id = g.detector_id
        left join down1 d1 on d1.detector_id = g.detector_id
        left join obs up on up.detector_id = u1.up_id and up.slot = g.s
        left join obs dn on dn.detector_id = d1.down_id and dn.slot = g.s
        left join obs dn1 on dn1.detector_id = d1.down_id and dn1.slot = g.s - interval {SLOT} minute
        left join prior pr on pr.detector_id = g.detector_id and pr.day_type = g.day_type
             and pr.slot_of_day = g.slot_of_day
        left join roadtype rt on rt.detector_id = g.detector_id
        left join cap on cap.detector_id = g.detector_id
        left join s7w on s7w.detector_id = g.detector_id and s7w.slot = g.slot
        left join obs y on y.detector_id = g.detector_id and y.slot = g.slot - interval 1 day
        left join roadkey k on k.detector_id = g.detector_id
        left join roadf rf0 on rf0.road_key = k.road_key and rf0.slot = g.s
        left join roadf rf2 on rf2.road_key = k.road_key and rf2.slot = g.s - interval 30 minute
        left join warn w2 on w2.slot = g.s - interval 30 minute
        left join s7x on s7x.detector_id = g.detector_id and s7x.slot = g.slot
        left join s7p on s7p.detector_id = g.detector_id and s7p.slot = g.slot
        left join s7o on s7o.detector_id = g.detector_id and s7o.slot = g.slot
        left join s7t on s7t.slot = g.slot
        left join s7f on s7f.detector_id = g.detector_id and s7f.slot = g.slot
        left join nbf on nbf.detector_id = g.detector_id and nbf.slot = g.s
        left join distf on distf.district = g.rain_district and distf.slot = g.s
        left join terr on terr.slot = g.s
        left join warn w on w.slot = g.s
        asof left join rain r on r.district = g.rain_district and r.period_end <= g.s
        order by g.detector_id, g.slot""").df()
    # Nothing after the forecast time may enter a feature.
    issue = df.slot - pd.Timedelta(minutes=horizon) + pd.Timedelta(minutes=SLOT)
    late = (df.rain_period_end + pd.Timedelta(minutes=SLOT) > issue).sum()
    if late:
        raise ValueError(f"{late} rows use rain published after the forecast time")
    early = (df.s7_lead < horizon - SLOT / 2 + S7_LAG).sum()
    if early:
        raise ValueError(f"{early} rows use an S7 forecast issued less than {S7_LAG} min before the forecast time")
    recent = df[["ratio_0", "ratio_1", "ratio_2", "ratio_3"]]
    df["ratio_mean"] = recent.mean(axis=1)
    df["ratio_trend"] = df.ratio_0 - recent.iloc[:, 1:].bfill(axis=1).iloc[:, 0]
    df["slots_seen"] = recent.notna().sum(axis=1)
    df["ratio_std_1h"] = recent.std(axis=1)
    df["ratio_min_1h"] = recent.min(axis=1)
    df["occupancy_trend"] = df.occupancy_0 - df.occupancy_1
    df["flow_trend"] = df.flow_ratio_0 - df.flow_ratio_1
    df["s7_trend"] = df.s7_target - df.s7_prev_target
    df["ratio5_trend"] = df.ratio5_0 - df.ratio5_2
    angle = 2 * np.pi * df.slot_of_day / (24 * 60)
    df["tod_sin"], df["tod_cos"] = np.sin(angle), np.cos(angle)
    df["is_peak"] = ((df.day_type == "weekday") & (df.slot_of_day.between(420, 599) |
                                                   df.slot_of_day.between(1020, 1199))).astype(int)
    df["rain_x_peak"] = df.s7_sum_2h * df.is_peak
    df["rain_x_occ"] = df.s7_sum_2h * df.base_occupancy
    df["down_trend"] = df.down_ratio_0 - df.down_ratio_1
    df["occ_ratio_0"] = df.occupancy_0 / df.base_occupancy.replace(0, np.nan)
    df["ratio5_ewm"] =(0.5 * df.ratio5_0.fillna(0) + 0.3 * df.ratio5_1.fillna(0) + 0.2 * df.ratio5_2.fillna(0)) / (
        0.5 * df.ratio5_0.notna() + 0.3 * df.ratio5_1.notna() + 0.2 * df.ratio5_2.notna()).replace(0, np.nan)
    df["ratio5_accel"] = (df.ratio5_0 - df.ratio5_1) - (df.ratio5_1 - df.ratio5_2)
    rain_h = 2 * df.s7_target  # S7: mm per half-hour window -> mm per hour
    factor = np.select([rain_h > r for r, _ in CAP_FACTORS], [f for _, f in CAP_FACTORS], 1.0)
    df["vc_0"] = df.flow_0 / df.cap_flow.replace(0, np.nan)
    df["vc_rain"] = df.vc_0 / factor
    df["occ_crit_0"] = df.occupancy_0 / df.crit_occ.replace(0, np.nan)
    df["target"] = level(df.ratio)
    for c in CATEGORICAL:
        df[c] = df[c].astype("category")
    df["holiday"] = df.holiday.astype(int)
    return df


def baselines(df: pd.DataFrame) -> dict[str, np.ndarray]:
    last = df[["ratio_0", "ratio_1", "ratio_2", "ratio_3"]].bfill(axis=1).iloc[:, 0]
    return {"normal": np.zeros(len(df), int),
            "persistence": np.where(last.isna(), 0, level(last.fillna(1))),
            "recent_mean": np.where(df.ratio_mean.isna(), 0, level(df.ratio_mean.fillna(1)))}


def scores(y: np.ndarray, pred: np.ndarray, proba: np.ndarray | None = None) -> dict:
    p, r, f, n = precision_recall_fscore_support(y, pred, labels=[0, 1, 2], zero_division=0)
    out = {"n": int(len(y)), "accuracy": float((y == pred).mean()),
           "macro_f1": float(f1_score(y, pred, labels=[0, 1, 2], average="macro", zero_division=0)),
           **{f"{m}_{LEVELS[i]}": float(v[i]) for m, v in (("precision", p), ("recall", r), ("f1", f))
              for i in range(3)},
           "confusion": confusion_matrix(y, pred, labels=[0, 1, 2]).tolist()}
    if proba is not None and (y == 2).any():
        out["ap_congested"] = float(average_precision_score(y == 2, proba[:, 2]))
    return out


def subsets(df: pd.DataFrame) -> dict[str, np.ndarray]:
    now = level(df.ratio_0.fillna(1))
    return {"all": np.ones(len(df), bool),
            "wet": ((df.rain_mid > 0) | (df.warn_level > 0)).to_numpy(),
            "severe": (df.warn_level >= 2).to_numpy(),
            "change": (df.ratio_0.notna() & (now != df.target)).to_numpy()}


# Model backend: FORECAST_BACKEND=lightgbm (default, CPU) or xgboost (FORECAST_DEVICE, default cuda).
BACKEND = os.environ.get("FORECAST_BACKEND", "lightgbm")
XGB_PARAMS = dict(objective="multi:softprob", n_estimators=300, learning_rate=0.05, max_depth=8,
                  min_child_weight=50, subsample=0.8, colsample_bytree=0.8, tree_method="hist",
                  enable_categorical=True, max_cat_to_onehot=1, random_state=SEED)


def _fit(train: pd.DataFrame, feats: list[str]):
    if BACKEND == "xgboost":
        import xgboost as xgb
        return xgb.XGBClassifier(**XGB_PARAMS, device=os.environ.get("FORECAST_DEVICE", "cuda")).fit(
            train[feats], train.target)
    return lgb.LGBMClassifier(**LGB_PARAMS).fit(train[feats], train.target)


def _gain(model) -> np.ndarray:
    """Gain importance normalised to 1, for either backend."""
    g = (model.booster_.feature_importance("gain") if hasattr(model, "booster_")
         else model.get_booster().get_score(importance_type="total_gain"))
    if isinstance(g, dict):
        g = np.array([g.get(f, 0.0) for f in model.feature_names_in_])
    return g / g.sum()


def decide(proba: np.ndarray, w: tuple[float, float]) -> np.ndarray:
    return np.argmax(proba * np.array([1.0, w[0], w[1]]), axis=1)


def tune(proba: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """The weights of `slow` and `congested` that maximise macro F1."""
    best = max(itertools.product(WEIGHTS, WEIGHTS),
               key=lambda w: f1_score(y, decide(proba, w), labels=[0, 1, 2], average="macro", zero_division=0))
    return tuple(float(x) for x in best)


def cross_validate(df: pd.DataFrame, out: dict, learning_curve: bool) -> dict[str, np.ndarray]:
    """Out-of-fold predictions of every baseline and model, then scores per subset."""
    preds = dict(baselines(df))
    probas = {name: np.zeros((len(df), 3)) for name in [*FEATURE_SETS, BLEND]}
    extra = [BLEND, f"{FULL} [argmax]"] + ([f"{FULL} @{f:.0%} events" for f in LC_FRACTIONS] if learning_curve else [])
    for name in [*FEATURE_SETS, *extra]:
        preds[name] = np.full(len(df), -1)
    importance, weights = [], []
    rng = np.random.default_rng(SEED)
    for fold, (tr, te) in enumerate(GroupKFold(FOLDS).split(df, groups=df.event)):
        start = clock.time()
        train, test = df.iloc[tr], df.iloc[te]
        events = train.event.unique()
        val_events = rng.choice(events, size=max(2, round(VAL_SHARE * len(events))), replace=False)
        inner, val = train[~train.event.isin(val_events)], train[train.event.isin(val_events)]
        y_val, val_proba = val.target.to_numpy(), {}
        for name, feats in FEATURE_SETS.items():
            val_proba[name] = _fit(inner, feats).predict_proba(val[feats])
            w = tune(val_proba[name], y_val)
            model = _fit(train, feats)
            probas[name][te] = model.predict_proba(test[feats])
            preds[name][te] = decide(probas[name][te], w)
            weights.append({"fold": fold, "features": name, "w_slow": w[0], "w_congested": w[1]})
            if name == FULL:
                preds[f"{FULL} [argmax]"][te] = probas[name][te].argmax(axis=1)
                importance.append(pd.Series(_gain(model), index=feats, name=fold))
                if learning_curve:
                    for f in LC_FRACTIONS:
                        keep = rng.choice(events, size=max(1, round(f * len(events))), replace=False)
                        m = _fit(train[train.event.isin(keep)], feats)
                        preds[f"{FULL} @{f:.0%} events"][te] = decide(m.predict_proba(test[feats]), w)
        best = None
        for alpha in ALPHAS:
            pv = alpha * val_proba[FULL] + (1 - alpha) * val_proba[WEATHER]
            w = tune(pv, y_val)
            f = f1_score(y_val, decide(pv, w), labels=[0, 1, 2], average="macro", zero_division=0)
            if best is None or f > best[0]:
                best = (f, alpha, w)
        _, alpha, w = best
        probas[BLEND][te] = alpha * probas[FULL][te] + (1 - alpha) * probas[WEATHER][te]
        preds[BLEND][te] = decide(probas[BLEND][te], w)
        weights.append({"fold": fold, "features": BLEND, "alpha": alpha, "w_slow": w[0], "w_congested": w[1]})
        print(f"forecast: fold {fold} ({len(tr):,} train / {len(te):,} test) in "
              f"{clock.time() - start:.0f} s", flush=True)
    y = df.target.to_numpy()
    masks = subsets(df)
    out["scores"] = {name: {s: scores(y[m], p[m], probas[name][m] if name in probas else None)
                            for s, m in masks.items()} for name, p in preds.items()}
    out["weights"] = weights
    out["importance_gain"] = (pd.concat(importance, axis=1).mean(axis=1)
                              .sort_values(ascending=False).round(4).to_dict())
    return {"preds": preds, "proba_full": probas[FULL], "proba_blend": probas[BLEND]}


def confidence_scores(y: np.ndarray, proba: np.ndarray) -> dict:
    """Probability quality: average precision of "slow or congested" (P(slow) + P(congested))
    and of "congested", and for alerts P(slow or congested) >= t: precision (share right),
    recall (share of the slow / congested slots alerted) and coverage (share of slots alerted)."""
    bad, p_bad = y >= 1, proba[:, 1] + proba[:, 2]
    out = {"n": int(len(y)), "ap_slow_or_worse": float(average_precision_score(bad, p_bad)),
           "ap_congested": float(average_precision_score(y == 2, proba[:, 2])) if (y == 2).any() else None}
    for t in CONFIDENCE:
        a = p_bad >= t
        out[f"precision_at_{t}"] = float(bad[a].mean()) if a.any() else None
        out[f"recall_at_{t}"] = float((a & bad).sum() / max(bad.sum(), 1))
        out[f"coverage_at_{t}"] = float(a.mean())
    return out


def add_sensitivity(train: pd.DataFrame, test: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """det_rain_sensitivity from the training events only: per detector, mean speed ratio of
    target slots with a warning or district rain >= 5 mm minus that of dry target slots, shrunk
    towards 0 by n / (n + SENSITIVITY_PRIOR). Detectors without wet training slots get 0."""
    wet = (train.warn_level >= 1) | (train.rain_mid >= 5)
    dry = (train.warn_level == 0) & (train.rain_mid == 0)
    w = train[wet].groupby("detector_id").ratio.agg(["sum", "count"])
    d = train[dry].groupby("detector_id").ratio.mean().reindex(w.index)
    sens = ((w["sum"] - w["count"] * d) / (w["count"] + SENSITIVITY_PRIOR)).fillna(0)
    return (train.assign(det_rain_sensitivity=train.detector_id.map(sens).fillna(0).to_numpy()),
            test.assign(det_rain_sensitivity=test.detector_id.map(sens).fillna(0).to_numpy()))


def feature_experiments(horizon: int) -> None:
    """Each set of FEATURE_EXPERIMENTS, one LightGBM per fold (same event folds as `main`, no
    decision weights): confidence_scores per subset, against persistence's alerts (level >= 1)."""
    from src.analysis.common import RESULTS_DIR

    start = clock.time()
    df = data(horizon)
    df = df[df.slot.dt.strftime("%Y%m") != HOLDOUT_MONTH].reset_index(drop=True)
    print(f"forecast features: {len(df):,} slots without the hold-out month {HOLDOUT_MONTH}, "
          f"{df.event.nunique()} events ({clock.time() - start:.0f} s)", flush=True)
    probas = {name: np.zeros((len(df), 3)) for name in FEATURE_EXPERIMENTS}
    importance = []
    for fold, (tr, te) in enumerate(GroupKFold(FOLDS).split(df, groups=df.event)):
        start = clock.time()
        train, test = add_sensitivity(df.iloc[tr], df.iloc[te])
        for name, feats in FEATURE_EXPERIMENTS.items():
            model = _fit(train, feats)
            probas[name][te] = model.predict_proba(test[feats])
            if name == LAST_EXPERIMENT:
                importance.append(pd.Series(_gain(model), index=feats, name=fold))
        print(f"forecast features: fold {fold} in {clock.time() - start:.0f} s", flush=True)
    y = df.target.to_numpy()
    pers = baselines(df)["persistence"] >= 1
    out = {"horizon_minutes": horizon, "backend": BACKEND, "holdout_excluded": HOLDOUT_MONTH, "slots": len(df),
           "events": int(df.event.nunique()), "scores": {}, "persistence": {}}
    for s, m in subsets(df).items():
        bad = y[m] >= 1
        out["persistence"][s] = {"precision": float(bad[pers[m]].mean()),
                                 "recall": float((pers[m] & bad).sum() / max(bad.sum(), 1)),
                                 "coverage": float(pers[m].mean())}
        for name, p in probas.items():
            out["scores"].setdefault(name, {})[s] = confidence_scores(y[m], p[m])
    out["importance_gain"] = (pd.concat(importance, axis=1).mean(axis=1)
                              .sort_values(ascending=False).round(4).to_dict())
    suffix = "" if BACKEND == "lightgbm" else f"_{BACKEND}"
    path = RESULTS_DIR / f"forecast_h{horizon}_features{suffix}.json"
    save_json(path.stem, out)
    for s in ("all", "severe", "change"):
        ps = out["persistence"][s]
        print(f"\n[{s}] persistence alerts: precision {ps['precision']:.3f} recall {ps['recall']:.3f}")
        print(f"{'features':16s} {'AP slow+':>8s} {'AP cong':>8s} " +
              " ".join(f"{'P@' + str(t):>6s} {'R@' + str(t):>6s}" for t in CONFIDENCE))
        for name, sc in out["scores"].items():
            r = sc[s]
            cells = " ".join(f"{(r[f'precision_at_{t}'] or 0):6.3f} {r[f'recall_at_{t}']:6.3f}" for t in CONFIDENCE)
            print(f"{name:16s} {r['ap_slow_or_worse']:8.3f} {(r['ap_congested'] or 0):8.3f} {cells}")
    print(f"\nLightGBM gain ({LAST_EXPERIMENT}):")
    for k, v in list(out["importance_gain"].items())[:20]:
        print(f"  {k:20s} {v:.3f}")


# --- Model: value + confidence ---------------------------------------------------------------
# Final features (batch E with XGBoost, Aug held out): A+B+C, E1, E3, E5; D, E2, E4 dropped.
FINAL = (_ABC + E_GROUPS["E1 5-min / last week"] + E_GROUPS["E3 road type / time / interactions"]
         + SENSITIVITY + HIGH_CONFIDENCE + CAPACITY)
QUANTILES = (0.1, 0.5, 0.9)  # the speed ratio's 10 / 50 / 90 % quantiles: value and 80 % interval
SURE_SLOW = 0.8              # P(slow or congested) >= this: a confident "will be slow" alert
SURE_NORMAL = 0.95           # P(normal) >= this: a confident "stays normal"


def _fit_quantiles(train: pd.DataFrame, feats: list[str]) -> list:
    if BACKEND == "xgboost":
        import xgboost as xgb
        params = {k: v for k, v in XGB_PARAMS.items() if k != "objective"}
        return [xgb.XGBRegressor(**params, objective="reg:quantileerror", quantile_alpha=np.array(QUANTILES),
                                 device=os.environ.get("FORECAST_DEVICE", "cuda")).fit(train[feats], train.ratio)]
    params = {k: v for k, v in LGB_PARAMS.items() if k != "objective"}
    return [lgb.LGBMRegressor(**params, objective="quantile", alpha=q).fit(train[feats], train.ratio)
            for q in QUANTILES]


def _predict_quantiles(models: list, x: pd.DataFrame) -> np.ndarray:
    q = models[0].predict(x) if len(models) == 1 else np.column_stack([m.predict(x) for m in models])
    return np.sort(q, axis=1)  # no crossing quantiles


def predict_frame(df: pd.DataFrame, proba: np.ndarray, q: np.ndarray) -> pd.DataFrame:
    """The forecast as it would be published: per detector and target slot, the speed (km/h) with
    its 80 % interval, the level probabilities and a confident call (or none)."""
    base = df.base_speed.to_numpy()
    out = df[["detector_id", "slot", "event", "road", "district", "target", "ratio", "base_speed",
              "speed_0", "ratio_0", "rain_mid", "warn_level"]].copy()
    out["actual_speed"] = df.ratio.to_numpy() * base
    out["speed_lo"], out["speed_pred"], out["speed_hi"] = (q[:, 0] * base, q[:, 1] * base, q[:, 2] * base)
    out["p_normal"], out["p_slow"], out["p_congested"] = proba[:, 0], proba[:, 1], proba[:, 2]
    p_bad = proba[:, 1] + proba[:, 2]
    out["call"] = np.where(p_bad >= SURE_SLOW, "slow", np.where(proba[:, 0] >= SURE_NORMAL, "normal", "unsure"))
    return out


def value_confidence_scores(p: pd.DataFrame) -> dict:
    """Speed error (km/h) of the model and of the baselines; interval coverage and width; the
    confident calls: how often there is one and how often it is right."""
    actual = p.actual_speed.to_numpy()
    persist = (p.ratio_0.fillna(1) * p.base_speed).to_numpy()  # last observed ratio on the target's profile
    width = (p.speed_hi - p.speed_lo).to_numpy()
    narrow = width <= np.median(width)
    bad = p.target.to_numpy() >= 1
    slow, normal = (p.call == "slow").to_numpy(), (p.call == "normal").to_numpy()
    r = {"n": int(len(p)),
         "mae_model_kmh": float(np.abs(p.speed_pred - actual).mean()),
         "mae_persistence_kmh": float(np.abs(persist - actual).mean()),
         "mae_dry_profile_kmh": float(np.abs(p.base_speed - actual).mean()),
         "interval_coverage": float(((actual >= p.speed_lo) & (actual <= p.speed_hi)).mean()),
         "interval_width_kmh": float(width.mean()),
         "mae_narrow_half_kmh": float(np.abs(p.speed_pred - actual)[narrow].mean()),
         "mae_wide_half_kmh": float(np.abs(p.speed_pred - actual)[~narrow].mean()),
         "share_confident_slow": float(slow.mean()), "share_confident_normal": float(normal.mean()),
         "share_unsure": float((~slow & ~normal).mean()),
         "precision_confident_slow": float(bad[slow].mean()) if slow.any() else None,
         "precision_confident_normal": float((~bad)[normal].mean()) if normal.any() else None,
         "recall_slow_by_confident": float((slow & bad).sum() / max(bad.sum(), 1))}
    return r


def model_experiment(horizon: int) -> None:
    """Cross-validated (events, hold-out month excluded) value + confidence forecast with FINAL:
    a classifier (level probabilities) and a quantile model (speed ratio 10/50/90 %).
    Writes report/results/forecast_h<H>_model[_backend].json and data/interim/forecast/
    model_oof_h<H>.parquet (the published-forecast frame, predict_frame)."""
    from src.analysis.common import RESULTS_DIR

    start = clock.time()
    df = data(horizon)
    df = df[df.slot.dt.strftime("%Y%m") != HOLDOUT_MONTH].reset_index(drop=True)
    print(f"forecast model: {len(df):,} slots, {df.event.nunique()} events, {df.date.nunique()} days "
          f"({clock.time() - start:.0f} s)", flush=True)
    proba, q = np.zeros((len(df), 3)), np.zeros((len(df), len(QUANTILES)))
    for fold, (tr, te) in enumerate(GroupKFold(FOLDS).split(df, groups=df.event)):
        start = clock.time()
        train, test = add_sensitivity(df.iloc[tr], df.iloc[te])
        proba[te] = _fit(train, FINAL).predict_proba(test[FINAL])
        q[te] = _predict_quantiles(_fit_quantiles(train, FINAL), test[FINAL])
        print(f"forecast model: fold {fold} in {clock.time() - start:.0f} s", flush=True)
    p = predict_frame(df, proba, q)
    out = {"horizon_minutes": horizon, "backend": BACKEND, "holdout_excluded": HOLDOUT_MONTH,
           "features": FINAL, "slots": len(df), "events": int(df.event.nunique()),
           "sure_slow": SURE_SLOW, "sure_normal": SURE_NORMAL,
           "scores": {s: value_confidence_scores(p[m]) for s, m in subsets(df).items()},
           "probability_scores": {s: confidence_scores(df.target.to_numpy()[m], proba[m])
                                  for s, m in subsets(df).items()}}
    suffix = "" if BACKEND == "lightgbm" else f"_{BACKEND}"
    save_json(f"forecast_h{horizon}_model{suffix}", out)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    p.to_parquet(OUT_DIR / f"model_oof_h{horizon}.parquet", index=False)
    print_model(out)


def print_model(out: dict) -> None:
    print(f"\nH = {out['horizon_minutes']} min, {out['slots']:,} slots, {out['events']} events")
    print(f"{'subset':8s} {'MAE model':>9s} {'persist':>8s} {'dry':>6s} {'cover80':>8s} {'width':>6s} "
          f"{'sure slow':>9s} {'right':>6s} {'sure norm':>9s} {'right':>6s} {'unsure':>7s}")
    for s, r in out["scores"].items():
        print(f"{s:8s} {r['mae_model_kmh']:9.2f} {r['mae_persistence_kmh']:8.2f} {r['mae_dry_profile_kmh']:6.2f} "
              f"{r['interval_coverage']:8.3f} {r['interval_width_kmh']:6.1f} {r['share_confident_slow']:9.3f} "
              f"{(r['precision_confident_slow'] or 0):6.3f} {r['share_confident_normal']:9.3f} "
              f"{(r['precision_confident_normal'] or 0):6.3f} {r['share_unsure']:7.3f}")


def fit_and_test(horizon: int, train_mask, test_mask, tag: str, extra: dict) -> None:
    """Train FINAL (classifier + quantile model) on the train rows, forecast the test rows.
    Writes report/results/forecast_h<H>_<tag>[_backend].json and data/interim/forecast/
    model_<tag>_h<H>.parquet (the published-forecast frame)."""
    df = data(horizon)
    month = df.slot.dt.strftime("%Y%m")
    tr, te = train_mask(month).to_numpy(), test_mask(month).to_numpy()
    if not te.any():
        raise ValueError(f"no test rows for {tag}")
    train, test = add_sensitivity(df[tr], df[te])
    start = clock.time()
    model = _fit(train, FINAL)
    proba = model.predict_proba(test[FINAL])
    gain = sorted(zip(FINAL, _gain(model).round(4).tolist()), key=lambda x: -x[1])
    q = _predict_quantiles(_fit_quantiles(train, FINAL), test[FINAL])
    print(f"forecast {tag}: trained on {len(train):,} slots / {train.event.nunique()} events, "
          f"{clock.time() - start:.0f} s", flush=True)
    test = test.reset_index(drop=True)
    p = predict_frame(test, proba, q)
    out = {"horizon_minutes": horizon, "backend": BACKEND, **extra, "features": FINAL,
           "slots": len(test), "events": int(test.event.nunique()),
           "train_slots": int(len(train)), "train_events": int(train.event.nunique()),
           "train_months": sorted(set(month[tr])), "test_months": sorted(set(month[te])),
           "scores": {s: value_confidence_scores(p[m]) for s, m in subsets(test).items()},
           "probability_scores": {s: confidence_scores(test.target.to_numpy()[m], proba[m])
                                  for s, m in subsets(test).items()},
           "gain_rank": {f: [i + 1, g] for i, (f, g) in enumerate(gain)}}
    suffix = "" if BACKEND == "lightgbm" else f"_{BACKEND}"
    save_json(f"forecast_h{horizon}_{tag}{suffix}", out)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    p.to_parquet(OUT_DIR / f"model_{tag}_h{horizon}.parquet", index=False)
    print_model(out)


def validate(horizon: int) -> None:
    """Development: train on the months before VAL_MONTHS, forecast VAL_MONTHS."""
    first = min(VAL_MONTHS)
    fit_and_test(horizon, lambda m: m < first, lambda m: m.isin(VAL_MONTHS), "validation",
                 {"validation_months": list(VAL_MONTHS)})


def final_test(horizon: int) -> None:
    """THE FINAL TEST, run once when features, model and data are fixed: train on every month
    before TEST_MONTHS (train + validation), forecast TEST_MONTHS."""
    first = min(TEST_MONTHS)
    fit_and_test(horizon, lambda m: m < first, lambda m: m.isin(TEST_MONTHS), "final",
                 {"test_months": list(TEST_MONTHS)})


def save_oof(df: pd.DataFrame, res: dict, horizon: int) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    keep = ["detector_id", "slot", "date", "event", "road", "district", "direction", "latitude", "s7_target",
            "longitude", "ratio", "flow_ratio", "target", "ratio_0", "rain_mid", "warn_level",
            "rain_known", "warn_level_now"]
    oof = df[keep].copy()
    oof["direction"] = oof.direction.astype(str)
    for name in ("persistence", "recent_mean"):
        oof[name] = res["preds"][name]
    oof["model"] = res["preds"][FULL]
    oof["p_slow"], oof["p_congested"] = res["proba_full"][:, 1], res["proba_full"][:, 2]
    oof["blend"] = res["preds"][BLEND]
    oof["p_blend_slow"], oof["p_blend_congested"] = res["proba_blend"][:, 1], res["proba_blend"][:, 2]
    path = OUT_DIR / f"oof_h{horizon}.parquet"
    oof.to_parquet(path, index=False)
    print(path)


def _road_scores(g: pd.DataFrame) -> pd.Series:
    y = g.target.to_numpy() == 2
    onset = y & g.ratio_0.notna().to_numpy() & (level(g.ratio_0.fillna(1)) != 2)
    out = {"slots": len(g), "congested": int(y.sum()), "onsets": int(onset.sum())}
    for name in ("model", "persistence"):
        pred = g[name].to_numpy() == 2
        out[f"f1_{name}"] = f1_score(y, pred, zero_division=0)
        out[f"precision_{name}"] = (y & pred).sum() / max(pred.sum(), 1)
        out[f"recall_{name}"] = (y & pred).sum() / max(y.sum(), 1)
        out[f"onsets_caught_{name}"] = int((onset & pred).sum())
    return pd.Series(out)


def per_road(horizon: int, min_congested: int = 20) -> None:
    """Per detector and per road (S2 road name and direction): congestion F1 of the full model
    and of persistence on wet target slots, and the congestion onsets each catches (target
    congested while the last observed slot was not). Writes report/results/forecast_h<H>_
    detectors.csv and _roads.csv (rows with at least `min_congested` congested slots).
    Single detectors are noisy at 15 min (see the split-half check in docs/forecast.md)."""
    from src.analysis.common import RESULTS_DIR

    oof = pd.read_parquet(OUT_DIR / f"oof_h{horizon}.parquet")
    wet = oof[(oof.rain_mid > 0) | (oof.warn_level > 0)].copy()
    wet["road"] = wet.road.str.strip()
    # S2 `road` describes one detector's site ("<road> near <landmark> - <bound>"): the road is
    # the part before " near ", the bound the "...bound" word.
    wet["road_name"] = wet.road.str.split(" near ").str[0].str.strip()
    wet["bound"] = wet.road.str.extract(r"- (\w+bound)")[0].fillna("")
    by_det = wet.groupby(["detector_id", "road", "district", "direction"]).apply(
        _road_scores, include_groups=False).reset_index()
    by_road = wet.groupby(["road_name", "bound"]).apply(_road_scores, include_groups=False).reset_index()
    for name, t in (("detectors", by_det), ("roads", by_road)):
        t = t[t.congested >= min_congested].copy()
        t["f1_gain"] = t.f1_model - t.f1_persistence
        t = t.sort_values("f1_gain", ascending=False)
        t.round(3).to_csv(RESULTS_DIR / f"forecast_h{horizon}_{name}.csv", index=False)
        print(f"\n{name}: {len(t)} with >= {min_congested} congested wet slots; model better on "
              f"{(t.f1_gain > 0).sum()}")
        print(t.head(12).round(3).to_string(index=False))


EXAMPLES = [  # (district or None for the territory, date, first slot, last slot)
    (None, "2025-08-05", "02:00", "20:00"),
    ("Yuen Long", "2025-07-10", "04:00", "20:00"),
]


def aggregate(horizon: int) -> dict:
    """Share of detectors slow or congested per slot, actual against the model (mean predicted
    probability) and persistence, territory-wide and per district; scores per subset of slots."""
    oof = pd.read_parquet(OUT_DIR / f"oof_h{horizon}.parquet")
    oof["actual"] = (oof.target >= 1).astype(float)
    oof["persist"] = (oof.persistence >= 1).astype(float)
    oof["model_p"] = oof.p_slow + oof.p_congested
    out = {}
    for name, key in (("territory", ["slot"]), ("district", ["district", "slot"])):
        g = oof.groupby(key).agg(actual=("actual", "mean"), persist=("persist", "mean"),
                                 model_p=("model_p", "mean"), warn=("warn_level", "max")).reset_index()
        for sub, m in (("all", g.warn >= 0), ("warning", g.warn > 0), ("red_black", g.warn >= 2)):
            x = g[m]
            out[f"{name}_{sub}"] = {
                "slots": int(len(x)),
                "mae_persistence": float((x.persist - x.actual).abs().mean()),
                "mae_model": float((x.model_p - x.actual).abs().mean()),
                "corr_persistence": float(x[["actual", "persist"]].corr().iloc[0, 1]),
                "corr_model": float(x[["actual", "model_p"]].corr().iloc[0, 1])}
    return out


def example_figure(horizon: int) -> None:
    """Share of detectors slow or congested: actual, the model's forecast made `horizon` minutes
    earlier, persistence; S7 forecast rain below. Cases: EXAMPLES."""
    import matplotlib.pyplot as plt
    from src.analysis.common import FIG_DIR, LEVEL_COLOURS, LEVEL_NAMES, style

    style()
    oof = pd.read_parquet(OUT_DIR / f"oof_h{horizon}.parquet")
    oof["actual"] = (oof.target >= 1).astype(float)
    oof["persist"] = (oof.persistence >= 1).astype(float)
    oof["model_p"] = oof.p_slow + oof.p_congested
    fig, axes = plt.subplots(2, len(EXAMPLES), figsize=(7.2, 3.6), sharex="col",
                             gridspec_kw={"height_ratios": [3, 1]})
    colours = {"actual": "#0b0b0b", "model_p": "#eb6834", "persist": "#2a78d6"}
    labels = {"actual": "Actual", "model_p": f"Model ({horizon} min ahead)",
              "persist": f"Persistence ({horizon} min ahead)"}
    for col, (district, day, a, b) in enumerate(EXAMPLES):
        x = oof[oof.date == pd.Timestamp(day)]
        if district:
            x = x[x.district == district]
        g = x.groupby("slot").agg(actual=("actual", "mean"), persist=("persist", "mean"),
                                  model_p=("model_p", "mean"), warn=("warn_level", "max"),
                                  s7=("s7_target", "mean"), n=("actual", "size"))
        g = g.reindex(pd.date_range(f"{day} {a}", f"{day} {b}", freq=f"{SLOT}min"))  # gaps break the lines
        g["warn"] = g.warn.fillna(0)
        t = g.index + pd.Timedelta(minutes=SLOT / 2)
        ax, axr = axes[0, col], axes[1, col]
        for lvl in (1, 2, 3):
            on = (g.warn == lvl).to_numpy()
            for i in np.flatnonzero(on):
                for a_ in (ax, axr):
                    a_.axvspan(g.index[i], g.index[i] + pd.Timedelta(minutes=SLOT), color=LEVEL_COLOURS[lvl],
                               alpha=0.13, lw=0, zorder=0)
        for k in ("persist", "model_p", "actual"):
            ax.plot(t, g[k], color=colours[k], lw=2 if k != "persist" else 1.5,
                    ls="--" if k == "persist" else "-", label=labels[k], zorder=3 if k == "actual" else 2)
        mae_p, mae_m = (g.persist - g.actual).abs().mean(), (g.model_p - g.actual).abs().mean()
        where = district or "All detectors"
        ax.set_title(f"{where}, {pd.Timestamp(day):%-d %b %Y}  (n = {int(g.n.median())})\n"
                     f"mean abs. error: persistence {mae_p:.3f}, model {mae_m:.3f}", loc="left")
        ax.set_ylim(0, max(0.05, g[["actual", "model_p", "persist"]].max().max() * 1.1))
        ax.grid(axis="y", color="#e5e4df", lw=0.5)
        axr.bar(g.index + pd.Timedelta(minutes=SLOT / 2), g.s7, width=pd.Timedelta(minutes=SLOT * 0.8),
                color="#8a8984")
        axr.set_ylabel("S7 rain\n(mm / 30 min)")
        axr.xaxis.set_major_locator(plt.matplotlib.dates.HourLocator(interval=3))
        axr.xaxis.set_major_formatter(plt.matplotlib.dates.DateFormatter("%H:%M"))
        levels = sorted(set(g.warn) - {0})
        if levels:
            ax.text(0.99, 0.97, "shaded: " + ", ".join(LEVEL_NAMES[int(v)] for v in levels),
                    transform=ax.transAxes, ha="right", va="top", fontsize=6, color="#52514e")
    axes[0, 0].set_ylabel("Share of detectors\nslow or congested")
    handles, names = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles[::-1], names[::-1], loc="lower center", ncol=3, fontsize=7, frameon=False)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    for ext in ("pdf", "png"):
        fig.savefig(FIG_DIR / f"forecast_h{horizon}_examples.{ext}", dpi=200)
    plt.close(fig)


def stable_roads(horizons: tuple[int, ...] = (30, 60), min_slow: int = 150, min_detectors: int = 5) -> None:
    """Per road (name before " near " + bound), on wet target slots: F1 of "slow or congested"
    (level >= 1) for the full model and persistence, at every horizon and in each half of the
    events (alternate events by date). A road is `consistent` if the model is better in both
    halves at every horizon. Writes report/results/forecast_roads_stable.csv and a dumbbell
    figure of the consistent roads with at least `min_detectors` detectors."""
    import matplotlib.pyplot as plt
    from src.analysis.common import FIG_DIR, RESULTS_DIR, style

    def f1(y, p):
        return 2 * (y & p).sum() / max(y.sum() + p.sum(), 1)

    def road_f1(x: pd.DataFrame) -> pd.Series:
        y = x.target.to_numpy() >= 1
        return pd.Series({"detectors": x.detector_id.nunique(), "slow_slots": int(y.sum()),
                          "f1_persistence": f1(y, x.persistence.to_numpy() >= 1),
                          "f1_model": f1(y, x.model.to_numpy() >= 1)})

    parts = []
    for h in horizons:
        o = pd.read_parquet(OUT_DIR / f"oof_h{h}.parquet")
        o = o[(o.rain_mid > 0) | (o.warn_level > 0)].copy()
        o["road_name"] = o.road.str.split(" near ").str[0].str.strip()
        o["bound"] = o.road.str.extract(r"- (\w+bound)")[0].fillna("")
        events = sorted(o.event.unique())
        o["half"] = o.event.map({e: i % 2 for i, e in enumerate(events)})
        t = o.groupby(["road_name", "bound"]).apply(road_f1, include_groups=False)
        for half in (0, 1):
            b = o[o.half == half].groupby(["road_name", "bound"]).apply(road_f1, include_groups=False)
            t[f"gain_half{half}"] = b.f1_model - b.f1_persistence
        parts.append(t.add_suffix(f"_h{h}"))
    t = pd.concat(parts, axis=1)
    t = t[t[f"slow_slots_h{horizons[0]}"] >= min_slow]
    gains = [f"gain_half{k}_h{h}" for h in horizons for k in (0, 1)]
    t["consistent"] = (t[gains] > 0).all(axis=1)
    t["consistently_worse"] = (t[gains] < 0).all(axis=1)
    t.round(3).to_csv(RESULTS_DIR / "forecast_roads_stable.csv")
    print(f"roads with >= {min_slow} slow wet slots: {len(t)}; model better in both halves at "
          f"{horizons} min: {t.consistent.sum()}; worse: {t.consistently_worse.sum()}")

    style()
    big = t[t.consistent & (t[f"detectors_h{horizons[0]}"] >= min_detectors)].reset_index()
    big["label"] = big.road_name + " " + big.bound.str.replace("bound", "", regex=False).str[0]
    big = big.sort_values(f"f1_model_h{horizons[0]}")
    fig, axes = plt.subplots(1, len(horizons), figsize=(7.2, 0.18 * len(big) + 1.0), sharey=True)
    for ax, h in zip(np.atleast_1d(axes), horizons):
        y = np.arange(len(big))
        ax.hlines(y, big[f"f1_persistence_h{h}"], big[f"f1_model_h{h}"], color="#c3c2b7", lw=2, zorder=1)
        ax.scatter(big[f"f1_persistence_h{h}"], y, s=22, color="#2a78d6", label="Persistence", zorder=2)
        ax.scatter(big[f"f1_model_h{h}"], y, s=22, color="#eb6834", label="Model", zorder=3)
        ax.set_yticks(y, big.label, fontsize=6)
        ax.set_title(f"{h} min ahead", loc="left")
        ax.set_xlabel('F1 of "slow or congested" (wet slots)')
        ax.grid(axis="x", color="#e5e4df", lw=0.5)
    handles, names = np.atleast_1d(axes)[0].get_legend_handles_labels()
    fig.legend(handles, names, loc="lower center", ncol=2, fontsize=7, frameon=False)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    for ext in ("pdf", "png"):
        fig.savefig(FIG_DIR / f"forecast_roads_stable.{ext}", dpi=200)
    plt.close(fig)


def summary(out: dict) -> str:
    lines = []
    for s in ("all", "wet", "severe", "change"):
        n = next(iter(out["scores"].values()))[s]["n"]
        lines.append(f"\n[{s}] n = {n:,}")
        lines.append(f"{'method':42s} {'acc':>6s} {'macroF1':>8s} {'F1 slow':>8s} {'F1 cong':>8s} "
                     f"{'P cong':>7s} {'R cong':>7s} {'AP cong':>8s}")
        for name, sc in out["scores"].items():
            r = sc[s]
            ap = f"{r['ap_congested']:8.3f}" if "ap_congested" in r else f"{'':8s}"
            lines.append(f"{name:42s} {r['accuracy']:6.3f} {r['macro_f1']:8.3f} {r['f1_slow']:8.3f} "
                         f"{r['f1_congested']:8.3f} {r['precision_congested']:7.3f} "
                         f"{r['recall_congested']:7.3f} {ap}")
    return "\n".join(lines)


def main(horizon: int = 30, learning_curve: bool = False) -> None:
    out: dict = {"horizon_minutes": horizon, "levels": {"normal": f">= {SLOW}",
                 "slow": f"{CONGESTED} - {SLOW}", "congested": f"< {CONGESTED}"}}
    start = clock.time()
    df = data(horizon)
    out["data"] = {"slots": len(df), "events": int(df.event.nunique()), "days": int(df.date.nunique()),
                   "detectors": int(df.detector_id.nunique()),
                   "level_share": {LEVELS[i]: float(v) for i, v in
                                   df.target.value_counts(normalize=True).sort_index().items()},
                   "level_share_severe": {LEVELS[i]: float(v) for i, v in
                                          df.target[df.warn_level >= 2].value_counts(normalize=True)
                                          .sort_index().items()},
                   "no_recent_slot": float(df.slots_seen.eq(0).mean()),
                   "current_slot_missing": float(df.ratio_0.isna().mean())}
    print(out["data"], f"({clock.time() - start:.0f} s)", flush=True)
    res = cross_validate(df, out, learning_curve)
    save_json(f"forecast_h{horizon}", out)
    save_oof(df, res, horizon)
    print(summary(out))
    print("\nLightGBM gain (full model):")
    for k, v in list(out["importance_gain"].items())[:15]:
        print(f"  {k:20s} {v:.3f}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["stable"]:
        stable_roads()
        sys.exit()
    h = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    if "features" in sys.argv[2:]:
        feature_experiments(h)
        sys.exit()
    if "model" in sys.argv[2:]:
        model_experiment(h)
        sys.exit()
    if "validate" in sys.argv[2:]:
        validate(h)
        sys.exit()
    if "final" in sys.argv[2:]:
        final_test(h)
        sys.exit()
    if "roads" in sys.argv[2:]:
        per_road(h)
        agg = aggregate(h)
        save_json(f"forecast_h{h}_aggregate", agg)
        for k, v in agg.items():
            print(k, {m: round(x, 4) for m, x in v.items()})
        example_figure(h)
    else:
        main(h, "lc" in sys.argv[2:])
