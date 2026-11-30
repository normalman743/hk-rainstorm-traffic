"""Rain-time speed forecast on the TD road-network segments (S11), feature batch 1.

    python -m src.analysis.forecast_s11 tables     # segments + 15-min tables + S7 points (cached)
    python -m src.analysis.forecast_s11 15         # features, train 2024-05 + 2025-07, validate 2025-08
    python -m src.analysis.forecast_s11 30

Decisions (user, 2026-11-24): S11 segment speeds only (S1 not used for now); every segment gets a
forecast, road type is a feature, results are reported per group; target = speed in km/h 15 / 30 min
ahead (quantiles 10 / 50 / 90 % = value + 80 % interval) plus P(normal / slow / congested), the
levels being speed / normal speed (>= SLOW normal, < CONGESTED congested). LightGBM first, sequence
models later on the same tables.

Data: S11 L1 with the rules of data/cleaning/s11_s12.py (valid = 'Y', inside the file's month) plus
speeds written without a decimal point dropped (placeholders, docs/raw_data S11); S12 CENTERLINE
(latest version holding the segment) for the segment midpoint; S7 L1 radar nowcast; S3 / S4 / S5 / S6
from data/cleaning (rain_clean, tc_clean, holidays_clean).

Time: a snapshot (time t) is known from t + S11_LAG (median archive delay). Known slot k of a
segment = the snapshots known in [k, k + 15 min). Forecast time T = end of the known slot s; the
target slot starts at s + horizon (horizon 15 = the slot right after T). S7: latest issue at least
S7_LAG before T. Normal speed, slow prior and free-flow speed: from the training months' non-storm
days that are not sampled as rows (no target leaks into them).

Rows: target slots 06:00-23:45 on storm days (S4 warning or territory S3 rain >= RAIN_HEAVY mm,
no TC signal >= 8 that day) and on a NONSTORM_SHARE sample of the other days; TRAIN_SAMPLE of the
training rows are used (all validation rows).
"""

from __future__ import annotations

import json
import os
import struct
import sys
import time as clock
from pathlib import Path

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.spatial import cKDTree
from shapely.geometry import MultiLineString
from shapely.ops import linemerge

from src.config import INTERIM_DIR, ROOT

L1, L2 = INTERIM_DIR / "l1", INTERIM_DIR / "l2"
RESULTS = ROOT / "report" / "results"

# Data set (environment S11_SET): "3m" = the original three months; "14m" = the 14 wet-season months,
# train 2024-04..2025-07, validation 2025-08, final test 2025-09..10 (rows built only with S11_FINAL=1).
S11_SET = os.environ.get("S11_SET", "3m")
if S11_SET == "14m":
    MONTHS = ("202404", "202405", "202406", "202407", "202408", "202409", "202410",
              "202504", "202505", "202506", "202507", "202508", "202509", "202510")
    TRAIN_MONTHS = tuple(m for m in MONTHS if m < "202508")
    VAL_MONTHS = ("202508",)
    TEST_MONTHS = ("202509", "202510")
    TRAIN_SAMPLE = 0.15
else:
    MONTHS = ("202405", "202507", "202508")
    TRAIN_MONTHS = ("202405", "202507")
    VAL_MONTHS = ("202508",)
    TEST_MONTHS = ()
    TRAIN_SAMPLE = 0.5
# S11_FINAL=1: the final test, run once: fit on the training + validation months, score the test months.
FINAL = os.environ.get("S11_FINAL") == "1"
ROW_MONTHS = TRAIN_MONTHS + VAL_MONTHS + (TEST_MONTHS if FINAL else ())
FIT_MONTHS = TRAIN_MONTHS + VAL_MONTHS if FINAL else TRAIN_MONTHS
EVAL_MONTHS = TEST_MONTHS if FINAL else VAL_MONTHS
# S11_DROP=rain: the rain ablation, models without any rain input (S7, rain history, warnings).
DROP = os.environ.get("S11_DROP", "")
TAG = "" if S11_SET == "3m" else f"_{S11_SET}"
RUN_TAG = TAG + ("_test" if FINAL else "") + (f"_no{DROP}" if DROP else "")
OUT = INTERIM_DIR / f"forecast_s11{TAG}"
TMP = ROOT / ".tmp" / f"forecast_s11{TAG}"
SLOT = 15
S11_LAG = 6            # minutes from a snapshot's time to its use
S7_LAG = 10            # minutes from an S7 issue to its use
MIN_SNAPS = 3          # snapshots for a target slot (about 7 per 15 min)
LAGS = 8               # known slots of the segment's own speed
NEIGHBOURS = 8         # nearest segments by midpoint
S7_RADIUS_M = 3000
RAIN_HEAVY = 10        # mm / h (S3 range midpoint), any district
TC_MAX = 8
SLOW, CONGESTED = 0.85, 0.7
LEVELS = ["normal", "slow", "congested"]
NONSTORM_SHARE = 0.2
FIRST_SLOT = 6 * 60    # minutes of the day
SEED = 5001
QUANTILES = (0.1, 0.5, 0.9)
WIDTH_GOAL = 0.2       # 80 % interval width / normal speed (user goal: >= 70 % of main-road forecasts)
LGB_PARAMS = dict(n_estimators=300, learning_rate=0.05, num_leaves=63, min_child_samples=200,
                  subsample=0.8, subsample_freq=1, colsample_bytree=0.8, random_state=SEED, verbose=-1)

OWN = [f"spd_{k}" for k in range(LAGS)] + ["last_snap", "spd_trend", "spd_min_1h", "spd_std_1h"]
NORMAL = ["normal_target", "normal_now", "dev_0", "dev_last", "spd_yday", "spd_lastweek"]
RADAR = ["s7_target", "s7_area", "s7_next", "s7_lead", "s7_now", "s7_sum_2h", "s7_past_1h", "s7_trend",
         "s7_terr_max"]
NEIGHBOUR = ["nb_dev_mean", "nb_dev_min", "nb_cong_share"]
TIME = ["slot_of_day", "tod_sin", "tod_cos", "day_type", "holiday", "next_rest", "prev_rest", "rest_run",
        "is_peak"]
PRIOR = ["slow_prior"]
REF7 = ["ref7_target", "ref7_now", "dev_ref7"]
TERRITORY = ["terr_dev_mean", "terr_cong_share"]
WARN = ["warn_level", "warn_minutes"]
EXTRA = ["slow_run", "freeflow", "dev_free", "sun_elev", "last_age", "n_snap_0", "slots_seen"]
# Batch 1b (2026-11-24): what worked on S1 and was missing above, plus past-days patterns.
SNAPS = ["snap_2", "snap_3", "snap_ewm", "snap_accel", "dev_ewm"]           # S1 E1 / F5 (ratio5_*)
RATIOS = [f"dev_{k}" for k in range(1, LAGS)] + ["dev_yday", "dev_lastweek"]  # S1 used ratios for all lags
SAME_ROAD = ["road_dev_mean", "road_dev_min", "road_n", "road_trend"]       # S1 batch B
SPREAD = ["dry_spread"]                                                    # S1 F2
RAIN_HISTORY = ["s7_wet_minutes_3h", "s7_rain_24h", "rain_x_peak"]         # S1 E3
NB_TREND = ["nb_trend"]
PAST_DAYS = ["yday_change", "lastweek_change", "ref7_min", "ref7_range"]
# Batch 1c (2026-11-24), from the literature on congestion onset: early-warning signals of a critical
# transition (snapshot variance and lag-1 autocorrelation over the last hour, and whether the variance
# rises: last 30 min vs the 30 min before) and spreading congestion around a bottleneck (share of
# congested segments within the 3 x 3 km cells around the segment, now and its 30-min change).
EWS = ["snap_cv_1h", "snap_ac1_1h", "var_rise"]
AREA = ["area_cong_share", "area_cong_growth", "area_n"]
AREA_CELL_M = 1000
# Batch 2a (2026-11-24): the road network (S12, `network`): S11 segments downstream (congestion travels
# upstream, kinematic waves) within 1 km and 1-3 km, their congested share, the path distance to the
# nearest congested one, the 30-min change of the near downstream, and the near upstream.
NETWORK = ["dn1_dev_min", "dn1_dev_mean", "dn3_dev_min", "dn3_dev_mean", "dn_cong_share", "dn_cong_dist",
           "dn1_trend", "dn_n", "up1_dev_min", "up1_dev_mean"]
FEATURES = (OWN + NORMAL + RADAR + NEIGHBOUR + TIME + PRIOR + REF7 + TERRITORY + WARN + EXTRA
            + SNAPS + RATIOS + SAME_ROAD + SPREAD + RAIN_HISTORY + NB_TREND + PAST_DAYS + EWS + AREA + NETWORK)
CATEGORICAL = ["day_type"]
RAIN_INPUTS = RADAR + RAIN_HISTORY + WARN
if DROP == "rain":
    FEATURES = [f for f in FEATURES if f not in RAIN_INPUTS]
elif DROP:
    raise ValueError(f"unknown S11_DROP {DROP!r}")


def log(msg: str) -> None:
    print(f"[{clock.strftime('%H:%M:%S')}] {msg}", flush=True)


def connect() -> duckdb.DuckDBPyConnection:
    TMP.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.sql(f"set temp_directory = '{TMP}'")
    con.sql("set memory_limit = '9GB'")
    con.sql("set preserve_insertion_order = false")
    con.sql("set enable_progress_bar = false")
    return con


# --- Segments (S11 ids, S12 geometry) ---------------------------------------------------------

def _wkb_parts(wkb: bytes) -> list[list[tuple[float, float]]]:
    """Vertex lists of a (Multi)LineString / MultiCurve / CompoundCurve / CircularString (2D WKB).
    Circular-arc control points lie on the arc, so they serve as polyline vertices (midpoint only)."""
    parts: list[list[tuple[float, float]]] = []

    def geom(o: int) -> int:
        e = "<" if wkb[o] == 1 else ">"
        (t,) = struct.unpack_from(e + "I", wkb, o + 1)
        o += 5
        if t in (2, 8):
            (n,) = struct.unpack_from(e + "I", wkb, o)
            xy = struct.unpack_from(e + f"{2 * n}d", wkb, o + 4)
            parts.append(list(zip(xy[0::2], xy[1::2])))
            return o + 4 + 16 * n
        if t in (5, 9, 11):
            (n,) = struct.unpack_from(e + "I", wkb, o)
            o += 4
            start = len(parts)
            for _ in range(n):
                o = geom(o)
            if t == 9:  # one curve made of pieces
                merged = [p for part in parts[start:] for p in part]
                del parts[start:]
                parts.append(merged)
            return o
        raise ValueError(f"WKB geometry type {t} not handled")

    geom(0)
    return parts


def segments(con) -> Path:
    path = OUT / "segments.parquet"
    if path.exists():
        return path
    ids = con.sql(f"select distinct cast(segment_id as int) as seg from read_parquet('{L1}/s11/*.parquet')").df()
    con.register("ids", ids)
    roads = con.sql(f"""
        select r.ROUTE_ID as seg, coalesce(r.STREET_ENAME, '') as road_name, r.ELEVATION as elevation,
               r.TRAVEL_DIRECTION as travel_direction, r.SHAPE as shape
        from read_parquet('{L1}/s12/CENTERLINE/*.parquet', filename = true) r join ids on ids.seg = r.ROUTE_ID
        qualify row_number() over (partition by r.ROUTE_ID order by r.filename desc, r."index" desc) = 1""").df()
    missing = sorted(set(ids.seg) - set(roads.seg))
    log(f"segments: {len(ids)} in S11, {len(roads)} with S12 geometry, left out (no geometry): {missing}")
    rows = []
    for r in roads.itertuples():
        line = linemerge(MultiLineString([p for p in _wkb_parts(bytes(r.shape)) if len(p) > 1]))
        main = max(getattr(line, "geoms", [line]), key=lambda g: g.length)
        mid = main.interpolate(0.5, normalized=True)
        rows.append((r.seg, r.road_name, r.elevation, r.travel_direction, line.length, mid.x, mid.y))
    seg = pd.DataFrame(rows, columns=["seg", "road_name", "elevation", "travel_direction", "length_m", "x", "y"])
    seg["lon"], seg["lat"] = Transformer.from_crs(2326, 4326, always_xy=True).transform(seg.x.values, seg.y.values)
    OUT.mkdir(parents=True, exist_ok=True)
    seg.to_parquet(path, index=False)
    return path


NET_KM = 3.0          # downstream / upstream search distance along the network
NET_KEEP = 20         # nearest S11 segments kept per direction


def network(con) -> Path:
    """Directed road network from every S12 CENTERLINE (latest version of each ROUTE_ID): a line joins
    its first and last vertex (digitised order; TRAVEL_DIRECTION 3 one way, 1 both ways), vertices
    matched within 0.5 m. For each S11 segment A: S11 segments B downstream (path from A's end to B's
    start) and upstream (from B's end to A's start) within NET_KM, the NET_KEEP nearest of each."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra
    path = OUT / "net_pairs.parquet"
    if path.exists():
        return path
    lines = con.sql(f"""
        select ROUTE_ID as rid, TRAVEL_DIRECTION as dir, SHAPE_Length as len, SHAPE as shape
        from read_parquet('{L1}/s12/CENTERLINE/*.parquet', filename = true)
        qualify row_number() over (partition by ROUTE_ID order by filename desc, "index" desc) = 1""").df()
    ends, bad = [], []
    for i, wkb in enumerate(lines["shape"]):
        try:
            parts = [p for p in _wkb_parts(bytes(wkb)) if p]
            ends.append((*parts[0][0], *parts[-1][-1]))
        except (ValueError, IndexError, struct.error):
            bad.append(i)
    seg = pd.read_parquet(OUT / "segments.parquet")
    bad_s11 = sorted(set(lines.rid.iloc[bad]) & set(seg.seg))
    lines = lines.drop(index=lines.index[bad]).reset_index(drop=True)
    log(f"network: {len(bad)} centerlines without a readable line geometry left out; S11 segments among "
        f"them (no network neighbours): {bad_s11}")
    seg = seg[~seg.seg.isin(bad_s11)].reset_index(drop=True)
    e = np.array(ends)
    key = lambda x, y: np.round(x * 2).astype(np.int64) * 10_000_000 + np.round(y * 2).astype(np.int64)  # noqa: E731
    k_start, k_end = key(e[:, 0], e[:, 1]), key(e[:, 2], e[:, 3])
    nodes, inv = np.unique(np.r_[k_start, k_end], return_inverse=True)
    a, b = inv[:len(lines)], inv[len(lines):]
    w = np.maximum(lines.len.to_numpy(), 0.1)
    two = lines.dir.to_numpy() == 1
    edges = pd.DataFrame({"u": np.r_[a, b[two]], "v": np.r_[b, a[two]], "w": np.r_[w, w[two]]})
    edges = edges[edges.u != edges.v].groupby(["u", "v"], as_index=False).w.min()
    n = len(nodes)
    g = csr_matrix((edges.w, (edges.u, edges.v)), shape=(n, n))
    pos = pd.Series(np.arange(len(lines)), index=lines.rid)
    s_idx = pos.loc[seg.seg].to_numpy()
    s_start, s_end = a[s_idx], b[s_idx]
    two_s = two[s_idx]
    out = []
    for direction, graph, src, dst in (("down", g, s_end, s_start), ("up", g.T.tocsr(), s_start, s_end)):
        for c in range(0, len(seg), 400):
            d = dijkstra(graph, indices=src[c:c + 400], limit=NET_KM * 1000)
            dd = d[:, dst]                                       # (chunk, all S11 segments)
            if direction == "down":                             # two-way B can also be entered at its end
                dd = np.where(two_s[None], np.minimum(dd, d[:, s_end]), dd)
            else:
                dd = np.where(two_s[None], np.minimum(dd, d[:, s_start]), dd)
            for r in range(dd.shape[0]):
                i = c + r
                row = dd[r].copy()
                row[i] = np.inf
                near = np.where(np.isfinite(row))[0]
                near = near[np.argsort(row[near])][:NET_KEEP]
                out += [(seg.seg.iat[i], seg.seg.iat[j], float(row[j]), direction) for j in near]
    pairs = pd.DataFrame(out, columns=["seg", "nb", "dist_m", "dir"])
    pairs.to_parquet(path, index=False)
    cnt = pairs.groupby("dir").seg.nunique()
    log(f"network: {len(lines):,} centerlines, {n:,} nodes; S11 segments with a downstream / upstream "
        f"neighbour within {NET_KM:g} km: {cnt.get('down', 0)} / {cnt.get('up', 0)} of {len(seg)}; "
        f"median downstream pairs {pairs[pairs.dir == 'down'].groupby('seg').size().median():.0f}")
    return path


# --- 15-min tables -----------------------------------------------------------------------------

def ews_tables(con) -> None:
    """Early-warning sums per segment and known slot: snapshot pairs (x, previous snapshot <= 4 min
    before) -> pooled variance and lag-1 autocorrelation over several slots (critical slowing down)."""
    for m in MONTHS:
        e15 = OUT / f"e15_{m}.parquet"
        if e15.exists():
            continue
        con.sql(f"""copy (
            with s as (select cast(segment_id as int) as seg, strptime(date || ' ' || time, '%Y-%m-%d %H:%M:%S') as t,
                              cast(speed as double) as x
                       from read_parquet('{L1}/s11/{m}.parquet')
                       where valid = 'Y' and contains(speed, '.') and replace(substr(date, 1, 7), '-', '') = '{m}'),
                 p as (select *, lag(x) over w as p, lag(t) over w as pt from s window w as (partition by seg order by t))
            select seg, time_bucket(interval 15 minute, t + interval {S11_LAG} minute) as kslot,
                   count(*)::smallint as np, sum(x) as sx, sum(x * x) as sxx, sum(p) as sp, sum(p * p) as spp,
                   sum(x * p) as sxp
            from p where p is not null and t - pt <= interval 4 minute group by all) to '{e15}' (format parquet)""")
        log(f"  {m}: early-warning sums written")


def slot_tables(con) -> None:
    for m in MONTHS:
        m15, k15 = OUT / f"m15_{m}.parquet", OUT / f"k15_{m}.parquet"
        if m15.exists() and k15.exists():
            continue
        con.sql(f"""create or replace view raw as select * from read_parquet('{L1}/s11/{m}.parquet')""")
        n, off, nodot, outside = con.sql(f"""
            select count(*), sum((valid <> 'Y')::int), sum((valid = 'Y' and not contains(speed, '.'))::int),
                   sum((valid = 'Y' and contains(speed, '.') and replace(substr(date, 1, 7), '-', '') <> '{m}')::int)
            from raw""").fetchall()[0]
        log(f"S11 {m}: {n:,} rows; left out: offline {off:,}, no decimal point (placeholder) {nodot:,}, "
            f"outside the month {outside:,}")
        con.sql(f"""create or replace view snaps as
            select cast(segment_id as int) as seg, strptime(date || ' ' || time, '%Y-%m-%d %H:%M:%S') as t,
                   cast(speed as double) as speed
            from raw where valid = 'Y' and contains(speed, '.') and replace(substr(date, 1, 7), '-', '') = '{m}'""")
        con.sql(f"""copy (select seg, time_bucket(interval 15 minute, t) as slot, median(speed) as speed,
                                 count(*)::smallint as n from snaps group by all) to '{m15}' (format parquet)""")
        con.sql(f"""copy (select seg, time_bucket(interval 15 minute, t + interval {S11_LAG} minute) as kslot,
                                 median(speed) as med, arg_max(speed, t) as last, max(t) as last_t,
                                 arg_max(speed, t, 3) as top3, count(*)::smallint as n from snaps group by all)
                    to '{k15}.part' (format parquet)""")
        con.sql(f"""copy (select * exclude (top3), top3[2] as snap_2, top3[3] as snap_3
                          from read_parquet('{k15}.part')) to '{k15}' (format parquet)""")
        Path(f"{k15}.part").unlink()
        log(f"  {m}: 15-min tables written")


def s7_points(con) -> None:
    """S7 rain at the grid points within S7_RADIUS_M of a segment midpoint, for MONTHS."""
    seg = pd.read_parquet(OUT / "segments.parquet")
    grid = con.sql(f"""select distinct latitude, longitude from read_parquet('{L1}/s7/{MONTHS[-1]}.parquet')
                       where updated = (select min(updated) from read_parquet('{L1}/s7/{MONTHS[-1]}.parquet'))""").df()
    gx, gy = Transformer.from_crs(4326, 2326, always_xy=True).transform(grid.longitude.astype(float).values,
                                                                         grid.latitude.astype(float).values)
    tree = cKDTree(np.c_[gx, gy])
    near = [(s, grid.latitude[j], grid.longitude[j], float(np.hypot(gx[j] - x, gy[j] - y)))
            for s, x, y, js in zip(seg.seg, seg.x, seg.y, tree.query_ball_point(np.c_[seg.x, seg.y], S7_RADIUS_M))
            for j in js]
    near = pd.DataFrame(near, columns=["seg", "lat", "lon", "dist"])
    _, nearest = tree.query(np.c_[seg.x, seg.y])
    near = pd.concat([near, pd.DataFrame({"seg": seg.seg, "lat": grid.latitude.values[nearest],
                                          "lon": grid.longitude.values[nearest], "dist": 0.0})]
                     ).sort_values("dist").drop_duplicates(["seg", "lat", "lon"])
    near.to_parquet(OUT / "s7_near.parquet", index=False)
    con.register("pts", near[["lat", "lon"]].drop_duplicates())
    for m in MONTHS:
        path = OUT / f"s7_{m}.parquet"
        if path.exists():
            continue
        con.sql(f"""copy (select s.latitude as lat, s.longitude as lon, strptime(s.updated, '%Y%m%d%H%M') as issued_at,
                                 strptime(s.ending, '%Y%m%d%H%M') as period_to, cast(s.rainfall as double) as rain
                          from read_parquet('{L1}/s7/{m}.parquet') s
                          semi join pts p on p.lat = s.latitude and p.lon = s.longitude) to '{path}' (format parquet)""")
        n = con.sql(f"select count(*) from read_parquet('{path}')").fetchall()[0][0]
        log(f"  S7 {m}: {n:,} rows at {len(near[['lat', 'lon']].drop_duplicates())} grid points")


def tables() -> None:
    con = connect()
    segments(con)
    slot_tables(con)
    ews_tables(con)
    s7_points(con)
    network(con)
    log("tables done")


# --- Calendar and storm days ------------------------------------------------------------------

def calendar(con) -> pd.DataFrame:
    days = pd.DataFrame({"date": pd.date_range("2024-03-20", "2025-11-10", freq="D")})
    hol = set(pd.to_datetime(con.sql(f"select date from read_parquet('{L2}/s6/holidays_clean.parquet')").df().date))
    days["holiday"] = days.date.isin(hol).astype(int)
    dow = days.date.dt.dayofweek
    days["day_type"] = np.where((days.holiday == 1) | (dow == 6), "sunday_holiday",
                                np.where(dow == 5, "saturday", "weekday"))
    rest = (days.day_type != "weekday").to_numpy()
    days["next_rest"] = np.r_[rest[1:], False].astype(int)
    days["prev_rest"] = np.r_[False, rest[:-1]].astype(int)
    block = (rest != np.r_[False, rest[:-1]]).cumsum()
    days["rest_run"] = np.where(rest, pd.Series(rest).groupby(block).transform("size"), 0)
    rain = con.sql(f"""select cast(period_to - interval 1 minute as date) as date, max((low + high) / 2) as rain_max
                       from read_parquet('{L2}/s3/rain_clean.parquet') group by 1""").df()
    days = days.merge(rain.assign(date=pd.to_datetime(rain.date)), on="date", how="left")

    def covered(df: pd.DataFrame) -> set:
        return {d for a, b in zip(df.period_from, df.period_to)
                for d in pd.date_range(a.normalize(), (b - pd.Timedelta(seconds=1)).normalize(), freq="D")}

    warn = covered(con.sql(f"select * from read_parquet('{L2}/s4/rain_clean.parquet')").df())
    tc = con.sql(f"select * from read_parquet('{L2}/s5/tc_clean.parquet')").df()
    tc8 = covered(tc[tc.signal.astype(int) >= TC_MAX])
    days["month"] = days.date.dt.strftime("%Y%m")
    days["tc8"] = days.date.isin(tc8)
    days["storm"] = ((days.rain_max >= RAIN_HEAVY) | days.date.isin(warn)) & ~days.tc8
    # Sampled other days: a fixed pseudo-random draw per date (independent of the date range).
    u = (days.date.map(pd.Timestamp.toordinal).to_numpy() * 2654435761 + SEED) % 2**32 / 2**32
    days["sample"] = ~days.storm & ~days.tc8 & (u < NONSTORM_SHARE)
    inside = days.month.isin(MONTHS)
    days["use"] = inside & (days.storm | days["sample"])
    days["base_day"] = days.month.isin(TRAIN_MONTHS) & ~days.storm & ~days.tc8 & ~days["sample"]
    days["event"] = (days.storm & inside).astype(int).diff().fillna(0).eq(1).cumsum() * days.storm
    for m in MONTHS:
        d = days[days.month == m]
        log(f"days {m}: storm {int(d.storm.sum())}, sampled other {int(d['sample'].sum())}, "
            f"baseline {int(d.base_day.sum())}, TC 8+ {int(d.tc8.sum())}")
    return days


def warnings(con, ts: pd.Series) -> pd.DataFrame:
    """Rainstorm warning level at T and minutes since the warning episode began (0 if none)."""
    s4 = con.sql(f"select * from read_parquet('{L2}/s4/rain_clean.parquet') order by period_from").df()
    s4["level"] = s4.colour.map({"A": 1, "R": 2, "B": 3})
    s4["episode"] = (s4.period_from > s4.period_to.shift().cummax()).cumsum()
    s4["episode_start"] = s4.groupby("episode").period_from.transform("min")
    out = pd.DataFrame({"T": np.sort(ts.unique())})
    out["warn_level"], out["warn_minutes"] = 0, 0.0
    for r in s4.itertuples():
        on = (out["T"] >= r.period_from) & (out["T"] < r.period_to)
        out.loc[on, "warn_level"] = np.maximum(out.loc[on, "warn_level"], r.level)
        out.loc[on, "warn_minutes"] = (out.loc[on, "T"] - r.episode_start).dt.total_seconds() / 60
    return out


def sun_elevation(ts: pd.Series, lat: float = 22.32, lon: float = 114.17) -> np.ndarray:
    """Solar elevation (degrees) at Hong Kong for HKT times (NOAA approximation)."""
    utc = ts - pd.Timedelta(hours=8)
    doy = utc.dt.dayofyear.to_numpy()
    hour = (utc.dt.hour + utc.dt.minute / 60).to_numpy()
    g = 2 * np.pi / 365 * (doy - 1 + (hour - 12) / 24)
    decl = (0.006918 - 0.399912 * np.cos(g) + 0.070257 * np.sin(g) - 0.006758 * np.cos(2 * g)
            + 0.000907 * np.sin(2 * g) - 0.002697 * np.cos(3 * g) + 0.00148 * np.sin(3 * g))
    eqt = 229.18 * (0.000075 + 0.001868 * np.cos(g) - 0.032077 * np.sin(g) - 0.014615 * np.cos(2 * g)
                    - 0.040849 * np.sin(2 * g))
    ha = np.radians((hour * 60 + eqt + 4 * lon) / 4 - 180)
    la = np.radians(lat)
    return np.degrees(np.arcsin(np.sin(la) * np.sin(decl) + np.cos(la) * np.cos(decl) * np.cos(ha)))


# --- Features ----------------------------------------------------------------------------------

def _files(prefix: str, months) -> str:
    """SQL list of the existing OUT/<prefix>_<month>.parquet files of `months`."""
    paths = [f"'{OUT / f'{prefix}_{m}.parquet'}'" for m in months if (OUT / f"{prefix}_{m}.parquet").exists()]
    return "[" + ", ".join(paths) + "]"


def _near_months(month: str) -> list[str]:
    """The month and the one before it (lags, yesterday, last week, 7-day reference), if processed."""
    prev = (pd.Period(f"{month[:4]}-{month[4:]}", "M") - 1).strftime("%Y%m")
    return [m for m in (prev, month) if m in MONTHS]


def baselines() -> None:
    """Once per data set: normal speed (median of the baseline days per segment x day type x time of
    day, >= 3 days, else per segment x time of day), slow prior, dry spread and free-flow speed (85 %
    of 00:00-05:00), all from the baseline days of TRAIN_MONTHS -> OUT/{base,prior,spread,ff}.parquet."""
    if all((OUT / f"{t}.parquet").exists() for t in ("base", "prior", "spread", "ff")):
        return
    con = connect()
    cal = calendar(con)
    con.register("cal_df", cal)
    con.sql(f"""create table bm as select m.seg, m.speed, (hour(m.slot) * 60 + minute(m.slot))::smallint as sod,
                       c.day_type
                from read_parquet({_files('m15', TRAIN_MONTHS)}) m join cal_df c on c.date = cast(m.slot as date)
                where c.base_day and m.n >= {MIN_SNAPS}""")
    con.sql("""create table b1 as select seg, day_type, sod, median(speed) as normal from bm group by all
               having count(*) >= 3""")
    con.sql("create table b2 as select seg, sod, median(speed) as normal from bm group by all")
    con.sql("""create table base as
        select b2.seg, dt.day_type, b2.sod, coalesce(b1.normal, b2.normal) as normal
        from b2 cross join (values ('weekday'), ('saturday'), ('sunday_holiday')) dt(day_type)
        left join b1 on b1.seg = b2.seg and b1.day_type = dt.day_type and b1.sod = b2.sod""")
    con.sql(f"""create table prior as select bm.seg, bm.day_type, bm.sod,
                       avg((bm.speed < {SLOW} * b.normal)::int) as slow_prior
                from bm join base b using (seg, day_type, sod) group by all""")
    con.sql("create table ff as select seg, quantile_cont(speed, 0.85) as freeflow from bm where sod < 300 group by seg")
    con.sql("""create table spread as
        select bm.seg, bm.day_type, bm.sod,
               quantile_cont(bm.speed / b.normal, 0.75) - quantile_cont(bm.speed / b.normal, 0.25) as dry_spread
        from bm join base b using (seg, day_type, sod) group by all""")
    for t in ("base", "prior", "spread", "ff"):
        con.sql(f"copy {t} to '{OUT / f'{t}.parquet'}' (format parquet)")
    log(f"baselines: {con.sql('select count(distinct seg) from base').fetchall()[0][0]} segments, "
        f"{int(cal[cal.month.isin(TRAIN_MONTHS)].base_day.sum())} baseline days")


def _base_tables(con, months=None) -> pd.DataFrame:
    """Tables cal, m15, k15 (of `months`, default MONTHS) and base, prior, spread, ff (from baselines())."""
    baselines()
    months = MONTHS if months is None else months
    cal = calendar(con)
    con.register("cal_df", cal)
    con.sql("create table cal as select * from cal_df")
    con.sql(f"""create table m15 as select seg, slot, speed, cast(slot as date) as d,
                       (hour(slot) * 60 + minute(slot))::smallint as sod
                from read_parquet({_files('m15', months)}) where n >= {MIN_SNAPS}""")
    con.sql(f"create table k15 as select * from read_parquet({_files('k15', months)})")
    for t in ("base", "prior", "spread", "ff"):
        con.sql(f"create table {t} as select * from read_parquet('{OUT / f'{t}.parquet'}')")
    return cal


def features(horizon: int) -> Path:
    """Feature rows of ROW_MONTHS, one Parquet file per target month in OUT/features_h<H>/."""
    if horizon % SLOT:
        raise ValueError(f"horizon must be a multiple of {SLOT}")
    d = OUT / f"features_h{horizon}"
    d.mkdir(parents=True, exist_ok=True)
    for m in ROW_MONTHS:
        if not (d / f"{m}.parquet").exists():
            _month_features(horizon, m, d / f"{m}.parquet")
    return d


def _load(horizon: int, months, columns=None, frac: float | None = None) -> pd.DataFrame:
    d = features(horizon)
    parts = []
    for m in months:
        df = pd.read_parquet(d / f"{m}.parquet", columns=columns)
        parts.append(df.sample(frac=frac, random_state=SEED) if frac else df)
    return pd.concat(parts, ignore_index=True)


def _month_features(horizon: int, month: str, path: Path) -> None:
    con = connect()
    start = clock.time()
    near = _near_months(month)
    _base_tables(con, near)
    # Recent reference: median, min and max of the previous 7 days, same slot, workday vs rest day.
    con.sql("""create table r7 as
        select seg, slot, median(speed) over w as ref7, min(speed) over w as ref7_lo, max(speed) over w as ref7_hi
        from (select m.*, (c.day_type <> 'weekday')::int as grp from m15 m join cal c on c.date = m.d)
        window w as (partition by seg, sod, grp order by slot
                     range between interval 7 day preceding and interval 1 day preceding)""")
    log(f"baselines done ({clock.time() - start:.0f} s)")
    con.sql(f"""create table g as
        select m.seg, m.slot, m.speed as target, m.sod as slot_of_day, c.month, c.storm, c.event, c.day_type,
               c.holiday, c.next_rest, c.prev_rest, c.rest_run,
               m.slot - interval {horizon} minute as s, m.slot - interval {horizon - SLOT} minute as T
        from m15 m join cal c on c.date = m.d where c.use and m.sod >= {FIRST_SLOT} and c.month = '{month}'""")
    con.sql("""create table kdev as
        select k.seg, k.kslot, k.med / b.normal as dev
        from k15 k join cal c on c.date = cast(k.kslot as date)
        join base b on b.seg = k.seg and b.day_type = c.day_type and b.sod = hour(k.kslot) * 60 + minute(k.kslot)
        where k.n >= 2 and (k.kslot in (select distinct s from g)
                            or k.kslot in (select distinct s - interval 30 minute from g))""")
    seg = pd.read_parquet(OUT / "segments.parquet")
    # Same road: segments with the same S12 street name (both directions; direction comes with batch 2).
    con.register("road_df", seg.loc[seg.road_name.str.strip() != "", ["seg", "road_name"]])
    con.sql("""create table roadf as select r.road_name, k.kslot, sum(k.dev) as s, count(*) as n, min(k.dev) as mn
               from road_df r join kdev k on k.seg = r.seg group by all""")
    _, idx = cKDTree(np.c_[seg.x, seg.y]).query(np.c_[seg.x, seg.y], k=NEIGHBOURS + 1)
    con.register("nb_df", pd.DataFrame({"seg": np.repeat(seg.seg.values, NEIGHBOURS),
                                        "nb": seg.seg.values[idx[:, 1:]].ravel()}))
    con.sql(f"""create table nbf as select n.seg, k.kslot, avg(k.dev) as nb_dev_mean, min(k.dev) as nb_dev_min,
                       avg((k.dev < {CONGESTED})::int) as nb_cong_share
                from nb_df n join kdev k on k.seg = n.nb group by all""")
    con.sql(f"""create table terr as select kslot, avg(dev) as terr_dev_mean,
                       avg((dev < {CONGESTED})::int) as terr_cong_share from kdev group by kslot""")
    # Area around the segment: 3 x 3 cells of AREA_CELL_M.
    con.register("cell_df", pd.DataFrame({"seg": seg.seg, "cx": (seg.x // AREA_CELL_M).astype(int),
                                          "cy": (seg.y // AREA_CELL_M).astype(int)}))
    con.sql(f"""create table cellf as select c.cx, c.cy, k.kslot, sum((k.dev < {CONGESTED})::int) as cong, count(*) as n
                from kdev k join cell_df c using (seg) group by all""")
    con.sql("""create table blockf as
        select c.cx + dx as cx, c.cy + dy as cy, c.kslot, sum(c.cong) as cong, sum(c.n) as n
        from cellf c cross join (select * from range(-1, 2) a(dx), range(-1, 2) b(dy)) group by all""")
    con.sql(f"create table e15 as select * from read_parquet({_files('e15', near)})")
    con.sql(f"create table netp as select * from read_parquet('{OUT}/net_pairs.parquet')")
    con.sql(f"""create table dnf as
        select p.seg, k.kslot,
               min(k.dev) filter (where p.dist_m <= 1000) as dn1_min, avg(k.dev) filter (where p.dist_m <= 1000) as dn1_mean,
               min(k.dev) filter (where p.dist_m > 1000) as dn3_min, avg(k.dev) filter (where p.dist_m > 1000) as dn3_mean,
               avg((k.dev < {CONGESTED})::int) as cong_share, min(p.dist_m) filter (where k.dev < {CONGESTED}) as cong_dist,
               count(*) as n
        from netp p join kdev k on k.seg = p.nb where p.dir = 'down' group by all""")
    con.sql("""create table upf as
        select p.seg, k.kslot, min(k.dev) as up1_min, avg(k.dev) as up1_mean
        from netp p join kdev k on k.seg = p.nb where p.dir = 'up' and p.dist_m <= 1000 group by all""")
    log(f"neighbours done ({clock.time() - start:.0f} s)")
    s7_features(con, horizon, near)
    log(f"S7 done ({clock.time() - start:.0f} s)")
    ts = con.sql("select distinct T from g").df()["T"]
    con.register("warn_df", warnings(con, ts))
    lags = "\n".join(f"left join k15 k{k} on k{k}.seg = g.seg and k{k}.kslot = g.s - interval {SLOT * k} minute"
                     for k in range(LAGS))
    con.sql(f"""copy (
        select g.seg, g.slot, g.T, g.month, g.storm, g.event, g.target, g.slot_of_day, g.day_type, g.holiday,
               g.next_rest, g.prev_rest, g.rest_run,
               {', '.join(f'k{k}.med::float as spd_{k}' for k in range(LAGS))},
               k0.last::float as last_snap, (epoch(g.T - k0.last_t) / 60)::float as last_age,
               k0.snap_2::float as snap_2, k0.snap_3::float as snap_3, sp.dry_spread::float as dry_spread,
               rt.ref7_lo::float as ref7_lo, rt.ref7_hi::float as ref7_hi, nb30.nb_dev_mean::float as nb_dev_mean_30,
               kd0.dev::float as dev_self, rf0.s::float as road_s, rf0.n::smallint as road_cnt,
               rf0.mn::float as road_dev_min, (rf2.s / rf2.n)::float as road_mean_30,
               y2.speed::float as spd_yday_now, lw2.speed::float as spd_lastweek_now,
               s7.s7_wet_minutes_3h, s7.s7_rain_24h,
               {', '.join(f'e{k}.np::float as e{k}_n, e{k}.sx::float as e{k}_sx, e{k}.sxx::float as e{k}_sxx, '
                          f'e{k}.sp::float as e{k}_sp, e{k}.spp::float as e{k}_spp, e{k}.sxp::float as e{k}_sxp'
                          for k in range(4))},
               (ab0.cong / ab0.n)::float as area_cong_share, ((ab0.cong / ab0.n) - (ab2.cong / ab2.n))::float
                   as area_cong_growth, ab0.n::float as area_n,
               dn0.dn1_min::float as dn1_dev_min, dn0.dn1_mean::float as dn1_dev_mean, dn0.dn3_min::float as dn3_dev_min,
               dn0.dn3_mean::float as dn3_dev_mean, dn0.cong_share::float as dn_cong_share,
               coalesce(dn0.cong_dist, {NET_KM * 1000 + 1000})::float as dn_cong_dist,
               (dn0.dn1_mean - dn2.dn1_mean)::float as dn1_trend, coalesce(dn0.n, 0)::float as dn_n,
               up0.up1_min::float as up1_dev_min, up0.up1_mean::float as up1_dev_mean,
               coalesce(k0.n, 0)::smallint as n_snap_0,
               bt.normal::float as normal_target, bn.normal::float as normal_now,
               y.speed::float as spd_yday, lw.speed::float as spd_lastweek,
               s7.s7_target, s7.s7_area, s7.s7_next, s7.s7_lead, s7.s7_now, s7.s7_sum_2h, s7.s7_past_1h,
               s7.s7_trend, s7.s7_terr_max,
               nbf.nb_dev_mean::float as nb_dev_mean, nbf.nb_dev_min::float as nb_dev_min,
               nbf.nb_cong_share::float as nb_cong_share,
               pr.slow_prior::float as slow_prior, rt.ref7::float as ref7_target, rn.ref7::float as ref7_now,
               terr.terr_dev_mean::float as terr_dev_mean, terr.terr_cong_share::float as terr_cong_share,
               w.warn_level, w.warn_minutes::float as warn_minutes, ff.freeflow::float as freeflow
        from g
        {lags}
        join cal cn on cn.date = cast(g.s as date)
        left join base bt on bt.seg = g.seg and bt.day_type = g.day_type and bt.sod = g.slot_of_day
        left join base bn on bn.seg = g.seg and bn.day_type = cn.day_type and bn.sod = hour(g.s) * 60 + minute(g.s)
        left join m15 y on y.seg = g.seg and y.slot = g.slot - interval 1 day
        left join m15 lw on lw.seg = g.seg and lw.slot = g.slot - interval 7 day
        left join s7seg s7 on s7.seg = g.seg and s7.T = g.T
        left join nbf on nbf.seg = g.seg and nbf.kslot = g.s
        left join prior pr on pr.seg = g.seg and pr.day_type = g.day_type and pr.sod = g.slot_of_day
        left join r7 rt on rt.seg = g.seg and rt.slot = g.slot
        left join r7 rn on rn.seg = g.seg and rn.slot = g.s
        left join terr on terr.kslot = g.s
        left join warn_df w on w.T = g.T
        left join ff on ff.seg = g.seg
        left join spread sp on sp.seg = g.seg and sp.day_type = g.day_type and sp.sod = g.slot_of_day
        left join nbf nb30 on nb30.seg = g.seg and nb30.kslot = g.s - interval 30 minute
        left join kdev kd0 on kd0.seg = g.seg and kd0.kslot = g.s
        left join road_df rd on rd.seg = g.seg
        left join roadf rf0 on rf0.road_name = rd.road_name and rf0.kslot = g.s
        left join roadf rf2 on rf2.road_name = rd.road_name and rf2.kslot = g.s - interval 30 minute
        left join m15 y2 on y2.seg = g.seg and y2.slot = g.s - interval 1 day
        left join m15 lw2 on lw2.seg = g.seg and lw2.slot = g.s - interval 7 day
        {chr(10).join(f"left join e15 e{k} on e{k}.seg = g.seg and e{k}.kslot = g.s - interval {SLOT * k} minute" for k in range(4))}
        left join cell_df ce on ce.seg = g.seg
        left join blockf ab0 on ab0.cx = ce.cx and ab0.cy = ce.cy and ab0.kslot = g.s
        left join blockf ab2 on ab2.cx = ce.cx and ab2.cy = ce.cy and ab2.kslot = g.s - interval 30 minute
        left join dnf dn0 on dn0.seg = g.seg and dn0.kslot = g.s
        left join dnf dn2 on dn2.seg = g.seg and dn2.kslot = g.s - interval 30 minute
        left join upf up0 on up0.seg = g.seg and up0.kslot = g.s
        where bt.normal is not null
    ) to '{TMP / f"features_{month}.parquet"}' (format parquet)""")
    log(f"joined ({clock.time() - start:.0f} s)")
    df = pd.read_parquet(TMP / f"features_{month}.parquet")
    recent = df[["spd_0", "spd_1", "spd_2", "spd_3"]]
    df["spd_trend"] = df.spd_0 - df.spd_2
    df["spd_min_1h"] = recent.min(axis=1)
    df["spd_std_1h"] = recent.std(axis=1)
    df["slots_seen"] = recent.notna().sum(axis=1)
    df["dev_0"] = df.spd_0 / df.normal_now
    df["dev_last"] = df.last_snap / df.normal_now
    df["dev_ref7"] = df.spd_0 / df.ref7_now
    df["dev_free"] = df.spd_0 / df.freeflow
    slow = np.column_stack([(df[f"spd_{k}"] < SLOW * df.normal_now).to_numpy() for k in range(LAGS)])
    df["slow_run"] = np.where(slow.all(axis=1), LAGS, slow.argmin(axis=1))
    angle = 2 * np.pi * df.slot_of_day / (24 * 60)
    df["tod_sin"], df["tod_cos"] = np.sin(angle), np.cos(angle)
    df["is_peak"] = ((df.day_type == "weekday") & (df.slot_of_day.between(420, 599)
                                                   | df.slot_of_day.between(1020, 1199))).astype(int)
    df["sun_elev"] = sun_elevation(df["T"])
    # Batch 1b.
    snaps = df[["last_snap", "snap_2", "snap_3"]].to_numpy()
    w = np.array([0.5, 0.3, 0.2])
    df["snap_ewm"] = np.nansum(snaps * w, axis=1) / (~np.isnan(snaps) * w).sum(axis=1)  # nan if no snapshot
    df["snap_accel"] = (df.last_snap - df.snap_2) - (df.snap_2 - df.snap_3)
    df["dev_ewm"] = df.snap_ewm / df.normal_now
    for k in range(1, LAGS):
        df[f"dev_{k}"] = df[f"spd_{k}"] / df.normal_now
    df["dev_yday"] = df.spd_yday / df.normal_target
    df["dev_lastweek"] = df.spd_lastweek / df.normal_target
    own = df.dev_self.notna() & df.road_cnt.notna()  # the segment itself is in its road's count
    df["road_n"] = (df.road_cnt.fillna(0) - own).astype(float)
    df["road_dev_mean"] = (df.road_s - df.dev_self.fillna(0)) / df.road_n.where(df.road_n > 0)
    df["road_trend"] = df.road_s / df.road_cnt - df.road_mean_30
    df["rain_x_peak"] = df.s7_sum_2h * df.is_peak
    df["nb_trend"] = df.nb_dev_mean - df.nb_dev_mean_30
    df["yday_change"] = (df.spd_yday - df.spd_yday_now) / df.normal_target
    df["lastweek_change"] = (df.spd_lastweek - df.spd_lastweek_now) / df.normal_target
    df["ref7_min"] = df.ref7_lo / df.normal_target
    df["ref7_range"] = (df.ref7_hi - df.ref7_lo) / df.normal_target
    df = df.drop(columns=["dev_self", "road_s", "road_cnt", "road_mean_30", "nb_dev_mean_30", "spd_yday_now",
                          "spd_lastweek_now", "ref7_lo", "ref7_hi"])
    # Batch 1c: pooled snapshot statistics over known slots 0-3 (last hour) and 0-1 vs 2-3.
    def pooled(ks):
        s = {c: sum(df[f"e{k}_{c}"].fillna(0) for k in ks) for c in ("n", "sx", "sxx", "sp", "spp", "sxp")}
        n = s["n"].where(s["n"] >= 3)
        mx, mp = s["sx"] / n, s["sp"] / n
        vx, vp = s["sxx"] / n - mx ** 2, s["spp"] / n - mp ** 2
        return vx.clip(lower=0), (s["sxp"] / n - mx * mp) / np.sqrt((vx * vp).where(vx * vp > 1e-9))
    var_1h, ac1 = pooled(range(4))
    var_new, _ = pooled((0, 1))
    var_old, _ = pooled((2, 3))
    df["snap_cv_1h"] = np.sqrt(var_1h) / df.normal_now
    df["snap_ac1_1h"] = ac1.clip(-1, 1)
    df["var_rise"] = np.log((var_new + 1) / (var_old + 1))
    df = df.drop(columns=[f"e{k}_{c}" for k in range(4) for c in ("n", "sx", "sxx", "sp", "spp", "sxp")])
    # Nothing after the forecast time: S7 issue lag and S11 snapshot lag.
    if (df.s7_lead < horizon - SLOT / 2 + S7_LAG - 1e-6).any():
        raise ValueError("an S7 issue is used less than S7_LAG before the forecast time")
    if (df.last_age < S11_LAG - 1e-6).any():
        raise ValueError("an S11 snapshot is used less than S11_LAG before the forecast time")
    df["ratio"] = df.target / df.normal_target
    df["level"] = np.select([df.ratio < CONGESTED, df.ratio < SLOW], [2, 1], 0)
    df.to_parquet(path, index=False)
    log(f"features h{horizon} {month}: {len(df):,} rows, {df.seg.nunique()} segments ({clock.time() - start:.0f} s)")


def s7_features(con, horizon: int, months=None) -> None:
    """Table s7seg (seg, T): S7 features from the latest issue at least S7_LAG before T, at the
    segment's nearest grid point (s7_area: maximum within S7_RADIUS_M)."""
    con.sql(f"create table s7 as select * from read_parquet({_files('s7', MONTHS if months is None else months)})")
    con.sql(f"create table near as select * from read_parquet('{OUT}/s7_near.parquet')")
    con.sql("create table nearest as select seg, arg_min(lat, dist) as lat, arg_min(lon, dist) as lon from near group by seg")
    con.sql("create table issues as select distinct issued_at from s7")
    con.sql(f"""create table tw as
        with t as (select distinct T, T + interval {horizon} minute - interval 450 second as mid from g),
             a as (select t.*, i.issued_at from t asof join issues i on i.issued_at <= t.T - interval {S7_LAG} minute),
             b as (select a.*, p.issued_at as prev_issue from a asof join issues p on p.issued_at < a.issued_at)
        select *, epoch(mid - issued_at) / 60 as s7_lead,
               issued_at + to_minutes(cast(30 * ceil(epoch(mid - issued_at) / 1800) as int)) as pto,
               prev_issue + to_minutes(cast(30 * ceil(epoch(mid - prev_issue) / 1800) as int)) as pto_prev from b""")
    con.sql("""create table pf as
        select s.lat, s.lon, tw.T,
               max(case when s.period_to = tw.pto then s.rain end) as target,
               max(case when s.period_to = tw.pto + interval 30 minute then s.rain end) as nxt,
               max(case when s.period_to = tw.issued_at + interval 30 minute then s.rain end) as now,
               sum(s.rain) as sum2h
        from tw join s7 s on s.issued_at = tw.issued_at group by all""")
    con.sql("""create table pp as select s.lat, s.lon, tw.T, s.rain as prev_target
               from tw join s7 s on s.issued_at = tw.prev_issue and s.period_to = tw.pto_prev""")
    con.sql("create table first as select lat, lon, issued_at, rain from s7 where period_to = issued_at + interval 30 minute")
    con.sql(f"""create table ph as select f.lat, f.lon, t.T, 2 * avg(f.rain) as past
                from (select distinct T from tw) t join first f
                  on f.issued_at > t.T - interval {60 + S7_LAG} minute and f.issued_at <= t.T - interval {S7_LAG} minute
                group by all""")
    # Rain history from the first (0-30 min) window of each issue, cumulated per grid point: wet minutes
    # in the last 3 h (issues with rain x 12 min) and rain in the last 24 h (sum x 12 / 30 mm; issues
    # missing from the archive make both a little low).
    con.sql("""create table fcum as select lat, lon, issued_at, sum(rain) over w as cum, sum((rain > 0)::int) over w as wet
               from first window w as (partition by lat, lon order by issued_at)""")
    con.sql("create table hc as select p.lat, p.lon, t.T from (select distinct T from tw) t cross join (select distinct lat, lon from first) p")
    for name, back in (("h0", 0), ("h3", 180), ("h24", 1440)):
        con.sql(f"""create table {name} as select h.lat, h.lon, h.T, f.cum, f.wet from hc h
                    asof left join fcum f on f.lat = h.lat and f.lon = h.lon
                    and f.issued_at <= h.T - interval {S7_LAG + back} minute""")
    con.sql("""create table hist as
        select h0.lat, h0.lon, h0.T, (h0.wet - coalesce(h3.wet, 0)) * 12 as wet_minutes_3h,
               (h0.cum - coalesce(h24.cum, 0)) * 12 / 30 as rain_24h
        from h0 join h3 using (lat, lon, T) join h24 using (lat, lon, T)""")
    con.sql("create table tm as select T, max(target) as terr_max from pf group by T")
    con.sql("""create table s7seg as
        select n.seg, pf.T, pf.target::float as s7_target, pf.nxt::float as s7_next, pf.now::float as s7_now,
               pf.sum2h::float as s7_sum_2h, (pf.target - pp.prev_target)::float as s7_trend,
               ph.past::float as s7_past_1h, tw.s7_lead::float as s7_lead, tm.terr_max::float as s7_terr_max,
               ar.s7_area::float as s7_area, hi.wet_minutes_3h::float as s7_wet_minutes_3h,
               hi.rain_24h::float as s7_rain_24h
        from nearest n join pf on pf.lat = n.lat and pf.lon = n.lon
        join tw on tw.T = pf.T join tm on tm.T = pf.T
        left join hist hi on hi.lat = n.lat and hi.lon = n.lon and hi.T = pf.T
        left join pp on pp.lat = n.lat and pp.lon = n.lon and pp.T = pf.T
        left join ph on ph.lat = n.lat and ph.lon = n.lon and ph.T = pf.T
        left join (select a.seg, p.T, max(p.target) as s7_area from near a
                   join pf p on p.lat = a.lat and p.lon = a.lon group by all) ar on ar.seg = n.seg and ar.T = pf.T""")


# --- Model and evaluation ---------------------------------------------------------------------

def _x(df: pd.DataFrame) -> pd.DataFrame:
    x = df[FEATURES].copy()
    x["day_type"] = pd.Categorical(x.day_type, categories=["weekday", "saturday", "sunday_holiday"])
    return x


def _group(df: pd.DataFrame) -> pd.Series:
    """Report groups by the segment's free-flow speed (a road-type stand-in until S12 attributes)."""
    return pd.cut(df.freeflow, [-np.inf, 40, 70, np.inf], labels=["slow road (<40)", "mid (40-70)", "fast road (>=70)"])


def _scores(d: pd.DataFrame) -> dict:
    err = lambda p: np.abs(p - d.target)  # noqa: E731
    pct = lambda p: float((err(p) / d.normal_target).mean() * 100)  # noqa: E731
    persist = d.spd_0.fillna(d.last_snap).fillna(d.normal_target)
    inside = (d.target >= d.q10) & (d.target <= d.q90)
    width = (d.q90 - d.q10) / d.normal_target
    out = {"slots": int(len(d)),
           "mae_kmh": {"model": float(err(d.q50).mean()), "persistence": float(err(persist).mean()),
                       "normal": float(err(d.normal_target).mean()),
                       "ref7": float(err(d.ref7_target.fillna(d.normal_target)).mean())},
           "mae_pct_of_normal": {"model": pct(d.q50), "persistence": pct(persist), "normal": pct(d.normal_target)},
           "interval_80_coverage": float(inside.mean()),
           "share_width_le_20pct": float((width <= WIDTH_GOAL).mean()),
           "median_width_pct": float(width.median() * 100)}
    y = (d.level >= 1).to_numpy()
    p = (d.p_slow + d.p_congested).to_numpy()
    out["slow_or_congested_share"] = float(y.mean())
    out["confident_slow"] = {}
    for t in (0.5, 0.7, 0.8, 0.9):
        hit = p >= t
        out["confident_slow"][str(t)] = {
            "alerts": int(hit.sum()), "precision": float(y[hit].mean()) if hit.any() else None,
            "recall": float((hit & y).sum() / max(y.sum(), 1))}
    sure = d.p_normal.to_numpy() >= 0.95
    out["confident_normal_0.95"] = {"share": float(sure.mean()),
                                    "precision": float((~y[sure]).mean()) if sure.any() else None}
    return out


def _pred_path(horizon: int, drop: str = DROP) -> Path:
    """Predictions on the scored rows (validation month, or the test months with S11_FINAL=1)."""
    return OUT / f"{'test' if FINAL else 'validation'}_h{horizon}{f'_no{drop}' if drop else ''}.parquet"


def run(horizon: int) -> None:
    train = _load(horizon, FIT_MONTHS, frac=TRAIN_SAMPLE)
    test = _load(horizon, EVAL_MONTHS)
    log(f"h{horizon}: train {len(train):,} rows, validate {len(test):,} rows")
    xt, xv = _x(train), _x(test)
    start = clock.time()
    for q in QUANTILES:
        m = lgb.LGBMRegressor(objective="quantile", alpha=q, **LGB_PARAMS).fit(xt, train.target)
        test[f"q{int(q * 100)}"] = m.predict(xv)
        log(f"  quantile {q} ({clock.time() - start:.0f} s)")
    qs = np.sort(test[["q10", "q50", "q90"]].to_numpy(), axis=1)  # no crossing
    test["q10"], test["q50"], test["q90"] = qs[:, 0], qs[:, 1], qs[:, 2]
    clf = lgb.LGBMClassifier(objective="multiclass", **LGB_PARAMS).fit(xt, train.level)
    proba = clf.predict_proba(xv)
    test["p_normal"], test["p_slow"], test["p_congested"] = proba[:, 0], proba[:, 1], proba[:, 2]
    log(f"  classifier ({clock.time() - start:.0f} s)")
    gain = clf.booster_.feature_importance("gain")
    gain = sorted(zip(FEATURES, (gain / gain.sum()).round(4).tolist()), key=lambda x: -x[1])
    change = (test.target - test.spd_0.fillna(test.normal_target)).abs() >= 0.15 * test.normal_target
    wet = (test.s7_now > 0) | (test.s7_target > 0) | (test.warn_level > 0)
    subsets = {"all": test.index == test.index, "storm days": test.storm.astype(bool), "wet at T": wet,
               "changing (>=15% of normal)": change}
    group = _group(test)
    out = {"horizon_minutes": horizon, "train_months": list(FIT_MONTHS), "validation_months": list(EVAL_MONTHS),
           "train_rows": int(len(train)), "validation_rows": int(len(test)),
           "segments": int(test.seg.nunique()), "features": FEATURES,
           "scores": {k: _scores(test[v]) for k, v in subsets.items()},
           "by_group_storm_days": {str(g): _scores(test[(group == g) & test.storm.astype(bool)])
                                   for g in group.cat.categories},
           "gain_rank": {f: [i + 1, g] for i, (f, g) in enumerate(gain)}}
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"forecast_s11{RUN_TAG}_h{horizon}.json").write_text(json.dumps(out, indent=1))
    test[["seg", "slot", "T", "storm", "target", "normal_target", "spd_0", "q10", "q50", "q90",
          "p_normal", "p_slow", "p_congested", "level"]].to_parquet(_pred_path(horizon), index=False)
    s = out["scores"]
    for k in s:
        print(f"{k:28s} MAE km/h model {s[k]['mae_kmh']['model']:.2f} persistence {s[k]['mae_kmh']['persistence']:.2f}"
              f" normal {s[k]['mae_kmh']['normal']:.2f} | cover {s[k]['interval_80_coverage']:.2f}"
              f" narrow {s[k]['share_width_le_20pct']:.2f} | P>=0.8 precision "
              f"{s[k]['confident_slow']['0.8']['precision']} recall {s[k]['confident_slow']['0.8']['recall']:.3f}")
    print("top features:", gain[:12])
    print("RUN_DONE", flush=True)


def describe(horizon: int) -> None:
    """Build the features (no model) and write one line per feature: non-null share and quantiles."""
    df = _load(horizon, ROW_MONTHS, columns=FEATURES + ["target", "level", "storm"], frac=TRAIN_SAMPLE)
    rows = []
    for c in FEATURES + ["target"]:
        v = df[c]
        if not pd.api.types.is_numeric_dtype(v):
            rows.append((c, float(v.notna().mean()), *[None] * 5))
            continue
        q = v.quantile([0.01, 0.25, 0.5, 0.75, 0.99]).round(3).tolist()
        rows.append((c, round(float(v.notna().mean()), 3), *q))
    out = pd.DataFrame(rows, columns=["feature", "non_null", "p01", "p25", "p50", "p75", "p99"])
    out.to_csv(RESULTS / f"forecast_s11{TAG}_h{horizon}_features.csv", index=False)
    print(out.to_string(index=False))
    print(f"rows {len(df):,}; level shares {df.level.value_counts(normalize=True).round(3).to_dict()}")
    print("DESCRIBE_DONE", flush=True)


NN_PERIODS = ((("2024-04-01", "2024-11-01"), ("2025-04-01", "2025-11-01")) if S11_SET == "14m"
              else (("2024-05-01", "2024-06-01"), ("2025-07-01", "2025-09-01")))
NN_KNN = 8


def export_nn() -> None:
    """Arrays for sequence / graph neural networks (same definitions as the LightGBM features):
    slots x segments, slot = 15-min grid of NN_PERIODS. For slot i (forecast time T = slot_i + 15 min):
      known_spd[i]   S11 median of the snapshots known in [slot_i, slot_i + 15) (time + S11_LAG), km/h
      target_spd[i]  S11 median measured in [slot_i, slot_i + 15) (>= MIN_SNAPS snapshots), km/h
      normal[i]      normal speed of slot_i (baseline days of the training months), km/h
      s7_now[i]      S7 first window (0-30 min) of the latest issue <= T - S7_LAG, nearest grid point
      s7_t15[i], s7_t30[i]  the same issue's window covering T + 7.5 min / T + 22.5 min
    A 15-min forecast made at slot i targets target_spd[i + 1], a 30-min one target_spd[i + 2]."""
    nn = OUT / "nn"
    nn.mkdir(parents=True, exist_ok=True)
    con = connect()
    baselines()
    cal = calendar(con)
    for t in ("base", "ff"):
        con.sql(f"create table {t} as select * from read_parquet('{OUT / f'{t}.parquet'}')")
    slots = pd.concat([pd.DataFrame({"slot": pd.date_range(a, b, freq="15min", inclusive="left"), "period": p})
                       for p, (a, b) in enumerate(NN_PERIODS)], ignore_index=True)
    slots["si"] = np.arange(len(slots))
    slots["date"] = slots.slot.dt.normalize()
    slots = slots.merge(cal[["date", "month", "day_type", "holiday", "storm", "use", "base_day"]], on="date", how="left")
    slots["sod"] = slots.slot.dt.hour * 60 + slots.slot.dt.minute
    slots["split"] = np.select([slots.month.isin(TRAIN_MONTHS), slots.month.isin(VAL_MONTHS),
                                slots.month.isin(TEST_MONTHS)], ["train", "val", "test"], "")
    seg = pd.read_parquet(OUT / "segments.parquet").sort_values("seg").reset_index(drop=True)
    seg["ni"] = np.arange(len(seg))
    con.register("slots_df", slots[["slot", "si", "day_type", "sod", "month"]])
    con.register("segs_df", seg[["seg", "ni"]])
    S, N = len(slots), len(seg)

    def fill(sql: str) -> np.ndarray:  # one month at a time ({m}), to keep the memory small
        a = np.full((S, N), np.nan, dtype=np.float32)
        for m in sorted(slots.month.dropna().unique()):
            if not (OUT / f"m15_{m}.parquet").exists():
                continue
            d = con.sql(sql.format(m=m, out=OUT)).df()
            a[d.si.to_numpy(), d.ni.to_numpy()] = d.v.to_numpy()
        return a

    arrays = {
        "known_spd": fill("""select s.si, g.ni, k.med as v from read_parquet('{out}/k15_{m}.parquet') k
                             join slots_df s on s.slot = k.kslot join segs_df g on g.seg = k.seg where k.n >= 2"""),
        "target_spd": fill(f"""select s.si, g.ni, m.speed as v from read_parquet('{{out}}/m15_{{m}}.parquet') m
                               join slots_df s on s.slot = m.slot join segs_df g on g.seg = m.seg
                               where m.n >= {MIN_SNAPS}"""),
        "normal": fill("""select s.si, g.ni, b.normal as v from slots_df s cross join segs_df g
                          join base b on b.seg = g.seg and b.day_type = s.day_type and b.sod = s.sod
                          where s.month = '{m}'"""),
    }
    log(f"NN export: traffic arrays {S} slots x {N} segments")
    # S7 per grid point and forecast time, then each segment's nearest point.
    con.sql(f"create table s7 as select * from read_parquet('{OUT}/s7_2*.parquet')")
    near = pd.read_parquet(OUT / "s7_near.parquet")
    nearest = near[near.dist == 0].drop_duplicates("seg").set_index("seg").loc[seg.seg]
    pts = nearest[["lat", "lon"]].drop_duplicates().reset_index(drop=True)
    pts["pi"] = np.arange(len(pts))
    con.register("pts_df", pts)
    con.sql("create table issues as select distinct issued_at from s7")
    con.sql(f"""create table tw as
        with t as (select si, slot + interval {SLOT} minute as T from slots_df),
             a as (select t.*, i.issued_at from t asof join issues i on i.issued_at <= t.T - interval {S7_LAG} minute)
        select si, issued_at,
               issued_at + to_minutes(cast(30 * ceil(epoch(T + interval 450 second - issued_at) / 1800) as int)) as p15,
               issued_at + to_minutes(cast(30 * ceil(epoch(T + interval 1350 second - issued_at) / 1800) as int)) as p30
        from a""")
    pv = con.sql("""select tw.si, p.pi,
                           max(case when s.period_to = tw.issued_at + interval 30 minute then s.rain end) as now,
                           max(case when s.period_to = tw.p15 then s.rain end) as t15,
                           max(case when s.period_to = tw.p30 then s.rain end) as t30
                    from tw join s7 s on s.issued_at = tw.issued_at
                    join pts_df p on p.lat = s.lat and p.lon = s.lon group by all""").df()
    col = nearest.merge(pts, on=["lat", "lon"], how="left").pi.to_numpy()
    for name in ("now", "t15", "t30"):
        a = np.full((S, len(pts)), np.nan, dtype=np.float32)
        a[pv.si.to_numpy(), pv.pi.to_numpy()] = pv[name].to_numpy()
        arrays[f"s7_{name}"] = a[:, col]
    np.savez_compressed(nn / "arrays.npz", **{k: v.astype(np.float16) for k, v in arrays.items()})
    seg = seg.merge(con.sql("select * from ff").df(), on="seg", how="left")
    seg.to_csv(nn / "segments.csv", index=False)
    slots.drop(columns=["date"]).to_csv(nn / "slots.csv", index=False)
    dist, idx = cKDTree(np.c_[seg.x, seg.y]).query(np.c_[seg.x, seg.y], k=NN_KNN + 1)
    pd.DataFrame({"src": np.repeat(seg.ni.values, NN_KNN), "dst": idx[:, 1:].ravel(),
                  "dist_m": dist[:, 1:].ravel()}).to_csv(nn / "edges_knn.csv", index=False)
    for k, v in arrays.items():
        log(f"  {k}: non-null {np.isfinite(v).mean():.3f}, median {np.nanmedian(v):.2f}")
    log(f"NN export written to {nn}")


def _recall_at(y: np.ndarray, score: np.ndarray, precision: float) -> tuple[float, int]:
    """Largest recall with precision >= `precision`, thresholds at the distinct score values (ties
    together); and the number of alerts there."""
    d = pd.DataFrame({"y": y, "s": score}).groupby("s").y.agg(["sum", "count"]).sort_index(ascending=False)
    tp, n = d["sum"].cumsum(), d["count"].cumsum()
    ok = (tp / n) >= precision
    if not ok.any():
        return 0.0, 0
    r = tp[ok] / y.sum()
    return float(r.max()), int(n[ok][r.idxmax()])


def _onset_terms(df: pd.DataFrame) -> pd.DataFrame:
    """The onset formula's inputs: the strongest precursors (training-month analysis) and batch 1c."""
    return pd.DataFrame({
        "slow_prior": df.slow_prior, "lastweek_change": df.lastweek_change, "yday_change": df.yday_change,
        "dev_0": df.dev_0, "dip": df.dev_ewm - df.dev_0, "nb_dev_min": df.nb_dev_min, "nb_trend": df.nb_trend,
        "nb_trend_abs": df.nb_trend.abs(), "rain_now": np.log1p(df.s7_now), "rain_area": np.log1p(df.s7_area),
        "rain_target": np.log1p(df.s7_target), "heavy_x_prior": (df.s7_now >= 5) * df.slow_prior,
        "warn_new": ((df.warn_minutes > 0) & (df.warn_minutes <= 60)).astype(float),
        "snap_cv_1h": df.snap_cv_1h, "snap_ac1_1h": df.snap_ac1_1h, "var_rise": df.var_rise,
        "area_cong_share": df.area_cong_share, "area_cong_growth": df.area_cong_growth,
        "is_peak": df.is_peak.astype(float), "rest_day": (df.day_type != "weekday").astype(float),
        "dark": (df.sun_elev < 0).astype(float), "dn1_dev_min": df.dn1_dev_min,
        "dn_congested_within_1km": (df.dn_cong_dist <= 1000).astype(float), "dn1_trend": df.dn1_trend},
        index=df.index).drop(columns=["rain_now", "rain_area", "rain_target", "heavy_x_prior", "warn_new"]
                             if DROP == "rain" else [])


def onset(horizon: int) -> None:
    """Onset normal -> congested (dev_0 >= SLOW now, target ratio < CONGESTED): one logistic formula
    fitted on the training months, scored on the validation month against LightGBM P(congested) and
    the arithmetic-average scores. Main metric: recall at 80 % precision."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score
    cols = ["seg", "slot", "month", "dev_0", "ratio", "dev_ewm", "slow_prior", "lastweek_change", "yday_change",
            "nb_dev_min", "nb_trend", "s7_now", "s7_area", "s7_target", "warn_minutes", "snap_cv_1h",
            "snap_ac1_1h", "var_rise", "area_cong_share", "area_cong_growth", "is_peak", "day_type", "sun_elev",
            "ref7_min", "dn1_dev_min", "dn_cong_dist", "dn1_trend"]
    df = pd.concat([_load(horizon, FIT_MONTHS, columns=cols, frac=min(1.0, 3 * TRAIN_SAMPLE)),
                    _load(horizon, EVAL_MONTHS, columns=cols)], ignore_index=True)
    df = df[df.dev_0 >= SLOW]
    df["y"] = (df.ratio < CONGESTED).astype(int)
    tr = df[df.month.isin(FIT_MONTHS)]
    tr = tr.sample(n=min(len(tr), 3_000_000), random_state=SEED)
    va = df[df.month.isin(EVAL_MONTHS)].copy()
    xt, xv = _onset_terms(tr), _onset_terms(va)
    med = xt.median()
    xt, xv = xt.fillna(med), xv.fillna(med)
    mu, sd = xt.mean(), xt.std().replace(0, 1)
    lr = LogisticRegression(max_iter=500).fit((xt - mu) / sd, tr.y)
    va["formula"] = lr.predict_proba((xv - mu) / sd)[:, 1]
    coef = pd.DataFrame({"term": xt.columns, "coef_per_sd": lr.coef_[0],
                         "odds_ratio_per_sd": np.exp(lr.coef_[0])}).sort_values("coef_per_sd", key=abs, ascending=False)
    scores = {"formula (logistic)": va.formula, "average: slow_prior": va.slow_prior,
              "average: 7-day min": -va.ref7_min.fillna(1)}
    vpath = _pred_path(horizon)
    if vpath.exists():
        v = pd.read_parquet(vpath, columns=["seg", "slot", "p_congested"])
        va = va.merge(v, on=["seg", "slot"], how="left")
        scores = {"LightGBM P(congested)": va.p_congested, **{k: s.to_numpy() for k, s in scores.items()}}
    y = va.y.to_numpy()
    out = {"horizon_minutes": horizon, "onsets": int(y.sum()), "normal_now_slots": int(len(y)),
           "base_rate": float(y.mean()), "intercept": float(lr.intercept_[0]),
           "terms": coef.to_dict(orient="records"), "methods": {}}
    print(f"h{horizon} validation: normal now {len(y):,}, onsets {y.sum():,} ({y.mean():.2%})")
    for name, s in scores.items():
        s = np.nan_to_num(np.asarray(s, dtype=float), nan=-1e9)
        r80, n80 = _recall_at(y, s, 0.8)
        r50, _ = _recall_at(y, s, 0.5)
        ap = float(average_precision_score(y, s))
        out["methods"][name] = {"recall_at_p80": r80, "alerts_at_p80": n80, "recall_at_p50": r50, "ap": ap}
        print(f"  {name:24s} recall@P80 {r80:.2%} ({n80:,} alerts) | recall@P50 {r50:.2%} | AP {ap:.3f}")
    print(coef.to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    (RESULTS / f"forecast_s11{RUN_TAG}_h{horizon}_onset.json").write_text(json.dumps(out, indent=1))
    print("ONSET_DONE", flush=True)


def rainbins(horizon: int) -> None:
    """Rain ablation by rain strength: the full model vs the model without rain inputs (S11_DROP=rain)
    on the same scored rows, per bin of the S7 forecast for the segment's target window (mm / 30 min)
    and per rainstorm warning at T. MAE vs persistence, and onsets normal -> congested."""
    from sklearn.metrics import average_precision_score
    rows = _load(horizon, EVAL_MONTHS, columns=["seg", "slot", "s7_target", "warn_level", "dev_0", "ratio"])
    preds = {name: pd.read_parquet(_pred_path(horizon, drop), columns=["seg", "slot", "target", "spd_0",
                                                                       "normal_target", "q50", "p_congested"])
             for name, drop in (("full", ""), ("no rain", "rain"))}
    df = rows.merge(preds["full"], on=["seg", "slot"]).merge(
        preds["no rain"][["seg", "slot", "q50", "p_congested"]], on=["seg", "slot"], suffixes=("", "_norain"))
    persist = df.spd_0.fillna(df.normal_target)
    groups = {"S7 target window (mm/30 min)": pd.cut(df.s7_target.fillna(0), [-1, 0.1, 1, 5, 10, 1e9],
                                                      labels=["dry <0.1", "0.1-1", "1-5", "5-10", ">=10"]),
              "warning at T": df.warn_level.fillna(0).astype(int).astype(str)}
    out = {"horizon_minutes": horizon, "rows": int(len(df)), "scored_months": list(EVAL_MONTHS), "groups": {}}
    for gname, g in groups.items():
        out["groups"][gname] = {}
        print(f"h{horizon} by {gname}")
        for b in sorted(g.dropna().unique(), key=str) if gname.startswith("warning") else g.cat.categories:
            d, pst = df[g == b], persist[g == b]
            on = d.dev_0 >= SLOW
            y = (d.ratio[on] < CONGESTED).to_numpy()
            r = {"rows": int(len(d)), "mae_persistence": float((pst - d.target).abs().mean()),
                 "onsets": int(y.sum()), "normal_now": int(on.sum())}
            for name, q, pc in (("full", "q50", "p_congested"), ("no rain", "q50_norain", "p_congested_norain")):
                s_ = d[pc][on].to_numpy()
                ok = y.sum() > 0
                r[name] = {"mae": float((d[q] - d.target).abs().mean()),
                           "onset_ap": float(average_precision_score(y, s_)) if ok else None,
                           "onset_recall_at_p50": _recall_at(y, s_, 0.5)[0] if ok else None,
                           "onset_recall_at_p80": _recall_at(y, s_, 0.8)[0] if ok else None}
            out["groups"][gname][str(b)] = r
            f, n = r["full"], r["no rain"]
            print(f"  {str(b):9s} rows {r['rows']:>9,} | MAE persist {r['mae_persistence']:.2f} full {f['mae']:.2f} "
                  f"no-rain {n['mae']:.2f} | onsets {r['onsets']:>6,} AP full {f['onset_ap'] or 0:.3f} "
                  f"no-rain {n['onset_ap'] or 0:.3f} | R@P50 {f['onset_recall_at_p50'] or 0:.2%} "
                  f"vs {n['onset_recall_at_p50'] or 0:.2%}")
    (RESULTS / f"forecast_s11{TAG}{'_test' if FINAL else ''}_h{horizon}_rainbins.json").write_text(json.dumps(out, indent=1))
    print("RAINBINS_DONE", flush=True)


def precursors(horizon: int) -> None:
    """Onset precursors on the TRAINING months only: among slots normal now (dev_0 >= SLOW), which
    conditions at T come before a congested target (ratio < CONGESTED)? lift = onset rate when the
    condition holds / overall onset rate; share_of_onsets = onsets with the condition / all onsets."""
    cols = ["month", "dev_0", "ratio", "nb_trend", "road_trend", "road_dev_min", "spd_trend", "dev_ewm",
            "snap_accel", "s7_now", "s7_past_1h", "s7_trend", "s7_target", "s7_area", "warn_minutes",
            "slow_prior", "yday_change", "lastweek_change", "is_peak", "sun_elev", "day_type", "nb_dev_min",
            "dn1_dev_min", "dn_cong_dist", "dn1_trend"]
    df = _load(horizon, TRAIN_MONTHS, columns=cols, frac=min(1.0, 2 * TRAIN_SAMPLE))
    df = df[df.dev_0 >= SLOW]
    y = (df.ratio < CONGESTED).to_numpy()
    base = y.mean()
    conds = {
        "neighbours getting worse (nb_trend <= -0.05)": df.nb_trend <= -0.05,
        "downstream congested within 1 km (network)": df.dn_cong_dist <= 1000,
        "downstream congested within 3 km (network)": df.dn_cong_dist <= 3000,
        "downstream within 1 km getting worse (dn1_trend <= -0.05)": df.dn1_trend <= -0.05,
        "a neighbour congested (nb_dev_min < 0.7)": df.nb_dev_min < CONGESTED,
        "same road getting worse (road_trend <= -0.05)": df.road_trend <= -0.05,
        "same road has a congested segment (road_dev_min < 0.7)": df.road_dev_min < CONGESTED,
        "own speed falling (spd_trend < 0, dev_ewm < 0.95)": (df.spd_trend < 0) & (df.dev_ewm < 0.95),
        "latest snapshots below the 15-min median (dev_ewm < dev_0 - 0.05)": df.dev_ewm < df.dev_0 - 0.05,
        "just above the threshold (dev_0 < 0.9)": df.dev_0 < 0.9,
        "rain arriving (S7 now >= 1 mm/30 min, past 1 h < 1 mm/h)": (df.s7_now >= 1) & (df.s7_past_1h < 1),
        "heavy rain now (S7 now >= 5 mm/30 min)": df.s7_now >= 5,
        "heavy rain in the target window (>= 5 mm/30 min)": df.s7_target >= 5,
        "heavy rain within 3 km (area >= 10 mm/30 min)": df.s7_area >= 10,
        "rain increasing (s7_trend >= 1)": df.s7_trend >= 1,
        "any rain now (S7 now > 0.1)": df.s7_now > 0.1,
        "rainstorm warning began <= 60 min ago": (df.warn_minutes > 0) & (df.warn_minutes <= 60),
        "often slow at the target time (slow_prior >= 0.3)": df.slow_prior >= 0.3,
        "yesterday dropped over the same span (<= -0.15)": df.yday_change <= -0.15,
        "last week dropped over the same span (<= -0.15)": df.lastweek_change <= -0.15,
        "weekday peak": df.is_peak == 1,
        "dark (sun below horizon)": df.sun_elev < 0,
        "rest day": df.day_type != "weekday",
    }
    rows = []
    for name, c in conds.items():
        c = c.fillna(False).to_numpy()
        rate = y[c].mean() if c.any() else np.nan
        rows.append((name, float(c.mean()), float(rate), float(rate / base), float((c & y).sum() / y.sum())))
    out = pd.DataFrame(rows, columns=["condition", "share_of_slots", "onset_rate", "lift", "share_of_onsets"])
    out = out.sort_values("lift", ascending=False)
    traffic = [k for k in conds if not k.startswith(("rain", "heavy", "any rain", "rainstorm", "often", "yesterday",
                                                         "last week", "weekday", "dark", "rest"))]
    rain = [k for k in conds if k.startswith(("rain ", "heavy", "any rain", "rainstorm"))]
    none = ~np.column_stack([conds[k].fillna(False).to_numpy() for k in traffic + rain]).any(axis=1)
    out.to_csv(RESULTS / f"forecast_s11{TAG}_h{horizon}_precursors.csv", index=False)
    print(f"h{horizon} training months, normal now: {len(df):,} slots, onsets to congested {y.sum():,} ({base:.2%})")
    print(out.to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(f"onsets with no traffic or rain precursor: {(none & y).sum() / y.sum():.1%} "
          f"(onset rate there {y[none].mean():.2%})")
    for name, col, bins in [("S7 now (mm/30 min)", "s7_now", [-1, 0.1, 1, 2, 5, 10, 1e9]),
                            ("nb_trend", "nb_trend", [-9, -0.15, -0.1, -0.05, 0, 0.05, 9])]:
        b = pd.cut(df[col], bins)
        t = pd.DataFrame({"bin": b, "y": y}).groupby("bin", observed=True).y.agg(["mean", "size"])
        print(f"onset rate by {name}:\n{(t.assign(lift=t['mean'] / base)).round(4).to_string()}")
    print("PRECURSORS_DONE", flush=True)


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "tables"
    if arg == "tables":
        tables()
    elif arg == "features":
        RESULTS.mkdir(parents=True, exist_ok=True)
        describe(int(sys.argv[2]))
    elif arg == "precursors":
        RESULTS.mkdir(parents=True, exist_ok=True)
        precursors(int(sys.argv[2]))
    elif arg == "nn":
        export_nn()
    elif arg == "rainbins":
        rainbins(int(sys.argv[2]))
    elif arg == "onset":
        RESULTS.mkdir(parents=True, exist_ok=True)
        onset(int(sys.argv[2]))
    else:
        run(int(arg))
