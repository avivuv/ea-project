"""
Metode manual user "OB/BB M15 + CHoCH M1/M3 + limit di FVG CHoCH" (1 Des 2026), XAUUSD. Hanya backtest.

    python -m tg_signal.obc_strategy

Alur (BUY; SELL kebalikannya, dihitung di ruang harga dinegasikan):
1. Bias: EMA50 > EMA200 di M15 atau H1 (bar terakhir yang sudah close) → hanya BUY.
2. Zona M15:
   OB : BOS bullish M15 = close pertama di atas swing high fractal ±2 terakhir. OB = candle bearish
        (maks 3 bar mundur) dari candle ber-low terendah di kaki itu; zona [low, open].
        fvg = ada FVG bullish M15 di kaki OB → bar BOS (OB "diikuti FVG").
   BB : OB berlawanan (supply) yang ditembus close M15 → zona sama berbalik jadi demand,
        aktif sejak bar penembusan. counter = boleh melawan bias EMA.
   Zona mati bila close M15 di bawah tepi distal; umur maks 3 hari.
3. Sentuhan: bar M1 low ≤ tepi proximal. Sentuhan berikutnya baru dihitung setelah ada bar M15 yang
   seluruhnya di atas zona. Zona dipakai sampai sentuhan ke-N (1 / 2).
4. Armed sampai CHoCH, maks 120 menit; batal bila zona mati.
5. CHoCH (M1 | M3 | either = mana yang duluan): close di atas swing high fractal ±2 terakhir
   sebelum low terendah sejak armed.
6. Entry: limit di tepi proximal FVG bullish terakhir yang belum tersentuh di kaki CHoCH (low → bar CHoCH),
   berlaku 30 menit; batal bila TP/SL tersentuh dulu. Tidak ada FVG → skip | market.
7. SL = low terendah (M1) sejak armed − buffer; TP = RR × risiko. Risiko $1–$10.
8. Hanya 1 setup/posisi aktif sekaligus (lintas arah). Tanpa filter sesi/news/harian.
Harga bar = BID; BUY masuk di ask, SELL keluar di ask. SL & TP satu bar → SL.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass

import numpy as np
import pandas as pd

from tg_signal import settings
from tg_signal.market_data import load_m1
from tg_signal.ote_strategy import _fractals
from tg_signal.detectors import luxalgo_smc as lux
from tg_signal.pro_strategy import SPLIT, stats

ZONE_MIN = 0.5            # $ — tinggi zona minimal
FVG15_MIN = 0.3           # $ — FVG M15 minimal (syarat OB diikuti FVG)
FVG_MIN = 0.1             # $ — FVG LTF minimal (tempat limit)
ZONE_AGE = 3 * 24 * 60    # bar M1
DEAD_SCAN = 600           # bar M15
MAX_TOUCH = 2
ARM_WAIT = 120            # menit
PEND_WAIT = 30            # menit
RISK_MIN, RISK_MAX = 1.0, 10.0


@dataclass(frozen=True)
class Cfg:
    bias: str = "M15"      # M15 | H1
    ob_fvg: bool = True    # OB wajib diikuti FVG M15
    touch: int = 1         # zona dipakai sampai sentuhan ke-N
    conf: str = "either"   # M1 | M3 | either
    bb: str = "trend"      # off | trend | counter
    nofvg: str = "skip"    # kaki CHoCH tanpa FVG: skip | market; always = selalu market saat CHoCH close
    rr: float = 3.0
    sl_buf: float = 0.3
    be: float = 0.0        # pindah SL ke entry setelah harga mencapai be × R (0 = mati)

    @property
    def name(self) -> str:
        return (f"{self.bias}_{'obfvg' if self.ob_fvg else 'oball'}_t{self.touch}_{self.conf}_"
                f"bb-{self.bb}_{self.nofvg}_rr{self.rr:g}_b{self.sl_buf:g}" + (f"_be{self.be:g}" if self.be else ""))


def _dead(c: np.ndarray, start: int, bottom: float) -> int:
    end = min(len(c), start + DEAD_SCAN)
    idx = np.flatnonzero(c[start:end] < bottom)
    return start + int(idx[0]) if len(idx) else end


def find_obs(o, h, l, c, u: float = 1.0) -> list[tuple]:
    """OB bullish M15 di ruang BUY: (top, bottom, created, dead, fvg, indeks candle OB)."""
    n = len(c)
    sh, _ = _fractals(h, l)
    out = []
    level, lv = None, -1
    for b in range(4, n):
        if level is not None and c[b] > level:
            m = lv + int(np.argmin(l[lv:b + 1]))
            j = next((j for j in range(m, max(m - 4, lv - 1), -1) if c[j] < o[j]), None)
            if j is not None and o[j] - l[j] >= ZONE_MIN * u:
                fvg = any(l[k] - h[k - 2] >= FVG15_MIN * u for k in range(j + 2, b + 1))
                out.append((o[j], l[j], b, _dead(c, b + 1, l[j]), fvg, j))
            level = None
        if sh[b - 2]:
            level, lv = h[b - 2], b - 2
    return out


def _bias(m1: pd.DataFrame, t: np.ndarray, rule: str) -> dict:
    df = m1.resample(rule).agg({"close": "last"}).dropna()
    cl = df["close"].to_numpy()
    e50 = df["close"].ewm(span=50, adjust=False).mean().to_numpy()
    e200 = df["close"].ewm(span=200, adjust=False).mean().to_numpy()
    close_t = (df.index + pd.Timedelta(rule)).values.astype("datetime64[ns]")
    k = np.searchsorted(close_t, t + np.timedelta64(1, "m"), side="right") - 1
    ok = k >= 0
    kk = np.where(ok, k, 0)
    warm = np.arange(len(df)) >= 200
    return {d: ((s * e50 > s * e200) & warm)[kk] & ok for d, s in ((True, 1), (False, -1))}


def _space(a: tuple, is_buy: bool) -> tuple:
    o, h, l, c = a
    return (o, h, l, c) if is_buy else (-o, -l, -h, -c)


class Market:
    def __init__(self, m1: pd.DataFrame, unit: float = 1.0, trig: str = "frac", zone: str = "ours"):
        """unit = skala harga instrumen relatif XAUUSD (semua ambang $ dikali unit).
        trig: "frac" (CHoCH fractal ±2, live) | "lux_choch" | "lux_any" — CHoCH M3 diganti break internal LuxAlgo M3.
        zone: "ours" (OB/BB find_obs, live) | "lux_ob" — zona = OB internal LuxAlgo M15 (tanpa BB)."""
        self.trig = trig
        self.df, self.u = m1, unit
        t = m1.index.values.astype("datetime64[ns]")
        self.t, self.n = t, len(m1)
        raw = tuple(m1[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        self.spr = m1["spread"].to_numpy(float)
        self.arr = {d: _space(raw, d) for d in (True, False)}
        self.sh1 = {d: _fractals(a[1], a[2])[0] for d, a in self.arr.items()}

        agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
        m3 = m1.resample("3min").agg(agg).dropna()
        self.t3 = m3.index.values.astype("datetime64[ns]")
        self.q3 = np.searchsorted(self.t3, t, side="right") - 1
        self.end3 = np.r_[self.q3[1:] != self.q3[:-1], True]
        raw3 = tuple(m3[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        self.arr3 = {d: _space(raw3, d) for d in (True, False)}
        self.sh3 = {d: _fractals(a[1], a[2])[0] for d, a in self.arr3.items()}
        if trig != "frac":
            r3 = lux.compute(m3)
            n3 = len(m3)
            self.lux3 = {d: (np.zeros(n3, np.int8), np.full(n3, np.nan), np.zeros(n3, int)) for d in (True, False)}
            for ev_ in r3.events:
                if ev_.scope == "internal":
                    d = ev_.dir == lux.BULLISH
                    brk, lvl, piv = self.lux3[d]
                    brk[ev_.i] = 2 if ev_.kind == "CHoCH" else 1
                    lvl[ev_.i] = ev_.level if d else -ev_.level
                    piv[ev_.i] = ev_.pivot_i

        self.bias = {"M15": _bias(m1, t, "15min"), "H1": _bias(m1, t, "1h")}

        m15 = m1.resample("15min").agg(agg).dropna()
        raw15 = tuple(m15[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        n15 = len(m15)
        close15 = (m15.index + pd.Timedelta(minutes=15)).values.astype("datetime64[ns]")
        to_ltf = np.searchsorted(t, close15, side="left") - 1
        k15_of = np.searchsorted(m15.index.values.astype("datetime64[ns]"), t, side="right") - 1

        if zone == "ours":
            obs = {d: find_obs(*_space(raw15, d), unit) for d in (True, False)}
        else:
            obs = {True: [], False: []}
            for z in lux.compute(m15).obs:
                if z.scope != "internal":
                    continue
                d = z.bias == lux.BULLISH
                tp_, bt_ = max(z.top, z.bottom), min(z.top, z.bottom)
                if tp_ - bt_ < ZONE_MIN * unit:
                    continue
                dd = z.dead if z.dead is not None else n15
                obs[d].append((tp_, bt_, z.created, dd, False, z.src) if d else (-bt_, -tp_, z.created, dd, False, z.src))
        zones = []   # (dir, kind, fvg, top, bottom, created15, dead15, candle_ob15)
        for d in (True, False):
            c15 = _space(raw15, d)[3]
            zones += [(d, "OB", f, tp, bt, cr, dd, j) for tp, bt, cr, dd, f, j in obs[d]]
            for tp, bt, cr, dd, f, j in (obs[not d] if zone == "ours" else ()):
                if dd < n15:
                    top, bottom = -bt, -tp
                    zones.append((d, "BB", True, top, bottom, dd, _dead(c15, dd + 1, bottom), j))
        self.n_zones = pd.Series([f"{'BUY' if z[0] else 'SELL'}_{z[1]}" for z in zones]).value_counts().to_dict()

        t15 = m15.index
        self.zone_info = [(t15[z[7]], t15[z[5]]) for z in zones]   # (waktu candle OB, waktu BOS/penembusan)
        ev = []
        self.zl = []   # per zid: (dir, kind, fvg, top, bottom, mulai_ltf, mati_ltf) — ruang harga arah itu
        for zid, (d, kind, fvg, top, bottom, cr, dd, _) in enumerate(zones):
            L = self.arr[d][2]
            l15 = _space(raw15, d)[2]
            start = int(to_ltf[cr]) + 1
            dead = int(to_ltf[dd]) if dd < n15 else self.n
            self.zl.append((d, kind, fvg, top, bottom, start, dead))
            end = min(dead, start + ZONE_AGE, self.n - 2)
            if end <= start:
                continue
            inside = L[start:end] <= top
            pos, no = 0, 0
            while no < MAX_TOUCH:
                idx = np.flatnonzero(inside[pos:])
                if not len(idx):
                    break
                ti = start + pos + int(idx[0])
                no += 1
                ev.append((ti, d, kind, fvg, no, top, bottom, dead, zid))
                k0 = int(k15_of[ti]) + 1
                above = np.flatnonzero(l15[k0:min(n15, k0 + DEAD_SCAN)] > top)
                if not len(above):
                    break
                nxt = int(to_ltf[k0 + int(above[0])]) + 1
                if nxt >= end:
                    break
                pos = nxt - start
        ev.sort(key=lambda e: e[0])
        self.events = ev


def _level(H, L, sh, a: int, x: int) -> tuple[int, float, int]:
    """(indeks low terendah sejak a, level CHoCH = swing high terakhir sebelum low itu, indeks swing)."""
    lo = a + int(np.argmin(L[a:x + 1]))
    k = next((k for k in range(lo - 1, max(a - 60, 2), -1) if sh[k] and k + 2 <= x), None)
    if k is None:
        k = max(0, a - 6) + int(np.argmax(H[max(0, a - 6):a + 1]))
    return lo, H[k], k


def _choch(H, L, C, sh, a: int, x: int):
    """(low index, level, swing index) bila bar x close di atas level CHoCH; None bila belum."""
    lo, level, k = _level(H, L, sh, a, x)
    return (lo, level, k) if x > lo and C[x] > level else None


def _fvg_limit(H, L, lo: int, x: int, u: float = 1.0):
    """(tepi proximal, tepi distal, indeks bar ke-3 FVG) atau None."""
    for k in range(x, lo + 1, -1):
        if L[k] - H[k - 2] >= FVG_MIN * u and (k == x or L[k + 1:x + 1].min() > L[k]):
            return L[k], H[k - 2], k
    return None


def simulate(mk: Market, cfg: Cfg, e: tuple, counter: bool, probe: dict | None = None):
    """Return (trade | None, indeks bar terakhir setup).

    probe (mode live): diisi "chochs" (semua CHoCH terkonfirmasi), "armed" (setup yang masih menunggu CHoCH
    di bar terakhir mk.n - 2) dan "order" (limit yang harus dipasang karena CHoCH terjadi di bar terakhir)."""
    u = mk.u
    arm, d, kind, fvg, no, top, bottom, dead, zid = e
    O, H, L, C = mk.arr[d]
    H3, L3, C3 = mk.arr3[d][1:]
    spr, n = mk.spr, mk.n
    sgn = 1 if d else -1
    conf = None
    last = min(arm + ARM_WAIT, n - 2)
    for i in range(arm + 1, last + 1):
        if i >= dead:
            return None, i
        if cfg.conf in ("M1", "either"):
            ch = _choch(H, L, C, mk.sh1[d], arm, i)
            if ch is not None:
                fv = _fvg_limit(H, L, ch[0], i, u)
                conf = ("M1", ch[1], fv, None if fv is None else mk.t[fv[2] - 2], mk.t[ch[2]])
        if conf is None and cfg.conf in ("M3", "either") and mk.end3[i]:
            x, a3 = int(mk.q3[i]), int(mk.q3[arm])
            if mk.trig == "frac":
                ch = _choch(H3, L3, C3, mk.sh3[d], a3, x)
            else:
                brk, lvl, piv = mk.lux3[d]
                lo3 = a3 + int(np.argmin(L3[a3:x + 1]))
                ok = x > lo3 and brk[x] > 0 and (mk.trig == "lux_any" or brk[x] == 2)
                ch = (lo3, lvl[x], int(piv[x])) if ok else None
            if ch is not None:
                fv = _fvg_limit(H3, L3, ch[0], x, u)
                conf = ("M3", ch[1], fv, None if fv is None else mk.t3[fv[2] - 2], mk.t3[ch[2]])
        if conf is not None:
            break
        if probe is not None and i == n - 2:
            tf_w = "M3" if cfg.conf == "M3" else "M1"
            if tf_w == "M3":
                _, lvl, k = _level(H3, L3, mk.sh3[d], int(mk.q3[arm]), int(mk.q3[i]))
                kt = mk.t3[k]
            else:
                _, lvl, k = _level(H, L, mk.sh1[d], arm, i)
                kt = mk.t[k]
            probe["armed"] = {"dir": d, "arm_i": arm, "top": top, "bottom": bottom, "level": lvl, "swing_t": kt,
                              "tf": tf_w, "zid": zid}
    else:
        return None, last
    sl = L[arm:i + 1].min() - cfg.sl_buf * u
    tf, level, fv, fv_t, sw_t = conf
    if probe is not None:
        probe.setdefault("chochs", []).append({"dir": d, "tf": tf, "level": level, "swing_t": sw_t, "i": i,
                                               "zid": zid})
    lim = None if fv is None or cfg.nofvg == "always" else fv[0]
    if lim is None and cfg.nofvg == "skip":
        return None, i

    def rec(entry, risk, tp, ei, xi, r, why, etype):
        return {"time": pd.Timestamp(mk.t[ei], tz="UTC"), "dir": "BUY" if d else "SELL", "kind": kind,
                "counter": counter, "ob_fvg": fvg, "touch": no, "conf_tf": tf, "entry_type": etype,
                "entry": round(sgn * entry, 2), "sl": round(sgn * sl, 2), "tp": round(sgn * tp, 2),
                "risk": round(risk, 2), "R": round(r, 3), "outcome": why,
                "exit_time": pd.Timestamp(mk.t[xi], tz="UTC"),
                "ob_time": mk.zone_info[zid][0], "bos_time": mk.zone_info[zid][1],
                "arm_time": pd.Timestamp(mk.t[arm], tz="UTC"), "choch_time": pd.Timestamp(mk.t[i], tz="UTC"),
                "zone_top": round(sgn * top, 2), "zone_bottom": round(sgn * bottom, 2),
                "choch_level": round(sgn * level, 2),
                "fvg_top": None if fv is None else round(sgn * fv[0], 2),
                "fvg_bottom": None if fv is None else round(sgn * fv[1], 2),
                "fvg_time": None if fv is None else pd.Timestamp(fv_t, tz="UTC")}

    if lim is None:
        ei = i + 1
        entry = O[ei] + (spr[ei] if d else 0.0)
        risk = entry - sl
        if not (RISK_MIN * u <= risk <= RISK_MAX * u):
            return None, i
        tp = entry + cfg.rr * risk
        etype = "market"
    else:
        risk = lim - sl
        if not (RISK_MIN * u <= risk <= RISK_MAX * u):
            return None, i
        tp = lim + cfg.rr * risk
        etype = "fvg"
        if probe is not None and i == n - 2:
            probe["order"] = {"dir": d, "arm_i": arm, "lim": lim, "sl": sl, "tp": tp, "risk": risk, "tf": tf,
                              "top": top, "bottom": bottom, "level": level, "zid": zid}
        ei, j = None, i
        for j in range(i + 1, min(i + PEND_WAIT, n - 2) + 1):
            cost = spr[j] if d else 0.0
            xadj = 0.0 if d else spr[j]
            if L[j] + cost <= lim:
                entry = min(lim, O[j] + cost)
                risk = entry - sl
                ei = j
                if L[j] - xadj <= sl:
                    return rec(entry, risk, tp, j, j, (sl - entry) / risk, "SL", etype), j
                ei = j + 1
                break
            if H[j] - xadj >= tp or L[j] <= sl:
                return None, j
        if ei is None:
            return None, j
    e0 = ei if etype == "market" else ei - 1
    stop, be_on = sl, False
    for j in range(ei, n - 1):
        xadj = 0.0 if d else spr[j]
        if L[j] - xadj <= stop:
            return rec(entry, risk, tp, e0, j, (stop - entry) / risk, "BE" if be_on else "SL", etype), j
        if H[j] - xadj >= tp:
            return rec(entry, risk, tp, e0, j, (tp - entry) / risk, "TP", etype), j
        if cfg.be and not be_on and H[j] - xadj >= entry + cfg.be * risk:
            stop, be_on = entry, True      # berlaku mulai bar berikutnya (konservatif)
    return None, n - 1


def run(mk: Market, cfg: Cfg, probe: dict | None = None) -> pd.DataFrame:
    trades, free = [], 0
    bias = mk.bias[cfg.bias]
    for e in mk.events:
        i, d, kind, fvg, no = e[:5]
        if i < free or no > cfg.touch:
            continue
        with_trend = bool(bias[d][i])
        if kind == "OB":
            if not with_trend or (cfg.ob_fvg and not fvg):
                continue
        elif cfg.bb == "off" or (cfg.bb == "trend" and not with_trend):
            continue
        tr, end = simulate(mk, cfg, e, counter=not with_trend, probe=probe)
        if tr:
            trades.append(tr)
        free = end + 1
    return pd.DataFrame(trades)


def main() -> None:
    m1 = load_m1("M1")
    m1 = m1[m1.index >= "2025-06-16"]
    mk = Market(m1)
    print(f"Data M1: {m1.index[0]:%Y-%m-%d} → {m1.index[-1]:%Y-%m-%d} ({mk.n} bar) | zona M15: {mk.n_zones} | "
          f"event sentuhan: {len(mk.events)}", flush=True)
    grid = [Cfg(b, f, t, c, bb, nf) for b, f, t, c, bb, nf in itertools.product(
        ("M15", "H1"), (True, False), (1, 2), ("M1", "M3", "either"), ("off", "trend", "counter"),
        ("skip", "market"))]
    rows, all_t = [], []
    for cfg in grid:
        t = run(mk, cfg)
        if t.empty:
            continue
        t["cfg"] = cfg.name
        all_t.append(t)
        rows.append({"cfg": cfg.name, **{f"all_{k}": v for k, v in stats(t).items()},
                     **{f"tr_{k}": v for k, v in stats(t[t.time < SPLIT]).items()},
                     **{f"te_{k}": v for k, v in stats(t[t.time >= SPLIT]).items()}})
    res = pd.DataFrame(rows)
    res.to_csv(settings.DATA_DIR / "obc_grid.csv", index=False)
    pd.concat(all_t).to_csv(settings.DATA_DIR / "obc_trades.csv", index=False)
    cols = ["cfg", "all_trades", "all_wr%", "all_R", "all_PF", "all_maxDD_R", "tr_trades", "tr_PF", "tr_R",
            "te_trades", "te_PF", "te_R"]
    with pd.option_context("display.width", 260, "display.max_rows", 200):
        print(res[cols].sort_values("all_R", ascending=False).to_string(index=False))
        both = res[(res.tr_PF > 1.1) & (res.te_PF > 1.1) & (res.tr_trades >= 60) & (res.te_trades >= 40)]
        print(f"\nPF > 1.1 di LATIH dan UJI: {len(both)} dari {len(res)} variasi")


if __name__ == "__main__":
    main()
