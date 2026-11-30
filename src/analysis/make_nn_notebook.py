"""Write the Colab notebook for the neural-network forecasts (Graph WaveNet + a GRU baseline).

    python -m src.analysis.make_nn_notebook <output.ipynb>

The data come from `python -m src.analysis.forecast_s11 nn` (arrays.npz, slots.csv, segments.csv,
edges_knn.csv), copied to Google Drive (MyDrive/msbd5001/hkrt_nn). Same definitions, split and metrics
as the LightGBM run in src/analysis/forecast_s11.py.
"""

from __future__ import annotations

import json
import sys

CELLS = [
    ("markdown", """# HK rainstorm traffic: neural-network forecasts (S11 segments)

Same data, split and metrics as the LightGBM run (`src/analysis/forecast_s11.py`):
- 4,385 S11 road segments, 15-min slots, 2024-05 + 2025-07 train, **2025-08 validation**.
- Forecast at T = end of slot i, inputs known at T (S11 snapshots + 6 min, S7 issue <= T - 10 min);
  15-min target = slot i+1, 30-min target = slot i+2.
- Evaluation rows = LightGBM's: storm days + sampled other days of Aug 2025, target slots 06:00-23:45.
- **Main metric: onsets** normal now (>= 85 % of normal) -> congested (< 70 %): recall at 80 % precision, AP.
- Models: **Graph WaveNet** (official code, github.com/nnzhan/Graph-WaveNet; kNN graph + adaptive graph) and a
  per-segment **GRU** baseline. Runtime: GPU (T4 is enough; A100/L4 faster)."""),
    ("code", """from google.colab import drive
drive.mount('/content/drive')
DATA = '/content/drive/MyDrive/msbd5001/hkrt_nn'
!git clone -q https://github.com/nnzhan/Graph-WaveNet.git /content/gwn 2>/dev/null || true
import sys; sys.path.insert(0, '/content/gwn')
import json, time, numpy as np, pandas as pd, torch, torch.nn as nn
from sklearn.metrics import average_precision_score
DEV = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
print(DEV, torch.cuda.get_device_name(0) if DEV.type == 'cuda' else '')"""),
    ("code", """# --- Data ---------------------------------------------------------------------------------
z = np.load(f'{DATA}/arrays.npz')
A = {k: z[k].astype(np.float32) for k in z.files}
slots = pd.read_csv(f'{DATA}/slots.csv', parse_dates=['slot'])
segs = pd.read_csv(f'{DATA}/segments.csv')
edges = pd.read_csv(f'{DATA}/edges_knn.csv')
S, N = A['known_spd'].shape
normal = A['normal']
dev_known = A['known_spd'] / normal          # current speed / normal, known at T
dev_target = A['target_spd'] / normal        # measured speed / normal (the target)
print(S, 'slots x', N, 'segments')
for k, v in A.items():
    print(f'{k:11s} non-null {np.isfinite(v).mean():.3f}')

# Input channels per slot: dev (NaN -> 1), observed flag, log1p S7 now / +15 / +30, time of day, rest day.
tod = 2 * np.pi * slots.sod.to_numpy() / 1440
rest = (slots.day_type != 'weekday').to_numpy().astype(np.float32)
def bc(v):  # one value per slot -> (S, N)
    return np.repeat(v[:, None].astype(np.float32), N, axis=1)
CH = [np.nan_to_num(dev_known, nan=1.0), np.isfinite(dev_known).astype(np.float32),
      np.log1p(np.nan_to_num(A['s7_now'])), np.log1p(np.nan_to_num(A['s7_t15'])), np.log1p(np.nan_to_num(A['s7_t30'])),
      bc(np.sin(tod)), bc(np.cos(tod)), bc(rest)]
X = torch.tensor(np.stack(CH, axis=1), dtype=torch.float16, device=DEV)            # (S, C, N)
Y = torch.tensor(dev_target, dtype=torch.float16, device=DEV)                       # (S, N), NaN = missing
C_IN, L, H = X.shape[1], 8, 2                                                       # channels, input slots, horizons
del CH

# Samples: forecast at slot i, window i-L+1..i, targets i+1, i+2, all inside one period.
period = slots.period.to_numpy()
i_all = np.arange(L - 1, S - H)
same = (period[i_all - L + 1] == period[i_all + H])
i_all = i_all[same]
split_t = slots.split.to_numpy()[i_all + 1]
date_t = slots.slot.dt.normalize().to_numpy()[i_all + 1]
i_train = i_all[(split_t == 'train') & (date_t < np.datetime64('2025-07-25'))]
i_stop = i_all[(split_t == 'train') & (date_t >= np.datetime64('2025-07-25'))]   # early stopping
i_val = i_all[split_t == 'val']
print('train', len(i_train), 'early-stop', len(i_stop), 'validation', len(i_val))

def batch(idx):
    w = torch.as_tensor(idx, device=DEV)[:, None] + torch.arange(-L + 1, 1, device=DEV)[None]   # (B, L)
    x = X[w].permute(0, 2, 3, 1).float()                                                       # (B, C, N, L)
    y = torch.stack([Y[torch.as_tensor(idx + h, device=DEV)] for h in range(1, H + 1)], 1).float()  # (B, H, N)
    return x, y"""),
    ("code", """# --- Graph: kNN distance graph (both directions, random-walk normalised) ---------------------
W = torch.zeros(N, N)
sigma = edges.dist_m.std()
W[edges.src.values, edges.dst.values] = torch.tensor(np.exp(-(edges.dist_m.values / sigma) ** 2), dtype=torch.float32)
W = torch.maximum(W, W.T)
def rw(M):
    return M / M.sum(1, keepdim=True).clamp(min=1e-9)
SUPPORTS = [rw(W).to(DEV), rw(W.T).to(DEV)]"""),
    ("code", """# --- Models ------------------------------------------------------------------------------
from model import gwnet   # Graph WaveNet, official implementation

class GWN(nn.Module):
    def __init__(self):
        super().__init__()
        self.net = gwnet(DEV, N, dropout=0.3, supports=SUPPORTS, gcn_bool=True, addaptadj=True, aptinit=None,
                         in_dim=C_IN, out_dim=H)
    def forward(self, x):                      # x (B, C, N, L) -> (B, H, N): change from the last known dev
        return x[:, 0:1, :, -1] + self.net(x)[..., -1]

class GRUBase(nn.Module):
    \"\"\"Shared GRU over each segment's own sequence (+ the mean of its graph neighbours' dev).\"\"\"
    def __init__(self, hidden=64):
        super().__init__()
        self.gru = nn.GRU(C_IN + 1, hidden, batch_first=True)
        self.out = nn.Linear(hidden, H)
    def forward(self, x):
        B, C, n, l = x.shape
        nb = torch.einsum('bnl,mn->bml', x[:, 0], SUPPORTS[0])[:, None]       # neighbours' mean dev
        s = torch.cat([x, nb], 1).permute(0, 2, 3, 1).reshape(B * n, l, C + 1)
        h, _ = self.gru(s)
        return x[:, 0:1, :, -1] + self.out(h[:, -1]).reshape(B, n, H).transpose(1, 2)"""),
    ("code", """# --- Training (masked MAE on speed / normal, both horizons) --------------------------------
def masked_mae(p, y):
    m = torch.isfinite(y)
    return (p[m] - y[m]).abs().mean()

@torch.no_grad()
def predict(model, idx, bs):
    model.eval(); out = []
    for k in range(0, len(idx), bs):
        x, _ = batch(idx[k:k + bs])
        with torch.autocast('cuda', dtype=torch.float16, enabled=DEV.type == 'cuda'):
            out.append(model(x).float().cpu())
    return torch.cat(out).numpy()                                          # (len(idx), H, N)

def train(model, bs, epochs=15, steps=400, lr=1e-3, patience=3, name='model'):
    model.to(DEV)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    scaler = torch.amp.GradScaler('cuda', enabled=DEV.type == 'cuda')
    best, wait, rng = 1e9, 0, np.random.default_rng(5001)
    for ep in range(epochs):
        model.train(); t0 = time.time(); tot = 0
        for _ in range(steps):
            x, y = batch(rng.choice(i_train, bs, replace=False))
            with torch.autocast('cuda', dtype=torch.float16, enabled=DEV.type == 'cuda'):
                loss = masked_mae(model(x).float(), y)
            opt.zero_grad(); scaler.scale(loss).backward(); scaler.unscale_(opt)
            nn.utils.clip_grad_norm_(model.parameters(), 5); scaler.step(opt); scaler.update(); tot += loss.item()
        p = predict(model, i_stop, bs)
        y = np.stack([dev_target[i_stop + h] for h in range(1, H + 1)], 1)
        m = np.isfinite(y); stop = np.abs(p - y)[m].mean()
        print(f'{name} epoch {ep}: train {tot / steps:.4f}  early-stop {stop:.4f}  ({time.time() - t0:.0f} s)')
        if stop < best - 1e-4:
            best, wait = stop, 0; torch.save(model.state_dict(), f'/content/{name}.pt')
        else:
            wait += 1
            if wait >= patience: break
    model.load_state_dict(torch.load(f'/content/{name}.pt'))
    return model"""),
    ("code", """# --- Evaluation: same rows and metrics as LightGBM ----------------------------------------
use = slots.use.fillna(False).astype(bool).to_numpy() & (slots.sod.to_numpy() >= 360) & (slots.split.to_numpy() == 'val')

def recall_at(y, s, prec):
    d = pd.DataFrame({'y': y, 's': s}).groupby('s').y.agg(['sum', 'count']).sort_index(ascending=False)
    tp, n = d['sum'].cumsum(), d['count'].cumsum(); ok = (tp / n) >= prec
    return float((tp[ok] / y.sum()).max()) if ok.any() else 0.0

def evaluate(pred, name):
    res = {}
    for h in range(1, H + 1):
        t = i_val + h; keep = use[t]
        i, t, p = i_val[keep], t[keep], pred[keep, h - 1]
        tgt, nor, cur = A['target_spd'][t], normal[t], A['known_spd'][i]
        ok = np.isfinite(tgt) & np.isfinite(nor)
        mae = np.abs(p * nor - tgt)[ok].mean()
        pers = np.abs(np.where(np.isfinite(cur), cur, nor) - tgt)[ok].mean()
        now = dev_known[i] >= 0.85
        on = ok & now
        y = (dev_target[t] < 0.7)[on]; s = -p[on]
        r = {'mae_kmh': float(mae), 'mae_persistence_kmh': float(pers), 'onsets': int(y.sum()),
             'onset_recall_at_p80': recall_at(y, s, 0.8), 'onset_recall_at_p50': recall_at(y, s, 0.5),
             'onset_ap': float(average_precision_score(y, s))}
        res[f'{15 * h} min'] = r
        print(f"{name} {15 * h} min: MAE {r['mae_kmh']:.2f} km/h (persistence {r['mae_persistence_kmh']:.2f}) | "
              f"onsets {r['onsets']:,}: recall@P80 {r['onset_recall_at_p80']:.2%}, @P50 {r['onset_recall_at_p50']:.2%}, "
              f"AP {r['onset_ap']:.3f}")
    return res"""),
    ("code", """# --- 1. GRU baseline (fast) ---------------------------------------------------------------
gru = train(GRUBase(), bs=16, name='gru')
RES = {'gru': evaluate(predict(gru, i_val, 16), 'GRU')}"""),
    ("code", """# --- 2. Graph WaveNet ----------------------------------------------------------------------
# bs=8 fits a 16 GB T4; one epoch (400 steps) takes a few minutes on a T4, much less on an A100 / L4.
gwn = train(GWN(), bs=8, name='gwn')
RES['graph_wavenet'] = evaluate(predict(gwn, i_val, 8), 'Graph WaveNet')
json.dump(RES, open(f'{DATA}/results_nn.json', 'w'), indent=1)
RES"""),
    ("markdown", """### Reference: LightGBM on the same rows (2025-08)
Fill in from `report/results/forecast_s11_h15_onset.json` / `_h30_onset.json` and `forecast_s11_h*.json`."""),
]


def notebook() -> dict:
    cells = []
    for kind, src in CELLS:
        cell = {"cell_type": kind, "metadata": {}, "source": src.splitlines(keepends=True)}
        if kind == "code":
            cell.update(execution_count=None, outputs=[])
        cells.append(cell)
    return {"cells": cells, "nbformat": 4, "nbformat_minor": 5,
            "metadata": {"accelerator": "GPU", "colab": {"gpuType": "T4"},
                         "kernelspec": {"name": "python3", "display_name": "Python 3"}}}


if __name__ == "__main__":
    with open(sys.argv[1], "w") as f:
        json.dump(notebook(), f, indent=1)
    print("written", sys.argv[1])
