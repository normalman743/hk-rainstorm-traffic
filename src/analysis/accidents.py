"""Traffic accidents per hour (S13 special traffic news) against rain and rainstorm warnings.

    python -m src.analysis.accidents

Unit: one S3 rain hour (HH:45 -> HH:45) in the three study months, territory-wide. An incident
is counted in the hour its first message falls in (S13 L2 events: earliest `period_from` of the
incident number). Rain: mean over the 18 districts of the midpoint of the bulletin range.
Warning: the highest rainstorm signal in force at any time in the hour.
Model: Poisson regression of the hourly count on the rain bin (or warning level) with hour of
day and day of week as fixed effects; reported as incidence rate ratios against no rain (no
warning) with 95 % confidence intervals. Also for vehicle breakdowns, as a comparison.

Caveats: S13 is what the Transport Department chose to announce (minor accidents are not
listed); archive gaps may miss short-lived messages; 59 hours had mean rain above 10 mm/h and
24 hours were under Black, so the intervals are wide.

Output: report/results/accidents.json, report/figures/accidents_rate_ratio.pdf / .png.
"""

from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf

from src.analysis.common import FIG_DIR, LEVEL_NAMES, save_json, style
from src.clean.l2_s1 import L2_DIR
from src.l3 import MONTHS

RAIN_BINS = [-0.1, 0, 2, 5, 10, np.inf]
RAIN_LABELS = ["0", "0-2", "2-5", "5-10", ">10"]
CAUSES = ["TRAFFIC_ACCIDENT", "VEHICLE_BREAKDOWN"]
INK, MUTED, MARK = "#0b0b0b", "#52514e", "#2a78d6"


def hours() -> pd.DataFrame:
    r = pd.read_parquet(L2_DIR / "s3" / "rain.parquet")
    r["mid"] = (r.low + r.high) / 2
    h = (r.groupby(["period_start", "period_end"]).agg(rain_mean=("mid", "mean"), rain_max=("high", "max"))
         .reset_index())
    h = h[h.period_start.dt.strftime("%Y%m").isin(MONTHS)].sort_values("period_end").reset_index(drop=True)
    w = pd.read_parquet(L2_DIR / "s4" / "rainstorm.parquet")
    h["warn"] = [int(w.level[(w.start < pe) & (w.end > ps)].max() if ((w.start < pe) & (w.end > ps)).any() else 0)
                 for ps, pe in zip(h.period_start, h.period_end)]
    e = pd.read_parquet(L2_DIR / "s13" / "events_clean.parquet")
    first = e.groupby("incident_number").agg(start=("period_from", "min"), cause=("cause", "first"))
    for cause in CAUSES:
        s = first.start[first.cause == cause].to_numpy()
        i = np.searchsorted(h.period_end.to_numpy(), s, side="left")
        ok = (i < len(h)) & (h.period_start.to_numpy()[np.minimum(i, len(h) - 1)] <= s)
        h[cause] = np.bincount(i[ok], minlength=len(h))
    h["hod"] = h.period_end.dt.hour
    h["dow"] = h.period_end.dt.day_of_week
    h["rain_bin"] = pd.cut(h.rain_mean, RAIN_BINS, labels=RAIN_LABELS)
    return h


def rate_ratios(h: pd.DataFrame, cause: str, term: str) -> pd.DataFrame:
    m = smf.glm(f"{cause} ~ C({term}) + C(hod) + C(dow)", data=h, family=sm.families.Poisson()).fit()
    ci = m.conf_int()
    rows = []
    for lvl, g in h.groupby(term, observed=True):
        key = f"C({term})[T.{lvl}]"
        irr, lo, hi = (1.0, np.nan, np.nan) if key not in m.params else \
            (np.exp(m.params[key]), np.exp(ci.loc[key, 0]), np.exp(ci.loc[key, 1]))
        rows.append({"level": str(lvl), "hours": len(g), "count": int(g[cause].sum()),
                     "per_hour": g[cause].mean(), "rate_ratio": irr, "ci_low": lo, "ci_high": hi})
    return pd.DataFrame(rows)


def figure(rain: pd.DataFrame, warn: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(7, 2.6), sharey=True, gridspec_kw={"width_ratios": [5, 4]})
    panels = ((axes[0], rain, "Territory mean rain in the hour (mm)"),
              (axes[1], warn.assign(level=warn.level.map(lambda v: LEVEL_NAMES[int(v)])), "Rainstorm warning"))
    for ax, t, xlabel in panels:
        x = np.arange(len(t))
        ax.axhline(1, color=MUTED, lw=1, ls="--", zorder=1)
        err = np.vstack([t.rate_ratio - t.ci_low, t.ci_high - t.rate_ratio])
        ax.errorbar(x, t.rate_ratio, yerr=np.nan_to_num(err), fmt="o", ms=6, color=MARK, ecolor=MARK,
                    elinewidth=2, capsize=0, zorder=2)
        for xi, (_, r) in zip(x, t.iterrows()):
            ax.annotate(f"{r.rate_ratio:.2f}\n{r.hours} h", (xi, r.rate_ratio), xytext=(11, 0),
                        textcoords="offset points", fontsize=6, color=MUTED, va="center", zorder=3,
                        bbox=dict(fc="white", ec="none", pad=0.6))
        ax.set_xticks(x, t.level)
        ax.set_xlabel(xlabel, color=INK)
        ax.set_xlim(-0.5, len(t) - 0.2)
        ax.grid(axis="y", color="#e5e4df", lw=0.5)
    axes[0].set_ylabel("Accidents per hour vs no rain\n(rate ratio, 95 % CI)", color=INK)
    fig.suptitle("Traffic accidents announced by the Transport Department, May 2024, Jul-Aug 2025",
                 fontsize=8, color=INK)
    fig.tight_layout()
    for ext in ("pdf", "png"):
        fig.savefig(FIG_DIR / f"accidents_rate_ratio.{ext}", dpi=200)
    plt.close(fig)


def main() -> None:
    style()
    h = hours()
    out = {"hours": len(h), "counts": {c: int(h[c].sum()) for c in CAUSES}, "results": {}}
    for cause in CAUSES:
        for term in ("rain_bin", "warn"):
            t = rate_ratios(h, cause, term)
            out["results"][f"{cause}_{term}"] = t.round(3).to_dict(orient="records")
            print(f"\n{cause} by {term}\n{t.round(3).to_string(index=False)}")
    save_json("accidents", out)
    figure(pd.DataFrame(out["results"]["TRAFFIC_ACCIDENT_rain_bin"]),
           pd.DataFrame(out["results"]["TRAFFIC_ACCIDENT_warn"]))


if __name__ == "__main__":
    main()
