"""
Gambar contoh trade backtest obc_strategy (panel kiri M15 = asal zona, panel kanan M1 = eksekusi).

    python -m tg_signal.obc_charts --cfg H1_obfvg_t1_either_bb-off_skip_rr3_b0.3 --n 3

Output: data/obc_charts/<no>_<dir>_<outcome>.png
"""
from __future__ import annotations

import argparse

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from tg_signal import settings
from tg_signal.market_data import load_m1

UP, DN = "#26a69a", "#ef5350"


def _candles(ax, df: pd.DataFrame, width: float):
    x = range(len(df))
    for i, (o, h, l, c) in enumerate(df[["open", "high", "low", "close"]].itertuples(index=False)):
        col = UP if c >= o else DN
        ax.vlines(i, l, h, color=col, lw=0.8)
        ax.bar(i, max(abs(c - o), 0.02), bottom=min(o, c), width=width, color=col, edgecolor=col)
    ticks = list(x)[:: max(1, len(df) // 8)]
    ax.set_xticks(ticks)
    ax.set_xticklabels([(df.index[i] + pd.Timedelta(hours=7)).strftime("%d/%m %H:%M") for i in ticks],
                       rotation=30, fontsize=7)
    ax.grid(alpha=0.2)


def _xi(df: pd.DataFrame, t) -> int:
    return int(df.index.searchsorted(pd.Timestamp(t), side="right") - 1)


def _badge(ax, x, y, k: int, col: str, dy: float = 0) -> None:
    ax.annotate(str(k), (x, y), xytext=(0, dy), textcoords="offset points", ha="center", va="center",
                fontsize=9, weight="bold", color=col,
                bbox=dict(boxstyle="circle,pad=0.25", fc="white", ec=col, lw=1.5), zorder=5)


def plot_trade(tr: pd.Series, m1: pd.DataFrame, path) -> None:
    buy = tr.dir == "BUY"
    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    t = {k: pd.Timestamp(tr[k]) for k in ("ob_time", "bos_time", "arm_time", "choch_time", "time", "exit_time")}
    m15 = m1[t["ob_time"] - pd.Timedelta(hours=6): t["exit_time"] + pd.Timedelta(hours=1)].resample("15min").agg(agg).dropna()
    a = m1[t["arm_time"] - pd.Timedelta(minutes=50): t["exit_time"] + pd.Timedelta(minutes=15)]
    if len(a) > 260:   # trade panjang: tampilkan M3 agar tetap terbaca
        a = a.resample("3min").agg(agg).dropna()
    tf = "M1" if (a.index[1] - a.index[0]) == pd.Timedelta(minutes=1) else "M3"
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(17, 8.2), gridspec_kw={"width_ratios": [1, 1.4]})
    zc = "#2e7d32" if buy else "#c62828"
    zlo, zhi = min(tr.zone_bottom, tr.zone_top), max(tr.zone_bottom, tr.zone_top)
    kata = ("high", "di atas") if buy else ("low", "di bawah")

    # --- M15: asal zona
    _candles(ax1, m15, 0.6)
    xo, xb, xa1 = (_xi(m15, t[k]) for k in ("ob_time", "bos_time", "arm_time"))
    ax1.add_patch(plt.Rectangle((xo - 0.4, zlo), len(m15) - xo, zhi - zlo, color=zc, alpha=0.18))
    _badge(ax1, xo, zlo if buy else zhi, 1, zc, -16 if buy else 16)
    top1 = m15.high.max()
    ax1.axvline(xb, color="#555", ls=":", lw=1.2)
    _badge(ax1, xb, top1, 2, "#555")
    ax1.axvline(xa1, color="#ef6c00", ls="--", lw=1.2)
    _badge(ax1, xa1, top1, 3, "#ef6c00", -22)
    ax1.set_title(f"M15 — mencari zona {tr.kind}", fontsize=10)

    # --- M1/M3: konfirmasi & eksekusi
    _candles(ax2, a, 0.6)
    n = len(a)
    ax2.axhspan(zlo, zhi, color=zc, alpha=0.12)
    xa, xc, xe, xx = (_xi(a, t[k]) for k in ("arm_time", "choch_time", "time", "exit_time"))
    top2 = a.high.max()
    ax2.axvline(xa, color="#ef6c00", ls="--", lw=1.2)
    _badge(ax2, xa, top2, 3, "#ef6c00")
    ax2.hlines(tr.choch_level, max(0, xa - 20), xc, color="#6a1b9a", lw=1.6)
    _badge(ax2, xc, tr.choch_level, 4, "#6a1b9a", 16 if buy else -16)
    if pd.notna(tr.fvg_top):
        xf = _xi(a, tr.fvg_time)
        ax2.add_patch(plt.Rectangle((xf - 0.4, min(tr.fvg_top, tr.fvg_bottom)), xe - xf + 1,
                                    abs(tr.fvg_top - tr.fvg_bottom), color="#1e88e5", alpha=0.35))
    for lvl, lab, col, ls in ((tr.entry, f"Entry {tr.entry}", "#1565c0", "-"), (tr.sl, f"SL {tr.sl}", DN, "--"),
                              (tr.tp, f"TP {tr.tp}", UP, "--")):
        ax2.hlines(lvl, xe, n - 1, color=col, lw=1.2, ls=ls)
        ax2.text(n - 1, lvl, f" {lab}", fontsize=8, color=col, va="center")
    ax2.plot(xe, tr.entry, marker="^" if buy else "v", color="#1565c0", ms=9, zorder=4)
    _badge(ax2, xe, tr.entry, 5, "#1565c0", -18 if buy else 18)
    win = tr.outcome == "TP"
    ax2.plot(xx, tr.tp if win else tr.sl, marker="X", color=UP if win else DN, ms=11, zorder=4)
    _badge(ax2, xx, tr.tp if win else tr.sl, 6, UP if win else DN, 18 if buy == win else -18)
    ax2.set_xlim(-1, n + 14)
    ax2.set_title(f"{tf} — konfirmasi & eksekusi  |  hasil: {tr.outcome} ({tr.R:+.1f}R)", fontsize=10)

    wib = lambda k: (t[k] + pd.Timedelta(hours=7)).strftime("%H:%M")
    fvg_txt = (f"limit di ujung FVG {tr.conf_tf} (kotak biru) = {tr.fvg_top}" if pd.notna(tr.fvg_top)
               else "tanpa FVG → market")
    lines = [
        f"1  OB M15: candle {'bearish' if buy else 'bullish'} terakhir sebelum impuls {'naik' if buy else 'turun'}"
        f" → zona {zlo}–{zhi}{' (diikuti FVG M15)' if tr.ob_fvg else ''}",
        f"2  BOS M15 {wib('bos_time')}: close menembus swing {kata[0]} → zona aktif, bias EMA {'naik' if buy else 'turun'}",
        f"3  {wib('arm_time')}: harga kembali menyentuh zona → mulai cari CHoCH (maks 2 jam)",
        f"4  {wib('choch_time')}: CHoCH {tr.conf_tf} — close {kata[1]} swing {'high' if buy else 'low'} terakhir sebelum "
        f"titik balik (garis ungu {tr.choch_level})",
        f"5  {wib('time')}: {fvg_txt} terisi → {tr.dir} {tr.entry}, SL {tr.sl} (ujung swing ± $0.3), "
        f"TP {tr.tp} (3R), risiko ${tr.risk}",
        f"6  {wib('exit_time')}: kena {tr.outcome} → {tr.R:+.1f}R",
    ]
    fig.text(0.01, 0.01, "\n".join(lines).replace("$", r"\$"), fontsize=9, family="monospace", va="bottom")
    fig.suptitle(f"XAUUSD {tr.dir} — {(t['time'] + pd.Timedelta(hours=7)):%d %b %Y} (jam WIB)", fontsize=12,
                 weight="bold")
    fig.tight_layout(rect=(0, 0.17, 1, 1))
    fig.savefig(path, dpi=110)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", default="H1_obfvg_t1_either_bb-off_skip_rr3_b0.3")
    ap.add_argument("--n", type=int, default=3)
    args = ap.parse_args()
    tr = pd.read_csv(settings.DATA_DIR / "obc_trades.csv")
    tr = tr[tr.cfg == args.cfg]
    m1 = load_m1("M1")
    out = settings.DATA_DIR / "obc_charts"
    out.mkdir(exist_ok=True)
    picks = pd.concat([tr[(tr.outcome == o) & (tr.dir == d)].sort_values("time").tail(args.n // 2 + 1)
                       for o in ("TP", "SL") for d in ("BUY", "SELL")])
    for k, (_, row) in enumerate(picks.iterrows(), 1):
        p = out / f"{k:02d}_{row.dir}_{row.outcome}.png"
        plot_trade(row, m1, p)
        print(p)


if __name__ == "__main__":
    main()
