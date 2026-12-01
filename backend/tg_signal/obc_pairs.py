"""
Uji metode OB CHoCH M3 (obc_strategy, konfigurasi live) di XAUUSD 2023–2026 dan pair lain.

    python -m tg_signal.obc_pairs                    # semua simbol, unduh M1 dari MT5 bila cache belum ada
    python -m tg_signal.obc_pairs --symbols XAUUSD EURUSD

Cache: data/obc_m1_<SIMBOL>.csv.gz (M1 sejak START). Ambang $ (risiko, zona, FVG, buffer SL) dibuat untuk
XAUUSD Jun 2025–Nov 2026; simbol lain diskalakan dengan unit = median ATR14 M15 simbol / median ATR14 M15
XAU periode itu. XAUUSD sendiri unit = 1 (ambang asli) di seluruh periode.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from tg_signal import settings
from tg_signal.market_data import fetch_from_mt5, load_m1
from tg_signal.obc_strategy import Market, run
from tg_signal.pro_strategy import stats

START = datetime(2023, 1, 1, tzinfo=timezone.utc)
SYMBOLS = ("XAUUSD", "XAGUSD", "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "US30", "US500", "BTCUSD",
           "ETHUSD")


def bars(symbol: str) -> pd.DataFrame:
    p = settings.DATA_DIR / f"obc_m1_{symbol}.csv.gz"
    if not p.exists():
        print(f"unduh M1 {symbol} …", flush=True)
        df = fetch_from_mt5(START, datetime.now(timezone.utc), symbol=symbol, tf="M1")
        df.to_csv(p, compression="gzip")
    df = pd.read_csv(p, parse_dates=["time"], index_col="time")
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    return df


def atr15(m1: pd.DataFrame) -> float:
    m15 = m1.resample("15min").agg({"high": "max", "low": "min", "close": "last"}).dropna()
    tr = np.maximum(m15.high - m15.low, np.maximum(abs(m15.high - m15.close.shift()), abs(m15.low - m15.close.shift())))
    return float(tr.rolling(14).mean().median())


def main() -> None:
    from tg_signal.obc_live import CFG

    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="*", default=SYMBOLS)
    args = ap.parse_args()
    ref = load_m1("M1")
    ref_atr = atr15(ref[ref.index >= "2025-06-16"])
    rows, per_year = [], []
    for sym in args.symbols:
        m1 = bars(sym)
        unit = 1.0 if sym == "XAUUSD" else atr15(m1) / ref_atr
        mk = Market(m1, unit)
        t = run(mk, CFG)
        if t.empty:
            print(f"{sym}: tidak ada trade")
            continue
        t["year"] = t.time.dt.year
        st = stats(t)
        yrs = {y: stats(g) for y, g in t.groupby("year")}
        pos = sum(v["R"] > 0 for v in yrs.values())
        rows.append({"symbol": sym, "unit": round(unit, 4), **st, "tahun_positif": f"{pos}/{len(yrs)}",
                     **{f"PF_{y}": v["PF"] for y, v in yrs.items()}, **{f"R_{y}": v["R"] for y, v in yrs.items()}})
        t.assign(symbol=sym).to_csv(settings.DATA_DIR / f"obc_pair_trades_{sym}.csv", index=False)
        print(f"{sym:7} unit {unit:8.4f} | {st} | per tahun "
              + " ".join(f"{y}: n{v['trades']} PF{v['PF']} R{v['R']:+g}" for y, v in yrs.items()), flush=True)
    res = pd.DataFrame(rows)
    res.to_csv(settings.DATA_DIR / "obc_pairs.csv", index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 40):
        print(res.to_string(index=False))


if __name__ == "__main__":
    main()
