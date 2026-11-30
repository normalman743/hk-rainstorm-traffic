"""Final presentation deck: Part 1 (problem, related work, cleaning), Part 2 (teammate, unchanged),
Part 3 (teammate's content, re-laid out in the common style), Part 4 (RQ3 forecasting), references.

    .venv/bin/python report/slides/build_deck.py      # -> report/slides/MSBD5001_final.pptx

Style = Part 2's: Arial, title top-left navy, teal subheads, light teal cards, 16:9.
Numbers come from report/results (final test 2025-09..10 unless noted).
"""

from __future__ import annotations

import copy
import json
import zipfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "report" / "results"
OUT = ROOT / "report" / "slides"
FIG = OUT / "fig"
P2 = ROOT / "MSBD5001 Part2 v2(1).pptx"
P3 = ROOT / "MSBD5001 PPT (part3)(1).pptx"
SHOT = Path("/tmp/viewer_maps.png")          # viewer screenshot (made by the caller), optional

NAVY, NAVY2, TEAL, TEAL_D, GREY = "17354A", "233D51", "087C79", "1D6B68", "536B79"
CARD, CARD2, ORANGE = "E6F0EF", "F4F8F8", "D97B35"
FONT = "Arial"


def rgb(h):
    return RGBColor.from_string(h)


# --- Figures ----------------------------------------------------------------------------------

plt.rcParams.update({"font.family": "Arial", "font.size": 11, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.edgecolor": "#9aa8b0", "axes.labelcolor": "#233D51", "xtick.color": "#233D51",
                     "ytick.color": "#233D51", "savefig.dpi": 220, "savefig.bbox": "tight"})
C_BASE, C_BASE2, C_LGB, C_GWN, C_RAIN = "#B6C6CC", "#8FA5B0", "#087C79", "#2C5D7C", "#4A90C2"


def load():
    t = {h: json.loads((RES / f"forecast_s11_14m_test_h{h}.json").read_text()) for h in (15, 30)}
    o = {h: json.loads((RES / f"forecast_s11_14m_test_h{h}_onset.json").read_text()) for h in (15, 30)}
    nn = json.loads((RES / "forecast_s11_14m_nn.json").read_text())["gwn"]["test"]
    rb = {h: json.loads((RES / f"forecast_s11_14m_test_h{h}_rainbins.json").read_text()) for h in (15, 30)}
    rbv = {h: json.loads((RES / f"forecast_s11_14m_h{h}_rainbins.json").read_text()) for h in (15, 30)}
    pre = pd.read_csv(RES / "forecast_s11_14m_h15_precursors.csv")
    return t, o, nn, rb, rbv, pre


def bars(ax, groups, series, colors, fmt):
    import numpy as np
    x = np.arange(len(groups))
    w = 0.8 / len(series)
    for k, (name, vals) in enumerate(series.items()):
        b = ax.bar(x + (k - (len(series) - 1) / 2) * w, vals, w * 0.92, color=colors[k], label=name)
        for r, v in zip(b, vals):
            ax.text(r.get_x() + r.get_width() / 2, v, fmt(v), ha="center", va="bottom", fontsize=9, color="#233D51")
    ax.set_xticks(x, groups)


VIEW = ROOT / "report" / "viewer"
EXAMPLE = ("2025-08-05", 2537, 4, 36)          # day, segment index in report/viewer, first / last slot (07:00-14:45)


def viewer_day(date):
    import gzip
    import numpy as np
    meta = json.loads((VIEW / "meta.json").read_text())
    n = len(json.loads((VIEW / "segments.json").read_text()))
    a = np.frombuffer(gzip.decompress((VIEW / "days" / f"{date}.bin.gz").read_bytes()), np.uint8)
    a = a.reshape(len(meta["fields"]), meta["slots"], n).astype(float)
    a[a == 255] = np.nan
    return {f: a[i] for i, f in enumerate(meta["fields"])}, meta


def example_fig():
    """Speed, 15-min forecast with its 80% interval, usual speed and radar rain for one segment and day."""
    import numpy as np
    date, n, t0, t1 = EXAMPLE
    d, meta = viewer_day(date)
    t = np.arange(t0, t1)
    hrs = 6 + t * 0.25 + 0.125                  # middle of each 15-min target slot
    act, nor, q50, q10, q90, rain = (d[f][t, n] for f in ("actual", "normal", "q50_15", "q10_15", "q90_15", "rain"))
    fig, (ax, ar) = plt.subplots(2, 1, figsize=(10.5, 4.7), sharex=True, gridspec_kw={"height_ratios": [3.2, 1]})
    ax.fill_between(hrs, q10, q90, color=C_LGB, alpha=0.18, lw=0, label="80% interval")
    ax.plot(hrs, nor, color="#8FA5B0", lw=1.6, ls="--", label="Usual speed")
    ax.plot(hrs, q50, color=C_LGB, lw=2.2, label="Forecast, 15 min ahead")
    ax.plot(hrs, act, color="#17354A", lw=2.6, label="Actual")
    k = int(np.nanargmin(act / nor))
    ax.plot(hrs[k], act[k], "o", color="#D97B35", ms=11, zorder=5)
    ax.annotate("Sudden drop:\nnot foreseen", (hrs[k], act[k]), (hrs[k] - 1.25, act[k] + 1), fontsize=11.5,
                color="#B5541C", va="center", fontweight="bold",
                arrowprops=dict(arrowstyle="->", color="#B5541C", lw=1, shrinkB=7))
    ax.annotate("Forecast follows\n15 min later", (hrs[k + 1], q50[k + 1]), (hrs[k + 1] + 0.75, 11),
                fontsize=11, color=C_LGB, va="center", fontweight="bold",
                arrowprops=dict(arrowstyle="->", color=C_LGB, lw=1, shrinkB=4))
    ax.set_ylabel("Speed (km/h)")
    ax.set_ylim(0, 62)
    ax.legend(frameon=False, fontsize=10, ncol=4, loc="lower center", bbox_to_anchor=(0.5, 1.0))
    ar.bar(hrs, rain, width=0.2, color=C_RAIN)
    ar.set_ylabel("Radar rain\n(mm / 30 min)", fontsize=10)
    ar.set_xticks(range(7, 16), [f"{h:02d}:00" for h in range(7, 16)])
    ar.set_xlim(hrs[0] - 0.15, hrs[-1] + 0.15)
    fig.tight_layout()
    fig.savefig(FIG / "p4_example.png", transparent=True)
    plt.close(fig)


def changing_split():
    """MAE (km/h) of LightGBM q50 / speed stays / usual speed, 15 min ahead, test-month days of the viewer:
    all slots, and slots whose speed changed by >= 15% of usual vs. the speed known at forecast time, split into
    slowing down and recovering (speeding up)."""
    import numpy as np
    meta = json.loads((VIEW / "meta.json").read_text())
    cols = {"act": [], "nor": [], "pers": [], "q50": []}
    for d in meta["days"]:
        if d["split"] != "test":
            continue
        a, _ = viewer_day(d["date"])
        for k, f in (("act", "actual"), ("nor", "normal"), ("pers", "pers_15"), ("q50", "q50_15")):
            cols[k].append(a[f].ravel())
    x = {k: np.concatenate(v) for k, v in cols.items()}
    ok = np.isfinite(x["act"]) & np.isfinite(x["nor"]) & np.isfinite(x["q50"])
    x["pers"] = np.where(np.isfinite(x["pers"]), x["pers"], x["nor"])     # as in the scoring: no speed -> usual
    x = {k: v[ok] for k, v in x.items()}
    chg = np.abs(x["act"] - x["pers"]) >= 0.15 * x["nor"]
    sets = {"All slots": np.ones_like(chg), "Slowing down": chg & (x["act"] < x["pers"]),
            "Recovering": chg & (x["act"] > x["pers"])}
    out = {}
    for name, m in sets.items():
        lab = name if name == "All slots" else f"{name} ({m.mean():.1%})"
        out[lab] = {k: float(np.mean(np.abs(x[k][m] - x["act"][m]))) for k in ("q50", "pers", "nor")}
        out[lab]["share"] = float(m.mean())
    return out


def feature_groups():
    """Gain share of the final LightGBM classifier per feature group (15 / 30 min), from report/results."""
    import sys
    sys.path.insert(0, str(ROOT))
    import src.analysis.forecast_s11 as f
    hist = set(f.PRIOR + f.REF7 + f.PAST_DAYS + f.SPREAD + ["normal_target", "normal_now", "spd_yday", "spd_lastweek",
                                                            "dev_yday", "dev_lastweek"])
    net = set(f.NEIGHBOUR + f.SAME_ROAD + f.NB_TREND + f.AREA + f.NETWORK + f.TERRITORY)
    rain = set(f.RADAR + f.RAIN_HISTORY + f.WARN)
    cal = set(f.TIME + ["sun_elev"])
    names = {"recent": "Recent speeds", "history": "Usual pattern", "network": "Road network",
             "rain": "Rain · warnings", "calendar": "Calendar"}
    out = {}
    for h in (15, 30):
        g = json.loads((RES / f"forecast_s11_14m_test_h{h}.json").read_text())["gain_rank"]
        tot, cnt = dict.fromkeys(names, 0.0), dict.fromkeys(names, 0)
        for k, (_, v) in g.items():
            grp = ("history" if k in hist else "network" if k in net else "rain" if k in rain
                   else "calendar" if k in cal else "recent")
            tot[grp] += v
            cnt[grp] += 1
        out[h] = {names[k]: (100 * tot[k], cnt[k]) for k in names}
    return out


def feature_groups_fig():
    g = feature_groups()[15]
    labels = list(g)[::-1]
    vals = [g[k][0] for k in labels]
    fig, ax = plt.subplots(figsize=(3.7, 2.9))
    ax.barh(labels, vals, color=[C_RAIN if "Rain" in k else C_LGB for k in labels], height=0.62)
    for y, v in enumerate(vals):
        ax.text(v + 1.5, y, f"{v:.0f}%", va="center", fontsize=11, color="#17354A", fontweight="bold")
    ax.set_xlim(0, 92)
    ax.set_xticks([])
    ax.spines["bottom"].set_visible(False)
    ax.tick_params(axis="y", length=0, labelsize=11.5)
    fig.savefig(FIG / "p4_featgroups.png", transparent=True)
    plt.close(fig)


def legend2(ax):
    """Legend in two columns headed Baselines (first two series) and Enhanced (last two)."""
    from matplotlib.patches import Patch
    h, l = ax.get_legend_handles_labels()
    blank_ = Patch(alpha=0)
    lg = ax.legend([blank_] + h[:2] + [blank_] + h[2:], ["Baselines"] + l[:2] + ["Enhanced"] + l[2:], frameon=False,
                   fontsize=9.5, ncol=2, loc="upper center", bbox_to_anchor=(0.5, 1.27), handletextpad=0.5,
                   columnspacing=2.5)
    for k in (0, 3):
        lg.get_texts()[k].set_fontweight("bold")
        lg.get_texts()[k].set_color("#536B79")


def figures(t, o, nn, rb, rbv, pre):
    FIG.mkdir(parents=True, exist_ok=True)
    m = {h: t[h]["scores"]["all"]["mae_kmh"] for h in (15, 30)}
    # 1. speed MAE
    fig, ax = plt.subplots(figsize=(5.6, 3.4))
    series = {"Usual speed": [m[15]["normal"], m[30]["normal"]],
              "Speed stays": [m[15]["persistence"], m[30]["persistence"]],
              "LightGBM": [m[15]["model"], m[30]["model"]],
              "Graph WaveNet": [nn["15 min"]["mae_kmh"], nn["30 min"]["mae_kmh"]]}
    bars(ax, ["15 min ahead", "30 min ahead"], series, [C_BASE, C_BASE2, C_LGB, C_GWN], lambda v: f"{v:.2f}")
    ax.set_ylabel("MAE (km/h)")
    ax.set_ylim(0, 4.3)
    legend2(ax)
    fig.savefig(FIG / "p4_mae.png", transparent=True)
    plt.close(fig)
    # 2. onset AP
    meth = {h: o[h]["methods"] for h in (15, 30)}
    fig, ax = plt.subplots(figsize=(5.6, 3.4))
    series = {"How often slow": [meth[h]["average: slow_prior"]["ap"] for h in (15, 30)],
              "Logistic formula": [meth[h]["formula (logistic)"]["ap"] for h in (15, 30)],
              "LightGBM": [meth[h]["LightGBM P(congested)"]["ap"] for h in (15, 30)],
              "Graph WaveNet": [nn["15 min"]["onset_ap"], nn["30 min"]["onset_ap"]]}
    bars(ax, ["15 min ahead", "30 min ahead"], series, [C_BASE, C_BASE2, C_LGB, C_GWN], lambda v: f"{v:.2f}")
    for k, h in enumerate((15, 30)):
        ax.plot([k - 0.42, k + 0.42], [o[h]["base_rate"]] * 2, color="#D97B35", lw=1.2, ls="--")
    ax.text(1.43, o[30]["base_rate"], "chance", color="#D97B35", fontsize=8, va="center")
    ax.set_ylabel("Average precision")
    ax.set_ylim(0, 0.32)
    legend2(ax)
    fig.savefig(FIG / "p4_ap.png", transparent=True)
    plt.close(fig)
    # 3. rain bins: change in speed error from rain inputs and onset AP with / without rain inputs (15 min, test)
    g = rb[15]["groups"]["S7 target window (mm/30 min)"]
    labels = list(g)
    ticks = [l.replace("dry <0.1", "dry").replace(">=", "≥") for l in labels]
    chg = [100 * (g[k]["full"]["mae"] - g[k]["no rain"]["mae"]) / g[k]["no rain"]["mae"] for k in labels]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(7.4, 3.0))
    a1.bar(range(len(labels)), chg, color=[C_RAIN if v < 0 else C_BASE for v in chg], width=0.65)
    for i, v in enumerate(chg):
        a1.text(i, v + (-0.3 if v < 0 else 0.3), f"{v:+.1f}%".replace("-", "−"), ha="center",
                va="top" if v < 0 else "bottom", fontsize=9)
    a1.axhline(0, color="#9aa8b0", lw=0.8)
    a1.set_xticks(range(len(labels)), ticks)
    a1.set_xlabel("Radar rainfall at the target time (mm / 30 min)")
    a1.set_title("Speed error: change with rain inputs", fontsize=11, color="#17354A")
    a1.set_ylim(-11, 2)
    a1.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:+.0f}%".replace("-", "−") if v else "0%"))
    bars(a2, ticks, {"with rain inputs": [g[k]["full"]["onset_ap"] for k in labels],
                     "without": [g[k]["no rain"]["onset_ap"] for k in labels]}, [C_LGB, C_BASE], lambda v: "")
    a2.set_title("Onset AP: same with or without rain", fontsize=11, color="#17354A")
    a2.set_xlabel("Radar rainfall at the target time (mm / 30 min)")
    a2.set_ylim(0, 0.32)
    a2.legend(frameon=False, fontsize=9, loc="upper right")
    fig.tight_layout()
    fig.savefig(FIG / "p4_rain.png", transparent=True)
    plt.close(fig)
    # 3b. onset schematic: normal now -> congested at the target
    fig, ax = plt.subplots(figsize=(4.6, 1.45))
    ax.axhspan(0.85, 1.1, color="#DCEFE9")
    ax.axhspan(0.3, 0.70, color="#F6DED3")
    ax.plot([-45, -20, 0, 8, 15, 30], [0.95, 0.97, 0.93, 0.75, 0.58, 0.55], color="#17354A", lw=2)
    ax.plot([0], [0.93], "o", color="#087C79", ms=6)
    ax.plot([15], [0.58], "o", color="#D97B35", ms=6)
    ax.axvline(0, color="#9aa8b0", lw=0.8, ls="--")
    ax.text(-44, 1.0, "normal ≥ 85% of usual", fontsize=8.5, color="#1D6B68", va="center")
    ax.text(-44, 0.45, "congested < 70%", fontsize=8.5, color="#B5541C", va="center")
    ax.set_xticks([0, 15, 30], ["now", "+15", "+30 min"])
    ax.set_yticks([])
    ax.set_xlim(-45, 32)
    ax.set_ylim(0.3, 1.1)
    ax.spines["left"].set_visible(False)
    fig.savefig(FIG / "p4_onset.png", transparent=True)
    plt.close(fig)
    # 3d. one road on a black-rainstorm morning (viewer data: S11 segment 2537, Lung Cheung Road, 5 Aug 2025)
    example_fig()
    # 3e. LightGBM classifier importance (gain) summed by feature group, 15 min ahead, final model
    feature_groups_fig()
    # 3f. insight slide: three small panels
    fig, ax = plt.subplots(figsize=(3.8, 2.7))
    ax.bar(range(len(labels)), chg, color=[C_RAIN if v < 0 else C_BASE for v in chg], width=0.65)
    for i, v in enumerate(chg):
        ax.text(i, v + (-0.3 if v < 0 else 0.3), f"{v:+.1f}%".replace("-", "−"), ha="center",
                va="top" if v < 0 else "bottom", fontsize=9.5)
    ax.axhline(0, color="#9aa8b0", lw=0.8)
    ax.set_xticks(range(len(labels)), ticks)
    ax.set_xlabel("Radar rain (mm / 30 min)")
    ax.set_ylabel("Speed error change")
    ax.set_ylim(-11, 2)
    ax.set_yticks([-10, -5, 0])
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:+.0f}%".replace("-", "−") if v else "0%"))
    fig.savefig(FIG / "p4_i_rain.png", transparent=True)
    plt.close(fig)
    steps = [("81\nfeatures", 0.197), ("+ early\nwarning", 0.203), ("+ road\nnetwork", 0.205), ("14 months\nof data", 0.207)]
    fig, ax = plt.subplots(figsize=(3.8, 2.7))
    ax.plot(range(4), [v for _, v in steps], "-o", color=C_LGB, lw=2, ms=7)
    for i, (_, v) in enumerate(steps):
        ax.text(i, v + 0.015, f"{v:.3f}", ha="center", fontsize=9.5, color="#17354A")
    ax.set_xticks(range(4), [k for k, _ in steps], fontsize=9)
    ax.set_ylabel("Onset AP")
    ax.set_ylim(0, 0.3)
    ax.set_xlim(-0.4, 3.4)
    fig.savefig(FIG / "p4_i_steps.png", transparent=True)
    plt.close(fig)
    acc_w = json.loads((RES / "accidents.json").read_text())["results"]["TRAFFIC_ACCIDENT_warn"]
    fig, ax = plt.subplots(figsize=(3.8, 2.7))
    for i, r in enumerate(acc_w):
        v = 100 * (r["rate_ratio"] - 1)
        sig = r["ci_low"] == r["ci_low"] and r["ci_low"] > 1
        c = "#D97B35" if sig else "#8FA5B0"
        if r["ci_low"] == r["ci_low"]:
            ax.plot([i, i], [100 * (r["ci_low"] - 1), 100 * (r["ci_high"] - 1)], color=c, lw=3, alpha=0.55)
        ax.plot([i], [v], "o", color=c, ms=8)
        if i:
            ax.text(i + 0.12, v, f"{v:+.0f}%".replace("-", "−"), fontsize=9.5, va="center",
                    color="#B5541C" if sig else "#536B79", fontweight="bold" if sig else "normal")
    ax.axhline(0, color="#9aa8b0", lw=0.8)
    ax.set_xticks(range(len(acc_w)), ["none", "Amber", "Red", "Black"])
    ax.set_xlabel("Rainstorm warning")
    ax.set_ylabel("Accidents per hour")
    ax.set_ylim(-60, 100)
    ax.set_xlim(-0.4, len(acc_w) - 0.4)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:+.0f}%".replace("-", "−") if v else "0%"))
    fig.savefig(FIG / "p4_i_acc.png", transparent=True)
    plt.close(fig)
    # 3g. where the accuracy comes from: all slots vs. slots whose speed changed by >= 15% of usual, split into
    # slowing down and recovering (15 min, test months, from the viewer data: speeds rounded to 1 km/h)
    grp = changing_split()
    fig, ax = plt.subplots(figsize=(6.2, 2.0))
    bars(ax, list(grp), {"Usual speed": [v["nor"] for v in grp.values()],
                         "Speed stays": [v["pers"] for v in grp.values()],
                         "LightGBM": [v["q50"] for v in grp.values()]},
         [C_BASE, C_BASE2, C_LGB], lambda v: f"{v:.1f}")
    ax.set_ylabel("MAE (km/h)")
    ax.set_ylim(0, 12.5)
    ax.set_yticks([0, 5, 10])
    ax.tick_params(axis="x", labelsize=9.5)
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    fig.savefig(FIG / "p4_changing.png", transparent=True)
    plt.close(fig)
    # 3c. accidents per hour vs. no rain (S13), rate ratios with 95% CI
    acc = json.loads((RES / "accidents.json").read_text())["results"]
    panels = [("TRAFFIC_ACCIDENT_rain_bin", "Rain in the hour (mm, territory mean)", None),
              ("TRAFFIC_ACCIDENT_warn", "Rainstorm warning", ["none", "Amber", "Red", "Black"])]
    fig, axs = plt.subplots(1, 2, figsize=(8.6, 3.1), sharey=True, gridspec_kw={"width_ratios": [5, 4]})
    for ax, (key, xl, names) in zip(axs, panels):
        rows = acc[key]
        for i, r in enumerate(rows):
            v = 100 * (r["rate_ratio"] - 1)
            sig = r["ci_low"] == r["ci_low"] and r["ci_low"] > 1
            c = "#D97B35" if sig else "#8FA5B0"
            if r["ci_low"] == r["ci_low"]:
                ax.plot([i, i], [100 * (r["ci_low"] - 1), 100 * (r["ci_high"] - 1)], color=c, lw=3, alpha=0.55)
            ax.plot([i], [v], "o", color=c, ms=8)
            if i:
                ax.text(i + 0.12, v, f"{v:+.0f}%".replace("-", "−"), fontsize=10, va="center",
                        color="#B5541C" if sig else "#536B79", fontweight="bold" if sig else "normal")
        ax.axhline(0, color="#9aa8b0", lw=0.8)
        ax.axhline(75, color="#9aa8b0", lw=0.8, ls=":")
        ax.set_xticks(range(len(rows)), names or [r["level"] for r in rows])
        ax.set_xlabel(xl)
        ax.set_xlim(-0.4, len(rows) - 0.4)
    axs[1].text(len(acc["TRAFFIC_ACCIDENT_warn"]) - 0.45, 78, "studies abroad: +75%", fontsize=8.5, color="#536B79",
                ha="right", va="bottom")
    axs[0].set_ylabel("Accidents per hour\nvs. no rain (95% CI)")
    axs[0].set_ylim(-60, 100)
    axs[0].yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:+.0f}%".replace("-", "−") if v else "0%"))
    fig.tight_layout()
    fig.savefig(FIG / "p4_accidents.png", transparent=True)
    plt.close(fig)
    # 4. precursors (training months, 15 min)
    keep = {"often slow at the target time (slow_prior >= 0.3)": "Often slow at this time of day",
            "last week dropped over the same span (<= -0.15)": "Dropped at this time last week",
            "yesterday dropped over the same span (<= -0.15)": "Dropped at this time yesterday",
            "latest snapshots below the 15-min median (dev_ewm < dev_0 - 0.05)": "Latest snapshots dipping",
            "downstream congested within 1 km (network)": "Congested downstream (1 km)",
            "heavy rain within 3 km (area >= 10 mm/30 min)": "Heavy rain within 3 km",
            "heavy rain now (S7 now >= 5 mm/30 min)": "Heavy rain now",
            "rainstorm warning began <= 60 min ago": "Warning issued < 1 h ago",
            "any rain now (S7 now > 0.1)": "Any rain now"}
    d = pre[pre.condition.isin(keep)].copy()
    d["label"] = d.condition.map(keep)
    d = d.sort_values("lift")
    rainy = d.label.str.contains("rain|Warning", case=False)
    fig, ax = plt.subplots(figsize=(5.0, 3.3))
    ax.barh(d.label, d.lift, color=[C_RAIN if r else C_LGB for r in rainy], height=0.65)
    for y, (v, s) in enumerate(zip(d.lift, d.share_of_onsets)):
        ax.text(v + 0.15, y, f"×{v:.1f}  ({s:.0%} of onsets)", va="center", fontsize=8.5, color="#233D51")
    ax.axvline(1, color="#9aa8b0", lw=0.8, ls="--")
    ax.set_xlabel("Onset rate vs. average (lift)")
    ax.set_xlim(0, 14.5)
    fig.savefig(FIG / "p4_precursors.png", transparent=True)
    plt.close(fig)
    # 5. Part 3 equations (teammate's formulas, re-typeset)
    eqs = {"eq_warn": r"$s_{\mathrm{warn},i}=\mathrm{median}_{t\in W_i}(\mathrm{ratio}_{i,t})-1$",
           "eq_rain": r"$s_{\mathrm{rain},i}=\mathrm{median}_{t\in H_i}(\mathrm{ratio}_{i,t})-1$",
           "eq_fit": r"$s_{\mathrm{warn},i}=\alpha+b\,E_i+\varepsilon_i$",
           "eq_adj": r"$s_{\mathrm{warn\_adj},i}=s_{\mathrm{warn},i}-b\,(E_i-\bar{E})$"}
    for k, e in eqs.items():
        fig = plt.figure(figsize=(0.01, 0.01))
        fig.text(0, 0, e, fontsize=20, color="#17354A")
        fig.savefig(FIG / f"{k}.png", transparent=True, dpi=250, bbox_inches="tight", pad_inches=0.03)
        plt.close(fig)


# --- Slide helpers ----------------------------------------------------------------------------

def text(slide, x, y, w, h, paras, size=14, color=NAVY2, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
         fill=None, line=None, shape=MSO_SHAPE.RECTANGLE, margin=0.08, spacing=1.0):
    """paras: str or list of str / (str, dict) / list of runs [(str, dict), ...]; dict keys size, color, bold, italic."""
    sh = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        sh.adjustments[0] = 0.08
    if fill:
        sh.fill.solid()
        sh.fill.fore_color.rgb = rgb(fill)
    else:
        sh.fill.background()
    if line:
        sh.line.color.rgb = rgb(line)
        sh.line.width = Pt(1)
    else:
        sh.line.fill.background()
    sh.shadow.inherit = False
    tf = sh.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    for side in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, side, Inches(margin))
    if isinstance(paras, str):
        paras = [paras]
    for i, p in enumerate(paras):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.alignment = align
        para.line_spacing = spacing
        if isinstance(p, tuple) and isinstance(p[0], list):    # ([runs...], paragraph options)
            runs, popts = p
        else:
            runs, popts = (p if isinstance(p, list) else [p]), (p[1] if isinstance(p, tuple) else {})
        for r in runs:
            s, o = (r, {}) if isinstance(r, str) else r
            run = para.add_run()
            run.text = s
            f = run.font
            f.name = FONT
            f.size = Pt(o.get("size", size))
            f.bold = o.get("bold", bold)
            f.italic = o.get("italic", False)
            f.color.rgb = rgb(o.get("color", color))
        if "space" in popts:
            para.space_before = Pt(popts["space"])
    return sh


def title(slide, s, part=None, size=28):
    text(slide, 0.5, 0.35, 12.3, 0.75, s, size=size, color=NAVY, anchor=MSO_ANCHOR.MIDDLE)
    if part:
        text(slide, 9.8, 0.08, 3.3, 0.3, part.upper(), size=10, color=TEAL, bold=True, align=PP_ALIGN.RIGHT)


def _ratio(path):
    from PIL import Image
    with Image.open(path) as im:
        return im.width / im.height


def pic(slide, path, x, y, w=None, h=None):
    return slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w) if w else None, Inches(h) if h else None)


def notes(slide, s):
    slide.notes_slide.notes_text_frame.text = s


def table(slide, x, y, w, rows, col_w, size=12, row_h=0.5, header_fill=CARD):
    tb = slide.shapes.add_table(len(rows), len(rows[0]), Inches(x), Inches(y), Inches(w), Inches(row_h * len(rows))).table
    for j, cw in enumerate(col_w):
        tb.columns[j].width = Inches(cw)
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            c = tb.cell(i, j)
            c.fill.solid()
            c.fill.fore_color.rgb = rgb(header_fill if i == 0 else ("FFFFFF" if i % 2 else CARD2))
            c.margin_left = c.margin_right = Inches(0.08)
            c.margin_top = c.margin_bottom = Inches(0.04)
            tf = c.text_frame
            tf.word_wrap = True
            runs = val if isinstance(val, list) else [val]
            para = tf.paragraphs[0]
            for r in runs:
                if r == "\n":  # new paragraph inside the cell
                    para = tf.add_paragraph()
                    para.space_before = Pt(3)
                    continue
                s, o = (r, {}) if isinstance(r, str) else r
                run = para.add_run()
                run.text = s
                run.font.name = FONT
                run.font.size = Pt(o.get("size", size))
                run.font.bold = o.get("bold", i == 0)
                run.font.color.rgb = rgb(o.get("color", TEAL if i == 0 else NAVY2))
    return tb


def takeaway(slide, label, body, y=6.82):
    """Dark band with one-sentence conclusion at the bottom of a slide."""
    text(slide, 0.5, y, 12.33, 0.55, [[(label + "  ", {"bold": True, "color": "7BE1D2"}), (body, {"color": "FFFFFF"})]],
         size=13.5, fill=TEAL_D, anchor=MSO_ANCHOR.MIDDLE, margin=0.15)


def blank(prs):
    return prs.slides.add_slide([l for l in prs.slide_layouts if l.name == "Blank"][0])


# --- Slides -----------------------------------------------------------------------------------

def cover(prs):
    s = blank(prs)
    text(s, 0, 0, 13.333, 7.5, "", fill="152E42")
    text(s, 0.8, 2.0, 11.5, 1.2, "HK Road Conditions & Rainstorms", size=44, color="FFFFFF", bold=True)
    text(s, 0.8, 3.2, 11.5, 0.6, "Ranking roads, estimating slowdowns now, forecasting them ahead",
         size=22, color="7BE1D2")
    text(s, 0.8, 4.6, 11.5, 1.2, ["MSBD5001 Final Presentation",
                                  "HU Sitian 21327853  ·  LI Jieru 20945098  ·  QI Zihan 21371402"],
         size=16, color="D6E8EE")
    return s


def agenda(prs):
    s = blank(prs)
    title(s, "Agenda")
    items = [("01", "Introduction", "Motivation, what is missing, our three questions"),
             ("02", "Data Cleaning & Integration", "From raw feeds to one 15-minute table"),
             ("03", "Research Questions", "RQ1 Ranking  ·  RQ2 Estimating  ·  RQ3 Forecasting"),
             ("04", "Conclusion", "What we found, what it means, limitations")]
    for k, (n, a, b) in enumerate(items):
        y = 1.45 + k * 1.3
        text(s, 0.9, y, 1.3, 1.0, n, size=40, color=TEAL, bold=True, anchor=MSO_ANCHOR.MIDDLE)
        text(s, 2.3, y + 0.05, 9.5, 0.5, a, size=24, color=NAVY, bold=True)
        text(s, 2.3, y + 0.55, 9.5, 0.45, b, size=16, color=GREY)
        if k < len(items) - 1:
            line = s.shapes.add_connector(1, Inches(0.9), Inches(y + 1.17), Inches(12.3), Inches(y + 1.17))
            line.line.color.rgb = rgb("D2E4E3")
    notes(s, "Our talk has four parts: the introduction, data cleaning and integration, our three research "
             "questions — ranking, estimating and forecasting — and the conclusion.")
    return s


def part1(prs):
    out = []
    # 1.1 the expectation: rain should matter a lot
    s = blank(prs)
    title(s, "Introduction: Rainstorm Impacts on Hong Kong's High-Density Road Network", "Part 1 · Introduction", size=24)
    tiles = [("+87%", "chance of congestion on Dutch motorways in light rain, vs. dry", "Van Stralen et al., 2014 · Netherlands"),
             ("up to 30%", "less road capacity in heavy rain; speeds up to 16% lower", "FHWA Road Weather Management · United States"),
             ("~373", "vehicles per km of road: among the busiest roads in the world", "Transport Department · Hong Kong"),
             ("90 · 20 · 5", "Amber · Red · Black warnings in the 2024–25 wet seasons", "Hong Kong Observatory")]
    for k, (a_, b_, c_) in enumerate(tiles):
        x, y = 0.5 + (k % 2) * 6.25, 1.35 + (k // 2) * 2.25
        text(s, x, y, 6.05, 2.05, [(a_, {"size": 40, "bold": True, "color": TEAL}), (b_, {"size": 16, "space": 4}),
                                    (c_, {"size": 11, "color": GREY, "space": 6})], fill=CARD, margin=0.22,
             anchor=MSO_ANCHOR.MIDDLE)
    text(s, 0.5, 5.8, 12.33, 1.05, "To our knowledge, the first data-driven study to rank and forecast rain-time speeds "
         "across Hong Kong's whole road network.", size=17, color="FFFFFF", bold=True, fill=TEAL_D, anchor=MSO_ANCHOR.MIDDLE, margin=0.2)
    notes(s, "Everything suggests that rain should matter a lot for traffic. In the Netherlands, even light rain raises the "
             "chance of congestion on motorways by 87 percent. In the United States, heavy rain cuts road capacity by up to "
             "30 percent and speeds by up to 16 percent. Hong Kong's roads are "
             "among the busiest in the world — about 373 vehicles per kilometre — so a small loss of capacity can turn into a "
             "jam. And heavy rain is common: in our two wet seasons alone there were 90 Amber, 20 Red and 5 Black warnings. "
             "So we expected rain to cause major slowdowns, and to help us forecast them. To our knowledge, this is the "
             "first data-driven study to rank and forecast rain-time speeds across Hong Kong's whole road network. "
             "[Background, if asked: about 90% of daily trips use public transport, most of it on the roads (Transport "
             "Department). Record: 158.1 mm in one hour at the Observatory on 7 Sep 2023, the highest since 1884 — before our "
             "study period. In 2025 Hong Kong had four Black warnings within eight days (Jul–Aug), the first time in one "
             "year; 5 Aug 2025 lasted nearly 11 h, second longest on record (arXiv 2508.07600 — check against HKO). "
             "In the US, bad weather causes about 15% of congestion (FHWA, 2004–05; SHRP2 2013: 18% of delay). The +87% is for "
             "light rain (< 1 mm); "
             "heavy rain gives +77%, lower because in light rain cyclists switch to cars (Van Stralen et al. 2014, cited in "
             "Snelder & Calvert 2016). The 30% / 16% are US freeway ranges (FHWA Road Weather Management). Warning counts are issuances: "
             "an upgrade from Amber to Red counts again.]")
    out.append(s)
    # 1.2 literature review: prior work, its limits, and where we start
    s = blank(prs)
    title(s, "Literature Review: Rain and Traffic, from Single Roads to Hong Kong's Network", "Part 1 · Introduction", size=24)
    cards = [("Rain and traffic", "Single roads slow 4–10% in rain", "Does this hold across the whole network?",
              "Lam et al., 2013; Lam et al., 2008", "lit_network.png"),
             ("Forecasting", "Rain inputs, graph models: better on average", "Do they help when traffic changes suddenly?",
              "Jia et al., 2017; Wu et al., 2019; Zou et al., 2024", "lit_drop.png")]
    for k, (h_, f_, l_, c_, img) in enumerate(cards):
        x = 0.5 + k * 6.25
        text(s, x, 1.3, 6.08, 4.1, "", fill=CARD)
        pic(s, FIG / img, x + (6.08 - 2.25 * _ratio(FIG / img)) / 2, 1.42, h=2.25) if k == 0 else pic(s, FIG / img, x + 0.25, 1.42, w=5.6)
        text(s, x, 3.75, 6.08, 1.65, [(h_, {"size": 13, "bold": True, "color": TEAL}),
                                       (f_, {"size": 18, "bold": True, "space": 2}),
                                       (l_, {"size": 14.5, "italic": True, "color": GREY, "space": 3}),
                                       (c_, {"size": 10, "color": GREY, "space": 5})], margin=0.22)
    rqs = [("RQ1 Ranking", "Which roads slow down most in rainstorms?"),
           ("RQ2 Estimating", "How well can current slowdowns be estimated from rainfall?"),
           ("RQ3 Forecasting", "Can slowdowns be forecast 15–30 minutes ahead?")]
    for k, (l_, q_) in enumerate(rqs):
        text(s, 0.5 + k * 4.18, 5.6, 3.97, 1.1, [(l_, {"size": 14, "bold": True, "color": TEAL}),
                                                 (q_, {"size": 15, "space": 3})], margin=0.1)
    text(s, 7.8, 6.75, 5.0, 0.35, "→  Data usability", size=13, color=TEAL, bold=True,
         align=PP_ALIGN.RIGHT, margin=0.02)
    notes(s, "Before starting, we looked at what others have done. In Hong Kong, studies of single roads found speeds "
             "4 to 10 percent lower in rain; across the whole network the effect has only been modelled. Forecasting "
             "studies found that rain inputs and graph models improve accuracy on average. So two things are open: does "
             "the rain effect hold across the whole network, and do these models help when traffic changes suddenly? "
             "Earlier studies looked at a few roads, with rain-gauge data that the Observatory sells or provides on "
             "request. We use only free open data, covering the whole network — about 780 detectors and 4,400 road "
             "segments. But these data come with gaps, errors and mismatched formats, which is where our data part starts. Our three questions: which roads "
             "slow down most, how well the current slowdown can be estimated from rain, and whether it can be forecast "
             "15 to 30 minutes ahead. [If asked: historical rain-gauge data are a paid request service at the "
             "Observatory (e.g. hourly rainfall at 49 stations for about three years, about HKD 4,200); the station API "
             "is live only, not archived. We do not know how earlier studies obtained their data.]")
    out.append(s)
    # 1.3 data map: what we have and where each source is used
    s = blank(prs)
    title(s, "Data: Hong Kong's Official Open Traffic and Weather Sources", "Part 2 · Cleaning & Integration", size=26)
    WX = "EAEFF5"   # weather panel: light blue-grey; traffic panel uses CARD
    panels = [("TRANSPORT DEPARTMENT", TEAL, CARD, 0.5, 5.0, "src_td.png",
               [("S1 · S2", "Detectors", "~780 · every 30 s"), ("S11 · S12", "Segments", "~4,400 · every 2 min"),
                ("S13", "Traffic news", "Accidents · closures")]),
              ("HONG KONG OBSERVATORY", NAVY, WX, 5.6, 5.0, "src_hko.png",
               [("S3", "District rain", "18 districts · hourly"), ("S7", "Radar rain", "2 km grid · 2 h ahead"),
                ("S4 · S5", "Warnings", "Rainstorm · typhoon")]),
              ("CALENDAR · 1823", GREY, "F2F2F2", 10.7, 2.13, "src_cal.png", [("S6", "Holidays", "")])]
    for lab, col, fill, x, w, img, items in panels:
        text(s, x, 1.25, w, 0.3, lab, size=11, color=col, bold=True, margin=0.02)
        text(s, x, 1.55, w, 2.25, "", fill=fill)
        if len(items) > 1:
            iw = 2.09 * _ratio(FIG / img)
            pic(s, FIG / img, x + 0.08, 1.63, h=2.09)
            for j, (id_, name, desc) in enumerate(items):
                text(s, x + iw + 0.2, 1.68 + j * 0.69, w - iw - 0.25, 0.66,
                     [[(id_ + "  ", {"bold": True, "color": TEAL, "size": 11}), (name, {"bold": True, "size": 13})],
                      (desc, {"size": 10.5, "color": GREY, "space": 1})], margin=0.02)
        else:
            pic(s, FIG / img, x + (w - 1.55 * _ratio(FIG / img)) / 2, 1.63, h=1.55)
            text(s, x, 3.22, w, 0.5, [[(items[0][0] + "  ", {"bold": True, "color": TEAL, "size": 11}),
                                       (items[0][1], {"bold": True, "size": 13})]], align=PP_ALIGN.CENTER, margin=0.02)
    flows = [("Detectors  +  rain · warnings · holidays", "Detector × 15 min", "RQ1 Ranking  ·  RQ2 Estimating"),
             ("Segments  +  radar · rain · warnings · holidays", "Segment × 15 min", "RQ3 Forecasting"),
             ("Traffic news  +  rain · warnings · holidays", "Accidents per hour", "RQ3 · accidents in rain")]
    for k, (src, tab, use) in enumerate(flows):
        y = 4.05 + k * 0.72
        text(s, 0.5, y, 4.75, 0.6, src, size=15, bold=True, fill=CARD, anchor=MSO_ANCHOR.MIDDLE, margin=0.15)
        s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(5.33), Inches(y + 0.15), Inches(0.42), Inches(0.32))
        text(s, 5.83, y, 2.75, 0.6, tab, size=15, color="FFFFFF", bold=True, fill=NAVY2, anchor=MSO_ANCHOR.MIDDLE,
             align=PP_ALIGN.CENTER, margin=0.1)
        s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(8.66), Inches(y + 0.15), Inches(0.42), Inches(0.32))
        text(s, 9.16, y, 3.67, 0.6, use, size=15, color="FFFFFF", bold=True, fill=TEAL_D, anchor=MSO_ANCHOR.MIDDLE,
             margin=0.15)
    for sh in s.shapes:
        if sh.shape_type == 1 and sh.auto_shape_type == MSO_SHAPE.RIGHT_ARROW:
            sh.fill.solid(); sh.fill.fore_color.rgb = rgb(TEAL); sh.line.fill.background(); sh.shadow.inherit = False
    text(s, 0.5, 6.3, 12.3, 0.7, ["Sources: Transport Department  ·  Hong Kong Observatory  ·  1823 (public holidays)",
         ("Also collected, not used: S8 daily rainfall  ·  S9 · S10 smart-lamppost detectors  ·  "
          "S14 segment route numbers", {"space": 4})], size=13, color=GREY, margin=0.02)
    notes(s, "Here is everything we use — all free open data from two official providers. From the Transport "
             "Department: raw readings from about 780 detectors every 30 seconds, and the department's own speeds, every "
             "two minutes, for "
             "about 4,400 road segments, with the road network. From the Observatory: hourly rainfall for 18 "
             "districts, a radar rain nowcast on a 2-km grid, and rainstorm and typhoon warnings. Plus public "
             "holidays. Detectors with rain, warnings and holidays become a detector-by-15-minute table for RQ1 and "
             "RQ2; segments with radar rain become a segment-by-15-minute table for RQ3; traffic news gives hourly accident "
             "counts, to see whether rain brings more accidents. [If asked: holidays come from 1823; most files were downloaded from the DATA.GOV.HK archive, warnings directly from the Observatory. Same sources as "
             "Bai et al. 2021 and Woo & Wong 2017. Also collected: S8 daily "
             "rainfall at the Observatory, S9/S10 smart-lamppost detectors, S14 segment route numbers. Cleaning "
             "principles: raw data never changed; ambiguous records dropped, not guessed, and every exclusion logged; "
             "missing is not zero, so gaps are tracked as coverage, never filled; judgement calls get a baseline and "
             "a strict variant; validated after cleaning. Scale in the three study months: 332.9 M lane readings, "
             "3.0% removed; 247.7 M segment records linked to the road network; 5,556 traffic-news messages merged "
             "into 1,991 incidents.]")
    out.append(s)
    # 1.4 problems and handling
    s = blank(prs)
    title(s, "Data Cleaning: From the Textbook to Real-World Data", "Part 2 · Cleaning & Integration", size=26)
    cols = [("1", "General rule", "EEF5F4", None,
             [("Offline readings", "removed"), ("Duplicate file copies (up to 9%)", "deduplicated"),
              ("Short gaps (≤ 30 min)", "interpolated, flagged"),
              ("District missing from rain bulletin", "filled with 0 mm (HKO lists only rainy districts)")]),
            ("2", "Judgement call", "D9EAE7", "clean_stuck.png",
             [("One detector: 55% of 100% occupancy", "that month out; rest kept (may be jams)"),
              ("5 direction references disagree", "")]),
            ("3", "No perfect answer", "BFDCD8", "clean_zero.png",
             [("0 vehicles, yet a speed (20%)", "speed from readings with vehicles"),
              ("27–47% of time periods not archived", "recorded as coverage; long gaps never filled"),
              ("Incidents: no coordinates", "never guessed from place names"),
              ("Rain < 0.5 mm/h not listed", "counted as 0")])]
    for k, (n_, head, fill, img, items) in enumerate(cols):
        x = 0.5 + k * 4.15
        text(s, x, 1.35, 3.95, 5.6, "", fill=fill)
        text(s, x, 1.45, 3.95, 0.5, [[(n_ + "  ", {"bold": True, "color": TEAL, "size": 22}),
                                      (head, {"bold": True, "color": NAVY, "size": 19})]], margin=0.22)
        if img and k == 1:
            pic(s, FIG / img, x + 0.42, 2.05, w=3.1)
        elif img:
            pic(s, FIG / img, x + 0.2, 2.12, w=3.55)
        else:
            text(s, x, 2.05, 3.95, 1.75, [("2.9%", {"size": 60, "bold": True, "color": TEAL}),
                                          ("9.8 M of 333 M readings offline", {"size": 13, "color": GREY})],
                 align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        def block(its, y, h, first=True):
            paras = []
            for j, (prob, fix) in enumerate(its):
                paras += [(prob, {"bold": True, "size": 14, "color": NAVY, "space": 0 if (j == 0 and first) else 9}),
                          ([("→ ", {"bold": True, "color": TEAL, "size": 13}), (fix, {"color": TEAL_D, "size": 13})],
                           {"space": 1})]
            text(s, x, y, 3.95, h, paras, margin=0.22)
        text(s, x + 2.9, 6.64, 0.9, 0.28, "etc.", size=12, color=GREY, align=PP_ALIGN.RIGHT, margin=0.02)
        if k != 1:
            block(items, 3.95, 2.6)
            continue
        # column 2: first item, then the direction item with a small agreement table, then the rest
        block(items[:1], 3.68, 0.85)
        text(s, x + 0.2, 4.68, 3.6, 0.3, items[1][0], size=14, bold=True, color=NAVY, margin=0.02)
        dirs = [["Reference", "Agree", "e.g. AID01101"], ["S2 rotation", "97.5%", "100° (E)"],
                ["S2 direction", "95.3%", "South East"], ["S1 direction", "81.5%", "South East"],
                ["S12 geometry", "54.9%", "99.6° (E)"], ["S2 road name", "43.6%", "…Eastbound"]]
        tb = table(s, x + 0.22, 5.02, 3.5, dirs, [1.3, 0.75, 1.45], size=9.5, row_h=0.22, header_fill="C9E0DD")
        for i in range(len(dirs)):
            tb.rows[i].height = Inches(0.22)
            for j in range(3):
                c = tb.cell(i, j); c.margin_top = c.margin_bottom = Inches(0.0)
                if i == 1:
                    for r in c.text_frame.paragraphs[0].runs:
                        r.font.bold = True; r.font.color.rgb = rgb(TEAL_D)
    notes(s, "Cleaning went from easy to hard. Some cases were textbook: 2.9 percent of the readings — 9.8 million "
             "of 333 million — are flagged offline by the source; we removed them, as in class. Duplicate file copies "
             "were deduplicated, short gaps interpolated and flagged, and a district missing from the hourly rain "
             "bulletin was filled with zero, because the Observatory lists only districts with rain. [Short gaps: 1–2 "
             "missing 15-minute slots between two present ones, linear interpolation, flagged, 25,787 slots, not used "
             "for the usual-speed baseline; 3 of 2,232 rain hours had no bulletin and were set to the mean of the hour "
             "before and after, flagged. 58 malformed radar files were kept out. Longer gaps in the 30-second archive "
             "are never filled; coverage is recorded per slot.] Others needed judgement. Readings at 100 percent occupancy "
             "can be a real jam — a stopped car fills the detector — but 55 percent of all of them came from one "
             "detector in one month. This detector on Tuen Mun Road sits at 100 percent for the whole of May while its "
             "neighbour follows the daily traffic. So we excluded that detector-month and kept the rest. Five "
             "direction references disagree; we compared them and use the one that agrees best with the majority. "
             "For example, detector AID01101 on Aberdeen Praya Road: the rotation says 100 degrees, roughly east; the "
             "direction text says South East; the road name says Eastbound; the road geometry says 99.6 degrees. "
             "The majority is east, and the rotation agrees with the majority for 97.5 percent of detectors. "
             "These are decisions we could reach only after analysing the data. And some "
             "problems have no perfect answer. One in five readings has no vehicles but still reports a speed — always "
             "exactly a speed limit. We cannot know what the road was like, so speed comes only from readings with "
             "vehicles. Parts of the archive are simply missing, so we record coverage and never fill; traffic news has "
             "no coordinates, and we never guess them; very light rain is not listed, so it counts as zero. [Details, if asked: offline = valid N in S1, 9.8 M rows; the "
             "faulty device is TDS90023, May 2024, 100% occupancy in 99% of its rows, 249,377 of 450,179 100%-occupancy rows (55.4%); 200,802 such rows kept; 0.25 M rows excluded; duplicate copies 113 / 2,261 / 2,096 extra files; 58 malformed radar files; S1 own direction agrees only 81.5%; strict variant also "
             "removes speeds of 160–300 km/h; S2 rotation agrees best with S12 geometry (97.5%), originals kept; 3 of "
             "2,232 rain hours had no bulletin and were interpolated, kept as gaps in the strict variant; 5,556 traffic-news "
             "messages merged into 1,991 incidents with evidence-based end times. Archive gaps: 27.0% (2024-05), 46.6% "
             "(2025-07), 41.0% (2025-08) of 30-s periods.]")
    out.append(s)
    return out


def part3(prs):
    """Teammate's Part 3: content unchanged (text, formulas, figures), only re-laid out in the common style."""
    z = zipfile.ZipFile(P3)
    med = FIG / "p3"
    med.mkdir(parents=True, exist_ok=True)
    for n in ("image5", "image9", "image10", "image11", "image12", "image13", "image14", "image15"):
        (med / f"{n}.png").write_bytes(z.read(f"ppt/media/{n}.png"))
    out = []
    s = blank(prs)
    title(s, "RQ1. Which roads are most sensitive to rainfall in Hong Kong?", "Part 3 · RQ1 Ranking")
    cards = [("1. Warning-based sensitivity", "Speed reduction during Red / Black Rainstorm Warnings (Wᵢ)", "eq_warn"),
             ("2. Rainfall-based sensitivity", "Speed eduction when local rainfall ≥ 10 mm/h (Hᵢ)", "eq_rain"),
             ("3. Exposure-adjusted sensitivity", "Compare road sensitivity at a common rainfall exposure level.", None)]
    for k, (a, b, eq) in enumerate(cards):
        y = 1.25 + k * 1.0
        text(s, 0.5, y, 7.4, 0.88, [(a, {"size": 16, "bold": True, "color": "075F5B"}), (b, {"size": 13, "space": 2})],
             fill=CARD, margin=0.14, anchor=MSO_ANCHOR.MIDDLE)
        if eq:
            pic(s, FIG / f"{eq}.png", 8.15, y + 0.24, h=0.38)
    pic(s, med / "image5.png", 0.5, 4.35, w=7.4)
    steps = [("Step 1 · Measure rainfall exposure", "Mean local rainfall during Red and Black warnings, Eᵢ", None),
             ("Step 2 · Fit linear regression", None, "eq_fit"),
             ("Step 3 · Adjust for unequal exposure", None, "eq_adj")]
    for k, (a, b, eq) in enumerate(steps):
        y = 4.3 + k * 0.95
        text(s, 8.15, y, 4.7, 0.4, a, size=15, color=TEAL, bold=True)
        if b:
            text(s, 8.15, y + 0.38, 4.7, 0.45, b, size=13)
        if eq:
            pic(s, FIG / f"{eq}.png", 8.25, y + 0.42, h=0.4)
    out.append(s)
    s = blank(prs)
    title(s, "RQ1. Which roads are most sensitive to rainfall in Hong Kong?", "Part 3 · RQ1 Ranking")
    pic(s, med / "image11.png", 0.5, 1.2, h=5.9)
    pic(s, med / "image9.png", 6.9, 1.15, h=3.15)
    pic(s, med / "image10.png", 6.9, 4.45, h=2.2)
    pic(s, med / "image12.png", 9.65, 4.45, h=1.75)
    text(s, 9.55, 6.25, 3.6, 0.9, "Top-100 overlap across three metrics highlights priority roads for traffic management.",
         size=12.5, color=NAVY, bold=True)
    out.append(s)
    s = blank(prs)
    title(s, "RQ2. How accurately can traffic speed ratios be estimated?", "Part 3 · RQ2 Estimating")
    groups = [("Temporal features (3)", ["Time of day", "Day type", "Public holiday indicator"],
               "Capture regular traffic patterns across different times.", 0.5, 1.25, 2.2),
              ("Rainfall features (3)", ["Current-hour rainfall midpoint", "Current-hour rainfall upper bound",
                                         "Previous-hour rainfall midpoint"],
               "Capture the intensity and persistence of local rainfall.", 0.5, 3.6, 2.2),
              ("Road & dry-weather traffic (7)", ["Latitude & longitude", "Road bearing", "District", "Number of lanes",
                                                  "Dry-weather baseline speed", "Dry-weather baseline occupancy"],
               "Account for road and typical traffic conditions.", 6.75, 1.25, 3.05),
              ("Weather warning (1)", ["Rainstorm warning level"], "Represent city-wide severe weather conditions.",
               6.75, 4.45, 1.35)]
    for a, items, note, x, y, h in groups:
        text(s, x, y, 6.05, h, [(a, {"size": 16, "bold": True, "color": "075F5B"})]
             + [("•  " + i, {"size": 14, "space": 2}) for i in items] + [(note, {"size": 12, "color": TEAL, "space": 6})],
             fill=CARD, margin=0.15)
    models = [("Baseline", "Always estimate ratio = 1", "No speed reduction"),
              ("Ridge regression", "Linear model", "L2 regularization"),
              ("LightGBM", "Nonlinear model", "Gradient-boosted trees"),
              ("5-fold cross-validation", "", "")]
    text(s, 0.5, 6.05, 1.3, 0.9, "Models", size=16, color=TEAL, bold=True, anchor=MSO_ANCHOR.MIDDLE)
    for k, (a, b, c) in enumerate(models):
        text(s, 1.8 + k * 2.75, 6.0, 2.6, 1.0, [q for q in [(a, {"size": 15, "bold": True, "color": NAVY}), (b, {"size": 13}),
                                                             (c, {"size": 12, "color": GREY})] if q[0]], align=PP_ALIGN.CENTER,
             anchor=MSO_ANCHOR.MIDDLE, line="C9D6D9")
    out.append(s)
    s = blank(prs)
    title(s, "RQ2. How accurately can traffic speed ratios be estimated?", "Part 3 · RQ2 Estimating")
    text(s, 0.5, 1.2, 5.3, 0.4, "Model comparison experiment", size=16.5, color=TEAL)
    text(s, 0.5, 1.65, 5.3, 2.0, [[("Wet MAE: ", {"bold": True}), "MAE of speed ratios when local rainfall > 0 mm/h."],
                                   ([("Severe MAE: ", {"bold": True}), "MAE of speed ratios during Red or Black Rainstorm "
                                                                        "Warnings."], {"space": 6}),
                                   ([("→ LightGBM is best using all 14 features", {"bold": True, "color": "C0392B"})],
                                    {"space": 10})], size=14)
    pic(s, med / "image15.png", 6.0, 1.15, w=6.85)
    text(s, 0.5, 4.05, 6.0, 0.4, "Feature ablation experiment", size=16.5, color=TEAL)
    pic(s, med / "image13.png", 0.5, 4.5, w=6.6)
    pic(s, med / "image14.png", 7.35, 4.15, w=5.5)
    out.append(s)
    return out


def part4(prs, t, o, nn, rb, rbv):
    out = []
    a15, a30 = o[15]["methods"]["LightGBM P(congested)"], o[30]["methods"]["LightGBM P(congested)"]
    # 4.1 method: features, models, setup
    s = blank(prs)
    title(s, "RQ3. Can a slowdown be forecast 15–30 minutes ahead?", "Part 3 · RQ3 Forecasting")
    fg = feature_groups()
    heads = [("1", "Feature engineering", "EEF5F4"), ("2", "Models", "D9EAE7"), ("3", "Setup", "BFDCD8")]
    for k, (n_, head, fill) in enumerate(heads):
        x = 0.5 + k * 4.15
        text(s, x, 1.3, 3.95, 5.55, "", fill=fill)
        text(s, x, 1.4, 3.95, 0.5, [[(n_ + "  ", {"bold": True, "color": TEAL, "size": 22}),
                                     (head, {"bold": True, "color": NAVY, "size": 19})]], margin=0.22)
    # 1 features
    text(s, 0.72, 2.05, 3.6, 0.35, "Importance, 15 min ahead", size=12.5, color=GREY)
    pic(s, FIG / "p4_featgroups.png", 0.6, 2.4, w=3.75)
    text(s, 0.72, 5.3, 3.6, 1.2, [("97 features", {"bold": True, "size": 20, "color": TEAL}),
                                   ("known at forecast time  (RQ2: 14)", {"size": 13, "color": NAVY2})], margin=0.02)
    # 2 models
    x = 4.65
    for y, lab, chips, fill, fc in [(2.1, "Baselines", ["Speed stays", "Usual speed"], "FFFFFF", NAVY2),
                                    (4.1, "Enhanced", ["LightGBM", "Graph WaveNet"], TEAL_D, "FFFFFF")]:
        text(s, x + 0.22, y, 3.5, 0.35, lab.upper(), size=12, color=GREY, bold=True, margin=0.02)
        for j, c in enumerate(chips):
            text(s, x + 0.22, y + 0.42 + j * 0.62, 3.5, 0.5, c, size=16, color=fc, bold=fill != "FFFFFF", fill=fill,
                 align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text(s, x + 0.22, 3.55, 3.5, 0.5, "↓", size=24, color=TEAL, bold=True, align=PP_ALIGN.CENTER,
         anchor=MSO_ANCHOR.MIDDLE)
    # 3 setup
    x = 8.8
    text(s, x + 0.22, 2.05, 3.5, 0.75, [("Speed in 15 / 30 min", {"bold": True, "size": 16, "color": NAVY}),
                                         ("as a range (10–90%)", {"size": 13, "color": NAVY2})], margin=0.02)
    pic(s, FIG / "p4_onset.png", x + 0.12, 2.85, w=3.7)
    text(s, x + 0.22, 4.3, 3.5, 0.4, [[("Onset", {"bold": True, "color": NAVY}),
                                        (f": ~{o[15]['base_rate']:.0%} of cases", {"color": NAVY2})]], size=14,
         margin=0.02)
    text(s, x + 0.22, 4.9, 3.5, 0.3, "SPLIT BY TIME", size=12, color=GREY, bold=True, margin=0.02)
    for j, (lab, c) in enumerate([("Train  Apr–Oct 2024, Apr–Jul 2025", TEAL_D), ("Validate  Aug 2025", "5E9C9A"),
                                  ("Test  Sep–Oct 2025", ORANGE)]):
        text(s, x + 0.22, 5.25 + j * 0.48, 3.5, 0.4, lab, size=12, color="FFFFFF", bold=True, fill=c,
             align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    f15, f30 = fg[15], fg[30]
    notes(s, "RQ2 explained the speed right now. RQ3 asks the next question: can we see a slowdown 15 to 30 minutes "
             "before it happens? We use the S11 speeds of about 4,400 road segments covering the whole network, every "
             "15 minutes. First, features. RQ2 used 14; we built 97, all known at the moment of the forecast. The chart "
             f"shows what the model relies on: recent speeds of the road itself, about {f15['Recent speeds'][0]:.0f} "
             f"percent, and its usual pattern, {f15['Usual pattern'][0]:.0f} percent. Rain is only about "
             f"{f15['Rain · warnings'][0]:.0f} percent — the opposite of RQ2, where rainfall was the top feature. "
             "Second, models: two simple baselines — the speed stays the same, and the usual speed at that time — "
             "and two enhanced models, LightGBM and Graph WaveNet, a graph neural network that uses the road network. "
             "Third, the setup: we forecast the speed as a range, not just one number, and the probability of "
             "congestion. Our main target is a congestion onset — normal now, congested later — which is only about "
             "1 percent of cases. Training, validation and test are split by time. "
             f"[Feature groups (count, gain share 15 / 30 min): recent speeds {f15['Recent speeds'][1]} features, "
             f"{f15['Recent speeds'][0]:.0f}% / {f30['Recent speeds'][0]:.0f}%; usual pattern {f15['Usual pattern'][1]}, "
             f"{f15['Usual pattern'][0]:.0f}% / {f30['Usual pattern'][0]:.0f}%; road network "
             f"{f15['Road network'][1]}, {f15['Road network'][0]:.0f}% / {f30['Road network'][0]:.0f}%; rain and "
             f"warnings {f15['Rain · warnings'][1]}, {f15['Rain · warnings'][0]:.1f}% / {f30['Rain · warnings'][0]:.1f}%; "
             f"calendar {f15['Calendar'][1]}, {f15['Calendar'][0]:.1f}% / {f30['Calendar'][0]:.1f}%. Gain of the final "
             "LightGBM classifier. Further ahead, the usual pattern matters more.] "
             "[Feature engineering: speeds as ratios to the segment's usual speed, so roads of different speed limits "
             "are comparable; 2-minute snapshots smoothed (exponential average, trend, variability) against noise; "
             "rain on a log scale for the skewed rainfall; the speed feed is about 6 minutes late and the radar "
             "nowcast about 10, and we use only what is known then; missing values handled natively by LightGBM.] "
             f"[Imbalance: onsets are {o[15]['base_rate']:.1%} / {o[30]['base_rate']:.1%} of normal slots, so accuracy "
             "is meaningless (99% by always saying no); we report average precision and recall at 80% precision. All "
             "rainstorm days are kept, other days sampled at 20%; no class weights.] "
             "[Target: median speed (km/h) of the 15-minute slot, as 10 / 50 / 90% quantiles; P(normal / slow / "
             "congested): normal ≥ 85% of usual, congested < 70%. Onset: normal at forecast time, congested at the "
             f"target. LightGBM: three quantile models + a 3-class classifier; Graph WaveNet: official code on a GPU. "
             f"Final model fit on {t[15]['train_rows'] / 1e6:.1f} M sampled rows (train + validation); scored once on "
             f"{t[15]['validation_rows'] / 1e6:.1f} M test rows.] "
             "[If asked why 15 minutes: traffic comes every 30 s to 2 min but rainfall only every 30 to 60 min; 15 min "
             "divides both. Shorter slots are noisy and add no rain information; longer ones average away short jams.]")
    out.append(s)
    # 4.2 one road on a black-rainstorm morning
    s = blank(prs)
    title(s, "Case Study: A Black-Rainstorm Morning on Lung Cheung Road", "Part 3 · RQ3 Forecasting")
    text(s, 0.5, 1.12, 12.3, 0.4, "5 Aug 2025  ·  Black rainstorm warning  ·  near Choi Hung  (validation month)",
         size=16.5, color=TEAL)
    pic(s, FIG / "p4_example.png", (13.333 - 11.4) / 2, 1.6, w=11.4)
    notes(s, "Before the numbers, one road. This is Lung Cheung Road on the morning of 5 August 2025, under a Black "
             "rainstorm warning, near Choi Hung. Lung Cheung Road also appears twice in RQ1's top 15, at other points. The dark line is the actual "
             "speed, the dashed line the usual speed, and the teal line our forecast made 15 minutes earlier, with its "
             "80 percent interval. For most of the morning the forecast follows the road closely. But at 10 o'clock "
             "the speed suddenly falls to about 8 kilometres per hour. Fifteen minutes earlier the road looked normal, "
             "and the model gave a congestion probability of only about 0.1. It sees the slowdown only once it has "
             "started: the next forecast follows. This is the pattern we see across the network. "
             "[5 Aug 2025 is in the validation month: predictions come from the model fit on the training months only. "
             "The test months, September to October 2025, had no Red or Black warning. Segment from S11; rain is the "
             "radar (S7) estimate for the next 30 minutes at the segment, as known at forecast time. RQ1's two "
             "top-15 detectors are near Lung Cheung Road Park and Ching Cheung Road, further west.]")
    out.append(s)
    # 4.3 results
    s = blank(prs)
    title(s, "Forecast Accuracy: Baselines versus Enhanced Models", "Part 3 · RQ3 Forecasting")
    text(s, 0.5, 1.15, 6.0, 0.4, "Speed error: MAE, lower is better", size=16.5, color=TEAL)
    pic(s, FIG / "p4_mae.png", 0.9, 1.5, h=3.05)
    text(s, 6.85, 1.15, 6.0, 0.4, "Congestion onsets: AP, higher is better", size=16.5, color=TEAL)
    pic(s, FIG / "p4_ap.png", 7.25, 1.5, h=3.05)
    text(s, 0.5, 4.75, 6.0, 0.35, "When the speed changes by ≥ 15%  (15 min ahead)", size=14, color=TEAL)
    pic(s, FIG / "p4_changing.png", 0.6, 5.1, h=1.85)
    m = {h: t[h]["scores"]["all"] for h in (15, 30)}
    cut = [100 * (1 - m[h]["mae_kmh"]["model"] / m[h]["mae_kmh"]["persistence"]) for h in (15, 30)]
    cutg = [100 * (1 - nn[f"{h} min"]["mae_kmh"] / nn[f"{h} min"]["mae_persistence_kmh"]) for h in (15, 30)]
    rec = sorted([round(100 * a15["recall_at_p80"]), round(100 * a30["recall_at_p80"])])
    big = [(0.7, 3.0, f"−{min(cut):.0f} to −{max(cutg):.0f}%", TEAL, "speed error vs. \"speed stays\""),
           (7.05, 1.75, f"{rec[0]}–{rec[1]}%", ORANGE, "of onsets caught at 80% precision")]
    for j, (_, w, num, c, lab) in enumerate(big):
        text(s, 7.25, 4.95 + j * 0.95, 2.9, 0.8, num, size=32, color=c, bold=True, anchor=MSO_ANCHOR.MIDDLE)
        text(s, 10.2, 4.95 + j * 0.95, 2.8, 0.8, lab, size=14, color=NAVY2, anchor=MSO_ANCHOR.MIDDLE)
    ap_x = [a15["ap"] / meth15 for meth15 in [o[15]["methods"]["average: slow_prior"]["ap"]]][0]
    notes(s, "Speed itself is predictable — but mostly because traffic is usually stable. Both models beat 'the speed stays the same' by about 19 to 27 percent; "
             f"Graph WaveNet has the lowest error, {nn['15 min']['mae_kmh']:.1f} to {nn['30 min']['mae_kmh']:.1f} kilometres "
             f"per hour, about {m[15]['mae_pct_of_normal']['model']:.0f} percent of the usual speed. Congestion onsets are "
             f"a different story. Here the baselines are how often the road is slow at that time of day, and a "
             f"simple logistic formula. LightGBM, built for this target, reaches an average precision of about "
             f"{a15['ap']:.2f} — the best of all methods — but if we demand 80 percent precision it catches only "
             f"{rec[0]} to {rec[1]} percent of onsets. The bottom chart shows where the accuracy comes from: on the "
             f"12 percent of slots where the speed really changed, the error is about three times larger, and the model "
             f"is only about as good as the usual speed: slightly better when a road slows down, slightly worse when a "
             f"jam clears and the road returns to normal. "
             f"[Details: MAE LightGBM {m[15]['mae_kmh']['model']:.2f} / {m[30]['mae_kmh']['model']:.2f}, Graph WaveNet "
             f"{nn['15 min']['mae_kmh']:.2f} / {nn['30 min']['mae_kmh']:.2f} km/h (15 / 30 min), ~0.06 in RQ2's ratio units; "
             f"LightGBM's 80% intervals cover 80%; when it says P(slow) ≥ 0.8 it is right "
             f"{m[15]['confident_slow']['0.8']['precision']:.0%} of the time. Onset AP LightGBM {a15['ap']:.2f} / "
             f"{a30['ap']:.2f} vs. average baseline {o[15]['methods']['average: slow_prior']['ap']:.2f} / "
             f"{o[30]['methods']['average: slow_prior']['ap']:.2f} ({ap_x:.1f}× at 15 min, "
             f"{a30['ap'] / o[30]['methods']['average: slow_prior']['ap']:.1f}× at 30 min) and Graph WaveNet "
             f"{nn['15 min']['onset_ap']:.2f} / {nn['30 min']['onset_ap']:.2f}; recall {a15['recall_at_p50']:.0%} at 50% "
             f"Where the accuracy comes from: in the test months {m[15]['slow_or_congested_share']:.0%} of slots are slow or "
             f"congested, so 'always normal' is already right ~{1 - m[15]['slow_or_congested_share']:.0%}; when the model "
             f"says P(normal) ≥ 0.95 (covering {m[15]['confident_normal_0.95']['share']:.0%} of slots) it is right "
             f"{m[15]['confident_normal_0.95']['precision']:.1%}. On slots whose speed changed by ≥ 15% of usual "
             f"({t[15]['scores']['changing (>=15% of normal)']['slots'] / m[15]['slots']:.0%} of slots), MAE LightGBM "
             f"{t[15]['scores']['changing (>=15% of normal)']['mae_kmh']['model']:.2f} vs. speed stays "
             f"{t[15]['scores']['changing (>=15% of normal)']['mae_kmh']['persistence']:.2f} vs. usual speed "
             f"{t[15]['scores']['changing (>=15% of normal)']['mae_kmh']['normal']:.2f} km/h (30 min: "
             f"{t[30]['scores']['changing (>=15% of normal)']['mae_kmh']['model']:.2f} / "
             f"{t[30]['scores']['changing (>=15% of normal)']['mae_kmh']['persistence']:.2f} / "
             f"{t[30]['scores']['changing (>=15% of normal)']['mae_kmh']['normal']:.2f}); 80% interval coverage there "
             f"{t[15]['scores']['changing (>=15% of normal)']['interval_80_coverage']:.0%}; P(slow) ≥ 0.8 precision "
             f"{t[15]['scores']['changing (>=15% of normal)']['confident_slow']['0.8']['precision']:.0%}. These slots are "
             "selected by what actually happened (unknown in advance, and by definition hard for 'speed stays'), so "
             "this explains where the accuracy comes from; it is not a forecasting scenario. Split (viewer data of the "
             "test months, speeds rounded to 1 km/h; LightGBM / speed stays / usual speed): slowing down 7.6 / 10.2 / "
             "8.0, recovering 6.4 / 10.3 / 5.1; moving back toward the usual speed (51% of these slots) 5.4 / 10.5 / "
             "3.3, moving away from it 8.7 / 10.0 / 10.1. The usual speed wins mainly where jams clear. "
             "precision. Logistic formula: a few standardised features (how often slow, current ratio, recent dip, "
             "snapshot autocorrelation, downstream speed, congested share around, snapshot variability, rain now). "
             "Chance level = the onset rate (~1%). More features and more data barely moved onset AP (validation, 15 min): 81 → 97 features "
             "0.197 → 0.205; 3 → 14 months 0.205 → 0.207 — the limit is the information in the data, not the model "
             "or data size.]")
    out.append(s)
    # 4.4 insights: rain inputs, features and data, accidents; limitations
    s = blank(prs)
    title(s, "Insights: Effects of Rain, Features and Data", "Part 3 · RQ3 Forecasting")
    g, gv = rb[15]["groups"]["S7 target window (mm/30 min)"], rbv[15]["groups"]["S7 target window (mm/30 min)"]
    r_dry, r_wet = g["dry <0.1"]["onsets"] / g["dry <0.1"]["normal_now"], g[">=10"]["onsets"] / g[">=10"]["normal_now"]
    gain_t = 100 * (1 - g[">=10"]["full"]["mae"] / g[">=10"]["no rain"]["mae"])
    gain_v = 100 * (1 - gv[">=10"]["full"]["mae"] / gv[">=10"]["no rain"]["mae"])
    ac = json.loads((RES / "accidents.json").read_text())
    amber = [r for r in ac["results"]["TRAFFIC_ACCIDENT_warn"] if r["level"] == "1"][0]
    rb5 = [r for r in ac["results"]["TRAFFIC_ACCIDENT_rain_bin"] if r["level"] == "5-10"][0]
    panels = [("Rain inputs", "removed vs. kept · test", "p4_i_rain.png",
               [("Heavy rain: ", {"bold": True, "color": NAVY}), (f"error −{gain_t:.0f}%", {"color": TEAL_D})],
               [("Onsets: ", {"bold": True, "color": NAVY}), ("no change", {"color": ORANGE})]),
              ("Features and data", "15 min · validation", "p4_i_steps.png",
               [("Speed error: ", {"bold": True, "color": NAVY}), ("2.50 → 2.45 km/h", {"color": TEAL_D})],
               [("Onsets: ", {"bold": True, "color": NAVY}), ("barely moved", {"color": ORANGE})]),
              ("Rain and accidents", "S13 traffic news", "p4_i_acc.png",
               [("Amber: ", {"bold": True, "color": NAVY}), (f"+{100 * (amber['rate_ratio'] - 1):.0f}% accidents",
                                                              {"color": ORANGE})],
               [("Sudden: ", {"bold": True, "color": NAVY}), ("no rain input can time them", {"color": NAVY2})])]
    for k, (head, sub, img, l1, l2) in enumerate(panels):
        x = 0.5 + k * 4.15
        text(s, x, 1.25, 3.95, 4.45, "", fill=CARD)
        text(s, x, 1.33, 3.95, 0.45, [[(head, {"bold": True, "color": NAVY, "size": 18}),
                                       ("   " + sub, {"color": GREY, "size": 11.5})]], margin=0.2)
        pic(s, FIG / img, x + 0.1, 1.85, w=3.75)
        text(s, x, 4.75, 3.95, 0.85, [l1, (l2, {"space": 3})], size=14, margin=0.2)
    text(s, 0.5, 5.85, 12.3, 0.35, [[("Limitations:  ", {"bold": True, "color": NAVY}),
                                     ("no Red / Black warning in the test months  ·  no live incident feed  ·  "
                                      "speeds only, no volumes", {"color": GREY})]], size=12.5, margin=0.02)
    takeaway(s, "RQ3 takeaway:", f"speed is forecast to ~{t[15]['scores']['all']['mae_pct_of_normal']['model']:.0f}% "
             "with honest confidence; onsets mostly are not; rain tells how much slower, not when.", y=6.35)
    notes(s, "What made a difference? First, rain. We retrained the same model without any rain input. Overall the "
             f"error barely changes, but in heavy rain the rain inputs cut the error by about {gain_t:.0f} percent. For "
             "onsets they make no difference in any rain band. So rain tells how much slower, not when. Second, "
             "features and data. Adding early-warning signals from the literature and the road network, and going "
             "from 3 to 14 months of data, improved the speed error a little, but onset precision hardly moved: the "
             "limit is the information in the data, not the model or the data size. Third, rain also brings more "
             f"accidents: about {100 * (amber['rate_ratio'] - 1):.0f} percent more per hour under Amber warnings. "
             "Accidents are sudden — no input tells us when one will happen — which is one likely reason onsets are "
             "hard to foresee. Limitations: no Red or Black warning in the test months, no live incident feed, and "
             "speeds only. "
             f"[Rain ablation, test months, 15 min: speed error −{gain_t:.0f}% at ≥ 10 mm / 30 min (−{gain_v:.0f}% on "
             "validation); onset AP equal with or without rain in every band. Heavy rain makes onsets more common "
             f"({r_dry:.1%} → {r_wet:.1%} of normal slots) and harder to foresee (AP "
             f"{g['dry <0.1']['full']['onset_ap']:.2f} → {g['>=10']['full']['onset_ap']:.2f}). This complements RQ2: to "
             "explain the current speed, rain is the most important feature; to forecast ahead, recent speeds dominate.] "
             "[Features and data, validation month, 15 min, LightGBM: 81 features AP 0.197; + early-warning signals "
             "(snapshot variance, autocorrelation, congestion spreading around) 87 features 0.203; + road network "
             "(S12 downstream / upstream) 97 features 0.205; speed error 2.50 km/h throughout. 3 → 14 months: AP "
             "0.205 → 0.207, error 2.50 → 2.45 (Graph WaveNet 2.46 → 2.38).] "
             "[What comes before an onset (training months, lift): often slow at that time of day ×9.6 (23% of "
             "onsets); dropped at this time last week ×4.3; latest snapshots dipping ×3.4; congested downstream ×3.1; "
             "heavy rain within 3 km only ×2.5; 15–19% of onsets have no warning sign at all.] "
             f"[Accidents: Poisson model of hourly counts of S13 'traffic accident' announcements, May 2024 and "
             f"Jul–Aug 2025 ({ac['hours']:,} hours, {ac['counts']['TRAFFIC_ACCIDENT']:,} accidents), hour of day and day "
             f"of week controlled. Amber {amber['rate_ratio']:.2f} (95% CI {amber['ci_low']:.2f}–{amber['ci_high']:.2f}); "
             f"5–10 mm/h {rb5['rate_ratio']:.2f} ({rb5['ci_low']:.2f}–{rb5['ci_high']:.2f}). Red and Black: no "
             "significant rise, probably because traffic drops by about 40 percent; breakdowns do not change with rain. "
             "Studies abroad: about +75% (Koetse & Rietveld, 2009). These are announced incidents, not police "
             "records, and S13 has no coordinates, so accidents cannot be matched to onsets.]")
    out.append(s)
    # 5. conclusions: RQ1-3 answers, expected (abroad) vs. found (Hong Kong), limitations
    s = blank(prs)
    title(s, "Conclusions: Where, How Much and How Early", "Part 4 · Conclusion")
    m15 = t[15]["scores"]["all"]
    ac = json.loads((RES / "accidents.json").read_text())
    amber = [r for r in ac["results"]["TRAFFIC_ACCIDENT_warn"] if r["level"] == "1"][0]
    cards = [("RQ1 · Where", "up to 19.5%", "speed loss under Red / Black", "mostly traffic corridors and tunnel approaches"),
             ("RQ2 · How much, now", "0.057 vs 0.081", "speed-ratio MAE in rain vs. baseline", "rainfall: top features"),
             ("RQ3 · How early", f"~{m15['mae_pct_of_normal']['model']:.0f}% error", "speed, 15–30 min ahead",
              f"onsets: {round(100 * a30['recall_at_p80'])}–{round(100 * a15['recall_at_p80'])}% caught · rain only 2%")]
    for k, (head, big, l1, l2) in enumerate(cards):
        x = 0.5 + k * 4.15
        text(s, x, 1.2, 3.95, 1.7, [(head, {"bold": True, "color": TEAL, "size": 15}),
                                     (big, {"bold": True, "color": NAVY, "size": 30, "space": 2}),
                                     (l1, {"size": 13, "color": NAVY2, "space": 2}),
                                     (l2, {"size": 13, "color": GREY})], fill=CARD, margin=0.18)
    rows = [["Expected (abroad)", "Found in Hong Kong"],
            ["Light rain: congestion +87%  (NL)", "Little effect: −3 to +6%"],
            ["Heavy rain: speed −3 to −16%  (US)", "Main roads −13%; whole network about −5%"],
            ["Accidents in rain +75%", f"+{100 * (amber['rate_ratio'] - 1):.0f}% under Amber"],
            ["—", "Black rain: 40% less traffic → not slower"]]
    tb = table(s, 0.5, 3.1, 8.1, rows, [3.35, 4.75], size=12.5, row_h=0.42)
    for i in range(len(rows)):
        tb.rows[i].height = Inches(0.42)
    text(s, 8.85, 3.1, 3.98, 2.1, [("Limitations", {"size": 14, "bold": True, "color": "075F5B"}),
                                     ("•  Few heavy-rain days; no Red / Black in the test months", {"space": 3}),
                                     ("•  No live incident feed", {"space": 2}),
                                     ("•  Segment speeds only (S11)", {"space": 2})], size=12, fill=CARD, margin=0.14)
    text(s, 0.5, 5.45, 12.33, 0.45, [[("Rain → slower roads and more accidents; ", {"color": NAVY2}),
                                      ("but most congestion onsets come suddenly and stay hard to foresee.",
                                       {"color": NAVY2})]], size=14.5, margin=0.02)
    takeaway(s, "Rain is an amplifier, not a switch:", "it tells where and how much roads slow down, not when "
             "congestion starts.", y=6.05)
    notes(s, "To sum up, with our three questions. Where: rain slows Hong Kong roads very unevenly; the most sensitive "
             "roads lose up to 19.5 percent of their speed under Red or Black warnings, mostly traffic corridors and "
             "tunnel approaches, which gives a priority list. "
             "How much, now: from rain, road and time we can estimate the current slowdown well, and rainfall is the "
             "most important input. How early: speed can be forecast 15 to 30 minutes ahead to about 6 percent, but "
             "most congestion onsets cannot be foreseen, and rain adds little there. "
             "Back to the numbers from the start. Abroad, light rain raised congestion by 87 percent; in Hong Kong it "
             "has little effect. Heavy rain slows main roads by about 13 percent, in the range found in the US, but "
             "the whole network only by about 5 percent. Accidents rise, but less than abroad. And under Black rain "
             "about 40 percent fewer vehicles are on the road, so traffic is not slower and accidents do not rise. "
             "So rain makes roads slower and brings more accidents, but sudden events like accidents cannot be timed, "
             "which keeps most onsets unforeseeable — although some can be caught. Rain is an amplifier, not a switch. "
             "[RQ1 (teammates): exposure-adjusted warning-based sensitivity, top detector −0.195 (Tseung Kwan O Road near Junk Bay Road Substation, westbound); top 15 −0.159 to −0.195; three "
             "measures agree on 66 of the top 100. RQ2 (teammates): MAE 0.057 vs. 0.081 in rain, 0.074 vs. 0.119 under "
             "Red / Black; previous-hour and current-hour rainfall are the top two features (30% and 25% of gain). "
             f"RQ3: LightGBM MAE {m15['mae_kmh']['model']:.2f} km/h, Graph WaveNet {nn['15 min']['mae_kmh']:.2f}; onset "
             f"recall at 80% precision {a15['recall_at_p80']:.0%} / {a30['recall_at_p80']:.0%} (15 / 30 min), AP "
             f"{a15['ap']:.2f} vs. chance ~0.01; rain features ~2% of the classifier's gain.] "
             "[Expected vs. found: Netherlands = Van Stralen et al. 2014 via Snelder & Calvert 2016 (motorways, light "
             "rain < 1 mm); Hong Kong = congestion-onset rate at 0.1–1 mm / 30 min radar vs. dry, −3% to +6% across "
             "validation / test and 15 / 30 min. US = FHWA (freeways, heavy rain); Hong Kong main roads = S1 detectors "
             "at ≥ 20 mm/h district rain −13% (14 wet-season months); whole network = S11 at ≥ 10 mm / 30 min radar "
             "−4.5% (viewer sample, 41 days). Accidents: Koetse & Rietveld 2009 review +75%; ours = S13 announced "
             f"accidents, Poisson, Amber {amber['rate_ratio']:.2f} (95% CI {amber['ci_low']:.2f}–{amber['ci_high']:.2f}). "
             "Black rain: S1 traffic volume −40% vs. the same detector and time without rain (only 4 days); S11 speeds "
             "+3.4% vs. usual; accidents −23%, not significant. Caveats: foreign studies are motorways, ours is the "
             "whole network; gauge mm/h vs. radar mm / 30 min; congestion definitions are close but not identical.] "
             "[Implications: act on the RQ1 roads first; use the forecasts with their confidence (P(slow) ≥ 0.8 is "
             f"right {m15['confident_slow']['0.8']['precision']:.0%} of the time); catching onsets earlier needs live "
             "incident data, not more rain data.] "
             "[Demo: the interactive viewer, black rain 5 Aug 2025.]")
    out.append(s)
    return out


def closing(prs):
    s = blank(prs)
    title(s, "References")
    groups = [
        ("Rain and traffic", 0.5, [
            ("Bai, L., Wong, S. C., Xu, P., Chow, A. H. F., & Lam, W. H. K. (2021).",
             "Calibration of stochastic link-based fundamental diagram with explicit consideration of speed heterogeneity.",
             "Transportation Research Part B, 150, 524–539."),
            ("FHWA Road Weather Management Program.", "How do weather events impact roads?",
             "US Federal Highway Administration, ops.fhwa.dot.gov/weather/roadimpact.htm."),
            ("Koetse, M. J., & Rietveld, P. (2009).",
             "The impact of climate change and weather on transport: An overview of empirical findings.",
             "Transportation Research Part D, 14(3), 205–221."),
            ("Lam, W. H. K., Shao, H., & Sumalee, A. (2008).",
             "Modeling impacts of adverse weather conditions on a road network with uncertainties in demand and supply.",
             "Transportation Research Part B, 42(10), 890–910."),
            ("Lam, W. H. K., Tam, M. L., Cao, X., & Li, X. (2013).",
             "Modeling the effects of rainfall intensity on traffic speed, flow, and density relationships for urban roads.",
             "Journal of Transportation Engineering, 139(7), 758–770."),
            ("Snelder, M., & Calvert, S. (2016).",
             "Quantifying the impact of adverse weather conditions on road network performance.",
             "European Journal of Transport and Infrastructure Research, 16(1), 128–149 (citing Van Stralen et al., 2014).")]),
        ("Traffic forecasting", 6.85, [
            ("Jia, Y., Wu, J., Ben-Akiva, M., Seshadri, R., & Du, Y. (2017).",
             "Rainfall-integrated traffic speed prediction using deep learning method.",
             "IET Intelligent Transport Systems, 11(9), 531–536."),
            ("Koesdwiady, A., Soua, R., & Karray, F. (2016).",
             "Improving traffic flow prediction with weather information in connected cars: A deep learning approach.",
             "IEEE Transactions on Vehicular Technology, 65(12), 9508–9517."),
            ("Lee, H., Park, C., Jin, S., Chu, H., Choo, J., & Ko, S. (2021).",
             "An empirical experiment on deep learning models for predicting traffic data.", "ICDE 2021."),
            ("Wu, Z., Pan, S., Long, G., Jiang, J., & Zhang, C. (2019).",
             "Graph WaveNet for deep spatial-temporal graph modeling.", "IJCAI 2019."),
            ("Zou, X., Chung, E., Ye, H., & Zhang, H. (2024).",
             "Deep learning for traffic prediction and trend deviation identification: A case study in Hong Kong.",
             "Data Science for Transportation, 6, 27.")]),
        ("Methods and data", 6.85, [
            ("Ke, G., Meng, Q., Finley, T., et al. (2017).",
             "LightGBM: A highly efficient gradient boosting decision tree.", "NeurIPS 2017."),
            ("Woo, W.-c., & Wong, W.-k. (2017).",
             "Operational application of optical flow techniques to radar-based rainfall nowcasting.",
             "Atmosphere, 8(3), 48."),
            ("Data:", "Transport Department, Hong Kong Observatory and 1823 open data; district boundaries: Home Affairs "
             "Department.", "")])]
    ys = {"Rain and traffic": 1.2, "Traffic forecasting": 1.2, "Methods and data": 4.7}
    hs = {"Rain and traffic": 5.75, "Traffic forecasting": 3.65, "Methods and data": 2.0}
    for head, x, refs in groups:
        y = ys[head]
        text(s, x, y, 5.95, 0.4, head.upper(), size=13, color=TEAL, bold=True, margin=0.02)
        line = s.shapes.add_connector(1, Inches(x), Inches(y + 0.42), Inches(x + 5.95), Inches(y + 0.42))
        line.line.color.rgb = rgb("BFDCD8")
        paras = []
        for j, (who, what, where) in enumerate(refs):
            runs = [(who + " ", {"bold": True, "color": NAVY}), (what + " ", {"color": NAVY2})]
            if where:
                runs.append((where, {"italic": True, "color": GREY}))
            paras.append((runs, {"space": 0 if j == 0 else 7}))
        text(s, x, y + 0.5, 5.95, hs[head] - 0.5, paras, size=11, margin=0.02)
    out = [s]
    s = blank(prs)
    text(s, 0, 0, 13.333, 7.5, "", fill="152E42")
    text(s, 0.8, 2.6, 11.5, 1.2, "Thank you", size=48, color="FFFFFF", bold=True)
    text(s, 0.8, 3.8, 11.5, 0.6, "Questions & answers", size=24, color="7BE1D2")
    out.append(s)
    return out


def main() -> None:
    data = load()
    figures(*data)
    prs = Presentation(P2)                     # Part 2 slides keep their content; only the part label is added
    p2 = list(prs.slides._sldIdLst)
    for k, sl in enumerate(prs.slides):
        for sh in sl.shapes:                   # same font family everywhere (cover used Times New Roman)
            if sh.has_text_frame:
                for para in sh.text_frame.paragraphs:
                    for r in para.runs:
                        if r.font.name == "Times New Roman":
                            r.font.name = FONT
        if k > 0:
            text(sl, 9.8, 0.08, 3.3, 0.3, "PART 2 · CLEANING & INTEGRATION", size=10, color=TEAL, bold=True, align=PP_ALIGN.RIGHT)
    first = [cover(prs), agenda(prs)] + part1(prs)
    p3 = part3(prs)
    p4 = part4(prs, *data[:5])
    case = p4.pop(1)                           # case-study slide: kept as a backup at the end for now
    last = closing(prs) + [case]
    ids = prs.slides._sldIdLst
    by_slide = {s.slide_id: el for el in list(ids) for s in prs.slides if s.slide_id == int(el.get("id"))}
    order = [by_slide[s.slide_id] for s in first] + p2 + [by_slide[s.slide_id] for s in p3 + p4 + last]
    for el in list(ids):
        ids.remove(el)
    for el in order:
        ids.append(el)
    n = len(order)
    for i, sl in enumerate(prs.slides, 1):    # page number, bottom right (not on the cover and the last slide)
        if 1 < i < n:
            dark = sl.slide_id == prs.slides.get(int(p2[0].get("id"))).slide_id     # Part 2 cover: photo background
            text(sl, 12.13, 7.08, 0.9, 0.3, f"{i} / {n}", size=10, color="D6E8EE" if dark else "8A9BA8",
                 align=PP_ALIGN.RIGHT)
    out = OUT / "MSBD5001_final.pptx"
    prs.save(out)
    print(f"saved {out} ({len(order)} slides)")


if __name__ == "__main__":
    main()
