"""v4.2: the momentum rule traded in shares vs a 0.5% ITM 0DTE option, QQQ, holdout 2019-20 and 2021-26.
Usage: ../../venv/bin/python shares.py"""
import sys, warnings; warnings.filterwarnings("ignore")
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import numpy as np, pandas as pd
import improve as I
from long_scan import CACHE
def load(tag, vx):
    D = I.data("QQQ", tag=tag)
    v = pd.read_pickle(CACHE / vx)["Close"]; v.index = v.index.date
    D["iv0"] = v.shift(1).reindex(D["idx"]).values / 100
    return D
P = {"holdout 2019-20": load("hold", "VXN_1d_hold.pkl"), "2021-26": load("long", "VXN_1d.pkl")}
SH = 37  # $25k / ~$660
for name, D in P.items():
    print(f"== {name}")
    for lab, kw in [("band stop (live)", dict(stop="band")), ("vwap stop", dict(stop="vwap")),
                    ("band, max 1/day", dict(stop="band", max_trades=1)), ("band, max 2/day", dict(stop="band", max_trades=2))]:
        t = I.backtest(D, **kw)
        sh = SH * (t.side * (t.x - t.e) - 1.0 * t.e / 1e4)
        o = I.opt_pnl(D, t, 1.35, moneyness=0.5)
        pf = lambda a: np.nansum(a[a > 0]) / -np.nansum(a[a < 0])
        yrs = sorted(set(t.year))
        print(f"  {lab:18s} n={len(t):4d}  SHARES ${sh.sum():7.0f} PF {pf(sh.values):.2f} ${sh.mean():5.1f}/tr | ITM opt@1.35xIV ${np.nansum(o):7.0f} PF {pf(o):.2f} | shares by yr: " + " ".join(f"{y}:{sh[t.year==y].sum():.0f}" for y in yrs))
