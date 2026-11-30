"""Data for the S11 forecast viewer (report/viewer/index.html): actual speeds and the 15 / 30-min
forecasts of the validation / test months, precomputed per day so that the page loads fast.

    S11_SET=14m python -m src.analysis.viewer_s11 data 202508 202509 202510   # on the VM (predictions)
    S11_SET=14m python -m src.analysis.viewer_s11 geom                      # locally (S12 centerlines)
    cd report/viewer && python -m http.server 8011                          # then open http://localhost:8011
    python -m src.analysis.viewer_s11 offline 202508                        # offline pages (no server, no internet):
        report/viewer_offline/index.html + data/ (all days, one script per day, loaded when chosen) and
        report/viewer_<month>.html (one file, the days of that month inline); canvas map on the district base map

Per day: <day>.bin.gz = uint8 array [field][slot][segment], slots = target slots 06:00-23:45 (72),
segments in the order of meta.json; 255 = no value. Speeds in km/h (rounded), probabilities x 250,
rain mm/30 min = S7 "now" (first 30-min window) at the start of the slot (the forecast time T of the 15-min forecast; its target
window is [T, T + 15 min), the 30-min forecast's is [T + 15, T + 30) with T 15 min earlier).
Methods per horizon: LightGBM (q10 / q50 / q90, P(congested)), LightGBM without rain inputs (q50, P),
Graph WaveNet (speed), persistence (speed known at T), average (normal speed).
"""

from __future__ import annotations

import base64
import gzip
import json
import shutil
import sys

import numpy as np
import pandas as pd

from src.analysis.forecast_s11 import (CONGESTED, OUT, ROOT, SLOW, VAL_MONTHS, _wkb_parts, connect, log)

VIEW = ROOT / "report" / "viewer"
SLOTS = 72                                     # 06:00 .. 23:45
COMMON = ["actual", "normal", "rain"]
PER_H = ["pers", "q10", "q50", "q90", "pc", "nr_q50", "nr_pc", "gwn"]
FIELDS = COMMON + [f"{f}_{h}" for h in (15, 30) for f in PER_H]
ALERT = 0.5                                    # P(congested) for an onset alert in the day summary


def _u8(v, scale=1.0):
    v = np.asarray(v, dtype=np.float64) * scale
    return np.where(np.isfinite(v), np.clip(np.round(v), 0, 254), 255).astype(np.uint8)


def _month(con, month: str):
    """Predictions of one month: the validation month from the model fit on the training months, the
    test months from the model fit on training + validation months (GWN: training months only)."""
    split = "validation" if month in VAL_MONTHS else "test"
    gwn = pd.read_parquet(OUT / "nn" / f"gwn_pred_{'val' if split == 'validation' else 'test'}.parquet")
    feats = f"{OUT}/features_h15/*{month[:4]}*{month[4:]}*"
    rain = con.sql(f"""select seg, T, s7_now, warn_level from read_parquet('{feats}')
                       where strftime(T, '%Y%m') = '{month}' or strftime(slot, '%Y%m') = '{month}'""").df()
    hs = {}
    for h in (15, 30):
        p = pd.read_parquet(OUT / f"{split}_h{h}.parquet")
        p = p[p.slot.dt.strftime("%Y%m") == month]
        nr = pd.read_parquet(OUT / f"{split}_h{h}_norain.parquet")[["seg", "slot", "q50", "p_congested"]]
        p = p.merge(nr.rename(columns={"q50": "nr_q50", "p_congested": "nr_pc"}), on=["seg", "slot"], how="left")
        g = gwn[gwn.horizon == h][["seg", "slot", "pred"]].rename(columns={"pred": "gwn"})
        p = p.merge(g, on=["seg", "slot"], how="left")
        log(f"{month} h{h} ({split}): {len(p):,} rows, no-rain matched {p.nr_q50.notna().mean():.3f}, "
            f"GWN matched {p.gwn.notna().mean():.3f}")
        hs[h] = p
    return split, hs, rain


def data(months: list[str]) -> None:
    con = connect()
    per = {m: _month(con, m) for m in months}
    segs = np.sort(pd.concat([p.seg for _, hs, _ in per.values() for p in hs.values()]).unique())
    si = pd.Series(np.arange(len(segs)), index=segs)
    VIEW.mkdir(parents=True, exist_ok=True)
    (VIEW / "days").mkdir(exist_ok=True)
    meta_days = []
    for month, (split, hs, rain) in per.items():
        days = sorted(hs[15].slot.dt.normalize().unique())
        for d in days:
            d = pd.Timestamp(d)
            first = d + pd.Timedelta(hours=6)
            arr = np.full((len(FIELDS), SLOTS, len(segs)), 255, dtype=np.uint8)
            info = {"date": d.strftime("%Y-%m-%d"), "split": split}
            for h, p in hs.items():
                x = p[p.slot.dt.normalize() == d]
                t = ((x.slot - first) / pd.Timedelta(minutes=15)).astype(int).to_numpy()
                ok = (t >= 0) & (t < SLOTS)
                x, t = x[ok], t[ok]
                n = si.loc[x.seg].to_numpy()
                if h == 15:
                    info["storm"] = bool(x.storm.any())
                    arr[FIELDS.index("actual"), t, n] = _u8(x.target)
                    arr[FIELDS.index("normal"), t, n] = _u8(x.normal_target)
                cols = {"pers": x.spd_0, "q10": x.q10, "q50": x.q50, "q90": x.q90, "pc": x.p_congested * 250,
                        "nr_q50": x.nr_q50, "nr_pc": x.nr_pc * 250, "gwn": x.gwn}
                for f, v in cols.items():
                    arr[FIELDS.index(f"{f}_{h}"), t, n] = _u8(v)
                # Day summary: MAE on rows where every method has a value; onsets normal -> congested.
                ok = x[["target", "q50", "nr_q50", "gwn"]].notna().all(axis=1)
                y = x[ok]
                pers = y.spd_0.fillna(y.normal_target)
                mae = {"LightGBM": (y.q50 - y.target).abs().mean(), "LightGBM no rain": (y.nr_q50 - y.target).abs().mean(),
                       "GWN": (y.gwn - y.target).abs().mean(), "persistence": (pers - y.target).abs().mean(),
                       "average": (y.normal_target - y.target).abs().mean()}
                now_ok = (y.spd_0 / y.normal_target) >= SLOW
                onset = now_ok & ((y.target / y.normal_target) < CONGESTED)
                alerts = {"LightGBM": y.p_congested >= ALERT, "LightGBM no rain": y.nr_pc >= ALERT,
                          "GWN": (y.gwn / y.normal_target) < CONGESTED}
                info[f"h{h}"] = {"rows": int(len(y)), "mae": {k: round(float(v), 2) for k, v in mae.items()},
                                 "onsets": int(onset.sum()),
                                 "alerts": {k: int((a & now_ok).sum()) for k, a in alerts.items()},
                                 "hits": {k: int((a & onset).sum()) for k, a in alerts.items()}}
            r = rain[(rain["T"] >= first) & (rain["T"] < first + pd.Timedelta(minutes=15 * SLOTS))]
            r = r[r.seg.isin(si.index)]
            t = ((r["T"] - first) / pd.Timedelta(minutes=15)).astype(int).to_numpy()
            arr[FIELDS.index("rain"), t, si.loc[r.seg].to_numpy()] = _u8(r.s7_now)   # h15: T = start of slot
            warn = r.groupby(t).warn_level.max()
            info["warn"] = [int(warn.get(k, 0)) for k in range(SLOTS)]
            info["rain_mean"] = round(float(r.s7_now.mean()), 2) if len(r) else 0.0
            info["rain_max"] = round(float(r.s7_now.max()), 1) if len(r) else 0.0
            (VIEW / "days" / f"{info['date']}.bin.gz").write_bytes(gzip.compress(arr.tobytes(), 6))
            meta_days.append(info)
            log(f"{info['date']}: storm {info['storm']}, rain mean {info['rain_mean']}, "
                f"MAE h15 {info['h15']['mae']}, onsets {info['h15']['onsets']}")
    meta = {"months": months, "slots": SLOTS, "first_slot": "06:00", "fields": FIELDS, "segments": segs.tolist(),
            "alert_p": ALERT, "slow": SLOW, "congested": CONGESTED, "days": meta_days}
    (VIEW / "meta.json").write_text(json.dumps(meta))
    log(f"viewer data: {len(meta_days)} days x {len(segs)} segments -> {VIEW}")


def geom() -> None:
    """Segment polylines (lon / lat, ~5 m simplified) and road names for the segments of meta.json."""
    from pyproj import Transformer
    from shapely.geometry import LineString
    meta = json.loads((VIEW / "meta.json").read_text())
    con = connect()
    con.register("ids", pd.DataFrame({"seg": meta["segments"]}))
    from src.analysis.forecast_s11 import L1
    roads = con.sql(f"""
        select r.ROUTE_ID as seg, coalesce(r.STREET_ENAME, '') as road, r.SHAPE as shape
        from read_parquet('{L1}/s12/CENTERLINE/*.parquet', filename = true) r join ids on ids.seg = r.ROUTE_ID
        qualify row_number() over (partition by r.ROUTE_ID order by r.filename desc, r."index" desc) = 1""").df()
    tr = Transformer.from_crs(2326, 4326, always_xy=True)
    out = {}
    for r in roads.itertuples():
        lines = []
        for part in _wkb_parts(bytes(r.shape)):
            if len(part) < 2:
                continue
            xy = np.asarray(LineString(part).simplify(5).coords)
            lon, lat = tr.transform(xy[:, 0], xy[:, 1])
            lines.append([[round(a, 5), round(b, 5)] for a, b in zip(lat, lon)])
        road = "" if r.road.strip() in ("", "-99") else r.road.strip()   # -99 = no street name in S12
        out[int(r.seg)] = {"road": road, "lines": lines}
    geo = [out.get(int(s), {"road": "", "lines": []}) for s in meta["segments"]]
    (VIEW / "segments.json").write_text(json.dumps(geo, separators=(",", ":")))
    log(f"geometry: {sum(bool(g['lines']) for g in geo)} / {len(geo)} segments")
    base()


def base() -> None:
    """Base map for the offline pages: the 18 district polygons (HAD boundaries; together they give the
    coastline), simplified to ~30 m, islands under 0.05 km2 left out -> report/viewer/base.json."""
    from shapely.geometry import shape
    src = ROOT / "data" / "raw" / "github.com_psyyip" / "Hong_Kong_18_Districts.geojson"
    out = []
    for f in json.loads(src.read_text())["features"]:
        g = shape(f["geometry"]).simplify(0.0003)
        polys = [q for q in getattr(g, "geoms", [g]) if q.area > 5e-6]
        rings = [[[round(y, 5), round(x, 5)] for x, y in q.exterior.coords] for q in polys]
        c = shape(f["geometry"]).representative_point()
        out.append({"name": f["properties"]["TCNAME"], "en": f["properties"]["ENAME"], "rings": rings,
                    "label": [round(c.y, 4), round(c.x, 4)]})
    (VIEW / "base.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    log(f"base map: {len(out)} districts, {sum(len(r) for d in out for r in d['rings'])} points")


def offline(month: str = "202508") -> None:
    """Offline pages from report/viewer (meta.json, segments.json, days/): per day uint8 [field][segment][slot]
    (segment-major compresses ~40 % better), gzip + base64 in a script calling viewerDay(date, data)."""
    meta = json.loads((VIEW / "meta.json").read_text())
    geo = json.loads((VIEW / "segments.json").read_text())
    basemap = json.loads((VIEW / "base.json").read_text())
    tpl = (ROOT / "src" / "analysis" / "viewer_template.html").read_text()
    fields = meta["fields"]
    keep = [f for f in fields if not f.startswith("nr_pc")]          # not shown in the page
    n = len(meta["segments"])

    def pack(date: str) -> str:
        a = np.frombuffer(gzip.decompress((VIEW / "days" / f"{date}.bin.gz").read_bytes()), np.uint8)
        a = a.reshape(len(fields), SLOTS, n)[[fields.index(f) for f in keep]].transpose(0, 2, 1)
        return base64.b64encode(gzip.compress(np.ascontiguousarray(a).tobytes(), 9)).decode()

    def js(x) -> str:
        return json.dumps(x, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    def page(days: list[dict], inline: bool, day_scripts: str) -> str:
        head = (f"const META = {js(dict(meta, fields=keep, days=days))};\nconst GEO = {js(geo)};\nconst BASE = {js(basemap)};\n"
                f"const INLINE = {'true' if inline else 'false'};")
        return tpl.replace("/*__META__*/", head).replace("<!--__DAYS__-->", day_scripts)

    folder = ROOT / "report" / "viewer_offline"
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "data").mkdir(parents=True)
    single = []
    for d in meta["days"]:
        b64 = pack(d["date"])
        (folder / "data" / f"{d['date']}.js").write_text(f'viewerDay("{d["date"]}","{b64}");')
        if d["date"].replace("-", "")[:6] == month:
            single.append(f'<script>viewerDay("{d["date"]}","{b64}");</script>')
    (folder / "index.html").write_text(page(meta["days"], False, ""))
    days = [d for d in meta["days"] if d["date"].replace("-", "")[:6] == month]
    out = ROOT / "report" / f"viewer_{month[:4]}-{month[4:]}.html"
    out.write_text(page(days, True, "\n".join(single)))
    size = sum(f.stat().st_size for f in (folder / "data").iterdir())
    log(f"offline: {folder} ({len(meta['days'])} days, {size / 1e6:.0f} MB) and {out.name} "
        f"({len(days)} days, {out.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    if sys.argv[1] == "data":
        data(sys.argv[2:] or ["202508", "202509", "202510"])
    elif sys.argv[1] == "geom":
        geom()
    elif sys.argv[1] == "offline":
        offline(*sys.argv[2:3])
