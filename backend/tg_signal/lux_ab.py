"""
Backtest A/B: definisi struktur kita vs LuxAlgo Smart Money Concepts (detectors/luxalgo_smc.py).

    python -m tg_signal.lux_ab             # SMC Top-Down (config live pro_live) XAUUSD 2023–2026
    python -m tg_signal.lux_ab obc         # OB CHoCH M3 (config live obc_live) XAUUSD 2023–2026

Engine = pro_strategy.run_side (sama persis dengan runner live), hanya dua bagian yang ditukar:
- trig: frac      = CHoCH fractal ±2 kita (live)
        lux_choch = label CHoCH internal LuxAlgo M5 searah setelah POI disentuh
        lux_any   = CHoCH atau BOS internal LuxAlgo M5 searah
- poi : ours      = FVG/OB/IFVG M15 dari detectors/poi.py (live)
        lux_ob    = OB internal LuxAlgo M15
        lux_obfvg = OB internal + FVG LuxAlgo M15
OB CHoCH M3 (obc_strategy.simulate): trig sama (CHoCH M3 fractal vs break internal LuxAlgo M3);
zone: ours = OB find_obs M15 (live) | lux_ob = OB internal LuxAlgo M15.
Data: M1 2023–Des 2026 (cache obc_m1_XAUUSD) di-resample ke M5. Tanpa filter news (sama untuk semua varian).
"""
from __future__ import annotations

import itertools
import sys

import pandas as pd

from tg_signal import obc_strategy as ob
from tg_signal import pro_strategy as ps
from tg_signal import settings
from tg_signal.obc_pairs import bars
from tg_signal.pro_live import CFG, EMA_SPAN, BIAS_TF, MIN_SLOPE

TRIGS = ("frac", "lux_choch", "lux_any")
POIS = ("ours", "lux_ob", "lux_obfvg")


def m5_from_m1(m1: pd.DataFrame) -> pd.DataFrame:
    return m1.resample("5min").agg({"open": "first", "high": "max", "low": "min", "close": "last",
                                    "spread": "mean"}).dropna()


def run(df: pd.DataFrame, trig: str, poi: str, cfg: ps.Cfg = CFG) -> pd.DataFrame:
    mk = ps.Market(df, EMA_SPAN, BIAS_TF, MIN_SLOPE, trig=trig, poi=poi)
    return pd.DataFrame(ps.run_side(mk, cfg, True) + ps.run_side(mk, cfg, False))


def summarize(t: pd.DataFrame) -> dict:
    row = {}
    for k, v in ps.stats(t).items():
        row[k] = v
    for k, v in ps.stats(t[t.time < ps.SPLIT]).items():
        row[f"pre_{k}"] = v
    for k, v in ps.stats(t[t.time >= ps.SPLIT]).items():
        row[f"uji_{k}"] = v
    if not t.empty:
        for y, g in t.groupby(t.time.dt.year):
            row[f"PF_{y}"] = ps.stats(g)["PF"]
            row[f"R_{y}"] = round(g.R.sum(), 1)
    return row


def main() -> None:
    df = m5_from_m1(bars("XAUUSD"))
    print(f"M5 XAUUSD {df.index[0]:%Y-%m-%d} → {df.index[-1]:%Y-%m-%d} ({len(df)} bar) | cfg live: {CFG.name}")
    rows, all_t = [], []
    for trig, poi in itertools.product(TRIGS, POIS):
        t = run(df, trig, poi)
        if not t.empty:
            t["var"] = f"{trig}|{poi}"
            all_t.append(t)
        rows.append({"trig": trig, "poi": poi, **summarize(t)})
        print(f"  {trig:9s} {poi:9s} → {rows[-1].get('trades', 0)} trade, PF {rows[-1].get('PF')}", flush=True)
    res = pd.DataFrame(rows)
    res.to_csv(settings.DATA_DIR / "lux_ab_pro.csv", index=False)
    if all_t:
        pd.concat(all_t).to_csv(settings.DATA_DIR / "lux_ab_pro_trades.csv", index=False)
    cols = ["trig", "poi", "trades", "wr%", "R", "PF", "maxDD_R", "per_mgg", "pre_PF", "uji_PF"] + \
        [c for c in res.columns if c.startswith("PF_")]
    with pd.option_context("display.width", 250):
        print(res[cols].to_string(index=False))


def main_obc() -> None:
    from tg_signal.obc_live import CFG as OCFG
    m1 = bars("XAUUSD")
    print(f"M1 XAUUSD {m1.index[0]:%Y-%m-%d} → {m1.index[-1]:%Y-%m-%d} | cfg live: {OCFG.name}")
    rows, all_t = [], []
    for trig, zone in itertools.product(TRIGS, ("ours", "lux_ob")):
        t = ob.run(ob.Market(m1, trig=trig, zone=zone), OCFG)
        if not t.empty:
            t["var"] = f"{trig}|{zone}"
            all_t.append(t)
        rows.append({"trig": trig, "zone": zone, **summarize(t)})
        print(f"  {trig:9s} {zone:7s} → {rows[-1].get('trades', 0)} trade, PF {rows[-1].get('PF')}", flush=True)
    res = pd.DataFrame(rows)
    res.to_csv(settings.DATA_DIR / "lux_ab_obc.csv", index=False)
    if all_t:
        pd.concat(all_t).to_csv(settings.DATA_DIR / "lux_ab_obc_trades.csv", index=False)
    cols = ["trig", "zone", "trades", "wr%", "R", "PF", "maxDD_R", "per_mgg", "pre_PF", "uji_PF"] + \
        [c for c in res.columns if c.startswith("PF_")]
    with pd.option_context("display.width", 250):
        print(res[cols].to_string(index=False))


if __name__ == "__main__":
    main_obc() if sys.argv[1:] == ["obc"] else main()
