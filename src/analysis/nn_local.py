"""Neural-network forecasts on the local Apple GPU (MPS): a per-segment GRU baseline and Graph WaveNet
(official code, github.com/nnzhan/Graph-WaveNet, cloned to <root>/gwn), on the arrays of
`python -m src.analysis.forecast_s11 nn` (same definitions, split and metrics as LightGBM).

    python -m src.analysis.nn_local bench                       # seconds per training step of each model
    python -m src.analysis.nn_local run --gru-min 60 --gwn-min 480

Inputs per slot (window of L slots ending at the forecast slot i): speed / normal (NaN -> 1) and an
observed flag, log1p S7 now / +15 / +30, time of day (sin, cos), rest day; and, for each horizon h,
values known at T about the target slot i + h: normal(i + h) / normal(i), the slow prior of slot i + h
(share of baseline days below SLOW x normal), yesterday's and last week's speed / normal at i + h.
Targets: speed / normal at i + 1 and i + 2 (masked MAE); the models predict the change from the last
known value. Each model trains until its time budget (or early stopping on 2025-07-25..31) and keeps
its best epoch; the evaluation uses LightGBM's validation rows (storm + sampled days of 2025-08,
target slots 06:00-23:45): MAE km/h vs persistence, onsets normal -> congested (recall at 80 / 50 %
precision, AP).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from sklearn.metrics import average_precision_score

from src.config import INTERIM_DIR, ROOT

# S11_SET=14m: the 14-month arrays (train 2024-04..2025-07, validation 2025-08, test 2025-09..10).
TAG = "" if os.environ.get("S11_SET", "3m") == "3m" else f"_{os.environ['S11_SET']}"
NN = INTERIM_DIR / f"forecast_s11{TAG}" / "nn"
CKPT = ROOT / ".tmp" / f"nn{TAG}"
RESULTS = ROOT / "report" / "results"
DEV = torch.device("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")
AMP = DEV.type == "cuda"          # bf16 autocast on CUDA (L4 tensor cores); fp32 on MPS / CPU


def amp():
    return torch.autocast("cuda", dtype=torch.bfloat16, enabled=AMP)


def sync():
    if DEV.type == "cuda":
        torch.cuda.synchronize()
    elif DEV.type == "mps":
        torch.mps.synchronize()


def empty_cache():
    if DEV.type == "cuda":
        torch.cuda.empty_cache()
    elif DEV.type == "mps":
        torch.mps.empty_cache()


L, H = 8, 2
DAY = 96  # slots per day
SLOW, CONGESTED = 0.85, 0.7
SEED = 5001


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# --- Data -------------------------------------------------------------------------------------

def load():
    z = np.load(NN / "arrays.npz")
    a = {k: z[k].astype(np.float32) for k in z.files}
    slots = pd.read_csv(NN / "slots.csv", parse_dates=["slot"])
    edges = pd.read_csv(NN / "edges_knn.csv")
    S, N = a["known_spd"].shape
    normal = a["normal"]
    dev_known = a["known_spd"] / normal
    dev_target = a["target_spd"] / normal
    # Slow prior per day type x time of day x segment, from the baseline days (training months only).
    base = slots.base_day.fillna(False).astype(bool).to_numpy()
    slow = (dev_target < SLOW).astype(np.float32)
    seen = np.isfinite(dev_target)
    prior = np.full((S, N), np.nan, dtype=np.float32)
    for dt in slots.day_type.dropna().unique():
        for sod in range(0, 1440, 15):
            rows = (slots.day_type == dt).to_numpy() & (slots.sod == sod).to_numpy()
            b = rows & base
            n = seen[b].sum(0)
            p = np.where(n > 0, (slow[b] * seen[b]).sum(0) / np.maximum(n, 1), np.nan)
            prior[rows] = p
    tod = 2 * np.pi * slots.sod.to_numpy() / 1440
    rest = (slots.day_type != "weekday").to_numpy().astype(np.float32)

    def bc(v):
        return np.repeat(v[:, None].astype(np.float32), N, axis=1)

    def shift(x, k):  # value at slot j + k placed at slot j (NaN past the end)
        out = np.full_like(x, np.nan)
        if k >= 0:
            out[:S - k] = x[k:]
        else:
            out[-k:] = x[:S + k]
        return out

    ch = [lambda: np.nan_to_num(dev_known, nan=1.0), lambda: np.isfinite(dev_known),
          lambda: np.log1p(np.nan_to_num(a["s7_now"])), lambda: np.log1p(np.nan_to_num(a["s7_t15"])),
          lambda: np.log1p(np.nan_to_num(a["s7_t30"])), lambda: bc(np.sin(tod)), lambda: bc(np.cos(tod)),
          lambda: bc(rest)]
    for h in range(1, H + 1):
        ch += [lambda h=h: np.nan_to_num(shift(normal, h) / normal, nan=1.0),
               lambda h=h: np.nan_to_num(shift(prior, h), nan=0.0),
               lambda h=h: np.nan_to_num(shift(dev_target, h - DAY), nan=1.0),
               lambda h=h: np.nan_to_num(shift(dev_target, h - 7 * DAY), nan=1.0)]
    X = torch.empty((S, len(ch), N), dtype=torch.float16, device=DEV)              # (S, C, N)
    for c, make in enumerate(ch):  # one channel at a time (14 months: ~0.7 GB per float32 channel)
        X[:, c] = torch.from_numpy(make().astype(np.float16)).to(DEV)
    for k in ("s7_now", "s7_t15", "s7_t30"):  # not needed after X (memory)
        del a[k]
    Y = torch.tensor(dev_target, dtype=torch.float16, device=DEV)                  # (S, N)
    period = slots.period.to_numpy()
    i_all = np.arange(L - 1, S - H)
    i_all = i_all[period[i_all - L + 1] == period[i_all + H]]
    split_t = slots.split.fillna("").to_numpy()[i_all + 1]
    date_t = slots.slot.dt.normalize().to_numpy()[i_all + 1]
    idx = {"train": i_all[(split_t == "train") & (date_t < np.datetime64("2025-07-25"))],
           "stop": i_all[(split_t == "train") & (date_t >= np.datetime64("2025-07-25"))],
           "val": i_all[split_t == "val"], "test": i_all[split_t == "test"]}
    W = torch.zeros(N, N)
    sigma = edges.dist_m.std()
    W[edges.src.values, edges.dst.values] = torch.tensor(np.exp(-(edges.dist_m.values / sigma) ** 2), dtype=torch.float32)
    W = torch.maximum(W, W.T)
    supports = [(M / M.sum(1, keepdim=True).clamp(min=1e-9)).to(DEV) for M in (W, W.T)]
    use = slots.use.fillna(False).astype(bool).to_numpy() & (slots.sod.to_numpy() >= 360)
    log(f"data: {S} slots x {N} segments, {X.shape[1]} channels; samples "
        + ", ".join(f"{k} {len(v)}" for k, v in idx.items()))
    return dict(a=a, X=X, Y=Y, N=N, idx=idx, supports=supports, normal=normal, dev_known=dev_known,
                dev_target=dev_target, use=use, split=slots.split.fillna("").to_numpy())


def batch(D, idx):
    w = torch.as_tensor(idx, device=DEV)[:, None] + torch.arange(-L + 1, 1, device=DEV)[None]
    x = D["X"][w].permute(0, 2, 3, 1).float()                                          # (B, C, N, L)
    y = torch.stack([D["Y"][torch.as_tensor(idx + h, device=DEV)] for h in range(1, H + 1)], 1).float()
    return x, y


# --- Models -----------------------------------------------------------------------------------

class GWN(nn.Module):
    def __init__(self, D):
        super().__init__()
        sys.path.insert(0, str(ROOT / "gwn"))
        from model import gwnet
        self.net = gwnet(DEV, D["N"], dropout=0.3, supports=D["supports"], gcn_bool=True, addaptadj=True,
                         aptinit=None, in_dim=D["X"].shape[1], out_dim=H)

    def forward(self, x):
        return x[:, 0:1, :, -1] + self.net(x)[..., -1]


class GRUBase(nn.Module):
    """Shared GRU over each segment's own sequence plus its graph neighbours' mean speed / normal."""

    def __init__(self, D, hidden=64):
        super().__init__()
        self.sup = D["supports"][0]
        self.gru = nn.GRU(D["X"].shape[1] + 1, hidden, batch_first=True)
        self.out = nn.Linear(hidden, H)

    def forward(self, x):
        B, C, n, l = x.shape
        nb = torch.einsum("bnl,mn->bml", x[:, 0], self.sup)[:, None]
        s = torch.cat([x, nb], 1).permute(0, 2, 3, 1).reshape(B * n, l, C + 1)
        h, _ = self.gru(s)
        return x[:, 0:1, :, -1] + self.out(h[:, -1]).reshape(B, n, H).transpose(1, 2)


MODELS = {"gru": (GRUBase, 16), "gwn": (GWN, 16 if DEV.type == "cuda" else 8)}


# --- Training and evaluation ------------------------------------------------------------------

def masked_mae(p, y):
    m = torch.isfinite(y)
    return (p[m] - y[m]).abs().mean()


@torch.no_grad()
def predict(D, model, idx, bs):
    model.eval()
    out = []
    for k in range(0, len(idx), bs):
        with amp():
            out.append(model(batch(D, idx[k:k + bs])[0]).float().cpu().numpy())
    return np.concatenate(out)


def train(D, name, minutes, steps=400, lr=1e-3, patience=4):
    cls, bs = MODELS[name]
    torch.manual_seed(SEED)
    model = cls(D).to(DEV)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    rng = np.random.default_rng(SEED)
    CKPT.mkdir(parents=True, exist_ok=True)
    best, wait, start, ep = 1e9, 0, time.time(), 0
    ys = np.stack([D["dev_target"][D["idx"]["stop"] + h] for h in range(1, H + 1)], 1)
    while time.time() - start < minutes * 60:
        model.train()
        t0, tot = time.time(), 0.0
        for _ in range(steps):
            x, y = batch(D, rng.choice(D["idx"]["train"], bs, replace=False))
            with amp():
                p_ = model(x)
            loss = masked_mae(p_.float(), y)
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 5)
            opt.step()
            tot += loss.item()
            if time.time() - start > minutes * 60:
                break
        p = predict(D, model, D["idx"]["stop"], bs)
        m = np.isfinite(ys)
        stop = float(np.abs(p - ys)[m].mean())
        log(f"{name} epoch {ep}: train {tot / steps:.4f} early-stop {stop:.4f} ({time.time() - t0:.0f} s, "
            f"{(time.time() - start) / 60:.0f}/{minutes} min)")
        if stop < best - 1e-4:
            best, wait = stop, 0
            torch.save(model.state_dict(), CKPT / f"{name}.pt")
        else:
            wait += 1
            if wait >= patience:
                log(f"{name}: early stopping")
                break
        ep += 1
    model.load_state_dict(torch.load(CKPT / f"{name}.pt"))
    return model, best


def _recall_at(y, s, prec):
    d = pd.DataFrame({"y": y, "s": s}).groupby("s").y.agg(["sum", "count"]).sort_index(ascending=False)
    tp, n = d["sum"].cumsum(), d["count"].cumsum()
    ok = (tp / n) >= prec
    return float((tp[ok] / y.sum()).max()) if ok.any() else 0.0


def evaluate(D, model, name, split="val"):
    bs = MODELS[name][1]
    pred = predict(D, model, D["idx"][split], bs)
    a, res = D["a"], {}
    for h in range(1, H + 1):
        i = D["idx"][split]
        t = i + h
        keep = D["use"][t] & (D["split"][t] == split)
        i, t, p = i[keep], t[keep], pred[keep, h - 1]
        tgt, nor, cur = a["target_spd"][t], D["normal"][t], a["known_spd"][i]
        ok = np.isfinite(tgt) & np.isfinite(nor)
        on = ok & (D["dev_known"][i] >= SLOW)
        y, s = (D["dev_target"][t] < CONGESTED)[on], -p[on]
        r = {"mae_kmh": float(np.abs(p * nor - tgt)[ok].mean()),
             "mae_persistence_kmh": float(np.abs(np.where(np.isfinite(cur), cur, nor) - tgt)[ok].mean()),
             "onsets": int(y.sum()), "onset_recall_at_p80": _recall_at(y, s, 0.8),
             "onset_recall_at_p50": _recall_at(y, s, 0.5), "onset_ap": float(average_precision_score(y, s))}
        res[f"{15 * h} min"] = r
        log(f"{name} {split} {15 * h} min: MAE {r['mae_kmh']:.2f} km/h (persistence {r['mae_persistence_kmh']:.2f}) | onsets "
            f"{r['onsets']:,}: recall@P80 {r['onset_recall_at_p80']:.2%}, @P50 {r['onset_recall_at_p50']:.2%}, "
            f"AP {r['onset_ap']:.3f}")
    return res


def bench(D, steps=10):
    for name, (cls, bs) in MODELS.items():
        model = cls(D).to(DEV)
        opt = torch.optim.AdamW(model.parameters(), lr=1e-3)
        rng = np.random.default_rng(SEED)
        for k in range(steps + 2):
            if k == 2:
                sync()
                t0 = time.time()
            x, y = batch(D, rng.choice(D["idx"]["train"], bs, replace=False))
            with amp():
                p_ = model(x)
            loss = masked_mae(p_.float(), y)
            opt.zero_grad()
            loss.backward()
            opt.step()
        sync()
        s = (time.time() - t0) / steps
        log(f"{name}: {s:.2f} s per step (batch {bs}) -> {400 * s / 60:.1f} min per 400-step epoch, "
            f"{sum(p.numel() for p in model.parameters()):,} parameters")
        del model, opt
        empty_cache()


def export(D, name="gwn", split="test") -> None:
    """Per-row predictions of the saved model (CKPT/<name>.pt) on the scored rows of a split, km/h:
    NN/<name>_pred_<split>.parquet with seg, slot (target slot), horizon (min), pred."""
    model = MODELS[name][0](D).to(DEV)
    model.load_state_dict(torch.load(CKPT / f"{name}.pt", map_location=DEV))
    seg = pd.read_csv(NN / "segments.csv").sort_values("ni").seg.to_numpy()
    slot = pd.read_csv(NN / "slots.csv", parse_dates=["slot"]).slot.to_numpy()
    i = D["idx"][split]
    pred = predict(D, model, i, MODELS[name][1])                                      # (B, H, N)
    parts = []
    for h in range(1, H + 1):
        t = i + h
        keep = D["use"][t] & (D["split"][t] == split)
        p = pred[keep, h - 1] * D["normal"][t[keep]]
        parts.append(pd.DataFrame({"seg": np.tile(seg, keep.sum()), "slot": np.repeat(slot[t[keep]], D["N"]),
                                   "horizon": 15 * h, "pred": p.ravel().astype(np.float32)}).dropna())
    out = pd.concat(parts, ignore_index=True)
    out.to_parquet(NN / f"{name}_pred_{split}.parquet", index=False)
    log(f"{name} {split}: {len(out):,} predictions written")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["bench", "run", "export"])
    ap.add_argument("--gru-min", type=float, default=60)
    ap.add_argument("--gwn-min", type=float, default=480)
    ap.add_argument("--test", action="store_true", help="also score the test months (final test, once)")
    args = ap.parse_args()
    D = load()
    if args.mode == "bench":
        bench(D)
        return
    if args.mode == "export":
        for split in ("val", "test"):
            if not (NN / f"gwn_pred_{split}.parquet").exists():
                export(D, split=split)
        return
    out = {}
    for name, minutes in (("gru", args.gru_min), ("gwn", args.gwn_min)):
        if minutes <= 0:
            continue
        model, best = train(D, name, minutes)
        out[name] = {"early_stop_mae_ratio": best, **evaluate(D, model, name)}
        if args.test:  # the final test (run once)
            out[name]["test"] = evaluate(D, model, name, "test")
        RESULTS.mkdir(parents=True, exist_ok=True)
        (RESULTS / f"forecast_s11{TAG}_nn.json").write_text(json.dumps(out, indent=1))
        del model
        empty_cache()
    print("NN_DONE", flush=True)


if __name__ == "__main__":
    main()
