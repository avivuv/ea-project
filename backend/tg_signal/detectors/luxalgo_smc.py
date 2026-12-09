"""
Port Python dari indikator TradingView "Smart Money Concepts [LuxAlgo]" (Pine v5, indicator.txt di root repo).
Lisensi asli CC BY-NC-SA 4.0 © LuxAlgo — port ini hanya untuk riset/pemakaian pribadi (non-komersial).

Dihitung bar per bar di bar yang sudah close (sama seperti Pine di histori), setting default indikator:
- Swing structure  : leg(50)  — pivot terkonfirmasi 50 bar kemudian.
- Internal structure: leg(5)  — pivot terkonfirmasi 5 bar kemudian; hanya bila level internal ≠ level swing.
- BOS / CHoCH      : close menembus (crossover/crossunder) pivot terakhir yang belum ditembus.
                     CHoCH bila trend (internal/swing) sebelumnya berlawanan, selain itu BOS.
- Order Block      : saat break, candle dengan low terendah (bullish) / high tertinggi (bearish) antara bar
                     pivot dan bar break (bar break tidak ikut). Candle volatil (range ≥ 2×ATR200) memakai
                     high/low yang ditukar ("parsed"), jadi praktis tidak terpilih.
                     Mitigasi default High/Low: OB bullish mati bila low < low OB, bearish bila high > high OB.
                     Indikator menggambar 5 OB internal terbaru yang masih hidup.
- FVG              : timeframe chart. Bullish: low > high[2], close[1] > high[2], body% bar tengah > threshold.
                     Bearish kebalikannya. Threshold auto = 2 × rata-rata kumulatif |body%|.
                     Penghapusan mengikuti Pine apa adanya: bullish mati bila low < tepi bawah (gap terisi
                     penuh); bearish mati bila high > tepi BAWAH gap (field `top` di Pine = high bar ke-3),
                     artinya FVG bearish hilang begitu harga masuk ke gap.
- EQH / EQL        : pivot leg(3) yang selisihnya < 0.1 × ATR200 dari pivot sebelumnya.

Perbedaan kecil yang disengaja: penghapusan OB di Pine memakai `array.remove` di dalam `for…in` (elemen
sesudahnya bisa terlewat satu bar); di sini semua OB yang termitigasi langsung dihapus.

API:
    res = compute(df)          # df: kolom open/high/low/close (+ index waktu opsional), urut naik
    res.events                 # list Event BOS/CHoCH (internal & swing)
    res.obs                    # list Zone OB (internal & swing), dengan bar mati (dead) atau None
    res.fvgs                   # list Zone FVG
    res.eq                     # list (i, "EQH"|"EQL", level, pivot_i)
    res.internal_trend[i], res.swing_trend[i]   # +1 / -1 / 0 setelah bar i close
    res.active_obs(i, "internal")               # OB yang tergambar di chart bila chart berakhir di bar i
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

BULLISH, BEARISH = 1, -1


@dataclass
class Event:
    i: int            # bar break (close menembus level)
    scope: str        # "internal" | "swing"
    kind: str         # "BOS" | "CHoCH"
    dir: int          # +1 bullish, -1 bearish
    level: float      # level pivot yang ditembus
    pivot_i: int      # bar pivot


@dataclass
class Zone:
    created: int      # bar pembuatan (bar break untuk OB, bar ke-3 untuk FVG)
    scope: str        # OB: "internal"|"swing"; FVG: "fvg"
    bias: int         # +1 / -1
    top: float        # untuk OB: barHigh (parsed) ; FVG: tepi atas sebenarnya
    bottom: float     # untuk OB: barLow (parsed) ; FVG: tepi bawah sebenarnya
    src: int          # OB: bar candle OB ; FVG: bar tengah
    dead: int | None = None   # bar pertama zona dihapus (None = masih hidup di akhir data)

    def alive(self, i: int) -> bool:
        """Masih tergambar setelah bar i close."""
        return self.created <= i and (self.dead is None or self.dead > i)


@dataclass
class SmcResult:
    n: int
    events: list[Event] = field(default_factory=list)
    obs: list[Zone] = field(default_factory=list)
    fvgs: list[Zone] = field(default_factory=list)
    eq: list[tuple] = field(default_factory=list)
    internal_trend: np.ndarray | None = None
    swing_trend: np.ndarray | None = None
    trail_top: np.ndarray | None = None      # strong/weak high & premium/discount
    trail_bottom: np.ndarray | None = None
    index: pd.Index | None = None

    def active_obs(self, i: int, scope: str = "internal", limit: int = 5) -> list[Zone]:
        """OB yang tergambar bila chart berakhir di bar i: `limit` OB terbaru yang masih hidup."""
        out = [z for z in reversed(self.obs) if z.scope == scope and z.alive(i)]
        return out[:limit]

    def active_fvgs(self, i: int) -> list[Zone]:
        return [z for z in reversed(self.fvgs) if z.alive(i)]

    def events_df(self) -> pd.DataFrame:
        df = pd.DataFrame([e.__dict__ for e in self.events])
        if self.index is not None and len(df):
            df.insert(0, "time", self.index[df["i"].to_numpy()])
        return df


class _Pivot:
    __slots__ = ("level", "last", "crossed", "i")

    def __init__(self):
        self.level = np.nan
        self.last = np.nan
        self.crossed = False
        self.i = -1


def _atr_rma(h, l, c, length: int = 200) -> np.ndarray:
    """ta.atr(length) Pine: RMA dari true range, nilai pertama = SMA `length` TR pertama."""
    n = len(c)
    tr = np.empty(n)
    tr[0] = h[0] - l[0]
    if n > 1:
        pc = c[:-1]
        tr[1:] = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - pc), np.abs(l[1:] - pc)))
    out = np.full(n, np.nan)
    if n < length:
        return out
    out[length - 1] = tr[:length].mean()
    a = 1.0 / length
    for i in range(length, n):
        out[i] = a * tr[i] + (1 - a) * out[i - 1]
    return out


def _legs(h, l, size: int) -> np.ndarray:
    """leg(size): 0 = bearish leg (pivot high baru), 1 = bullish leg (pivot low baru); var awal 0."""
    n = len(h)
    leg = np.zeros(n, dtype=np.int8)
    if n <= size:
        return leg
    win_h = np.lib.stride_tricks.sliding_window_view(h, size).max(axis=1)  # win_h[k] = max h[k..k+size-1]
    win_l = np.lib.stride_tricks.sliding_window_view(l, size).min(axis=1)
    i = np.arange(size, n)
    new_hi = h[i - size] > win_h[i - size + 1]     # ta.highest(size) di bar i = max h[i-size+1..i]
    new_lo = l[i - size] < win_l[i - size + 1]
    state = 0
    nh = np.zeros(n, bool); nl = np.zeros(n, bool)
    nh[size:] = new_hi; nl[size:] = new_lo
    for k in range(n):
        if nh[k]:
            state = 0
        elif nl[k]:
            state = 1
        leg[k] = state
    return leg


def _first_after(arr: np.ndarray, start: int, test) -> int | None:
    """Indeks pertama ≥ start di mana test(arr[...]) True (dicari bertahap supaya cepat)."""
    n = len(arr)
    step = 512
    s = start
    while s < n:
        e = min(n, s + step)
        hit = np.flatnonzero(test(arr[s:e]))
        if hit.size:
            return s + int(hit[0])
        s = e
        step *= 4
    return None


def compute(df: pd.DataFrame, swing_len: int = 50, internal_len: int = 5, eq_len: int = 3,
            eq_threshold: float = 0.1, ob_filter: str = "atr", ob_mitigation: str = "highlow",
            fvg_auto_threshold: bool = True, confluence_filter: bool = False,
            max_obs: int = 100) -> SmcResult:
    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    n = len(c)
    res = SmcResult(n=n, index=df.index if not isinstance(df.index, pd.RangeIndex) else None)

    atr = _atr_rma(h, l, c, 200)
    if ob_filter == "atr":
        vol = atr
    else:  # cumulative mean range: ta.cum(ta.tr)/bar_index
        tr = np.maximum(h - l, np.abs(h - np.r_[np.nan, c[:-1]]))
        tr = np.where(np.isnan(tr), h - l, np.maximum(tr, np.abs(l - np.r_[np.nan, c[:-1]])))
        with np.errstate(divide="ignore", invalid="ignore"):
            vol = np.cumsum(tr) / np.arange(n)
    with np.errstate(invalid="ignore"):
        hv = (h - l) >= 2 * vol          # NaN → False, sama seperti Pine
    ph = np.where(hv, l, h)              # parsedHigh
    pl = np.where(hv, h, l)              # parsedLow

    leg_sw = _legs(h, l, swing_len)
    leg_in = _legs(h, l, internal_len)
    leg_eq = _legs(h, l, eq_len)

    sw_hi, sw_lo, in_hi, in_lo, eq_hi, eq_lo = (_Pivot() for _ in range(6))
    sw_trend = in_trend = 0
    res.internal_trend = np.zeros(n, np.int8)
    res.swing_trend = np.zeros(n, np.int8)
    t_top = t_bot = np.nan
    res.trail_top = np.full(n, np.nan)
    res.trail_bottom = np.full(n, np.nan)

    # riwayat level untuk ta.crossover/crossunder (nilai argumen di panggilan bar sebelumnya)
    prev_lvl = {"in_hi": np.nan, "in_lo": np.nan, "sw_hi": np.nan, "sw_lo": np.nan}

    bear_src = c if ob_mitigation == "close" else h
    bull_src = c if ob_mitigation == "close" else l
    live_obs: dict[str, list[Zone]] = {"internal": [], "swing": []}   # terbaru di depan (unshift)

    # FVG threshold kumulatif
    cum_delta = 0.0

    def set_pivot(p: _Pivot, level: float, pi: int):
        p.last = p.level
        p.level = level
        p.crossed = False
        p.i = pi

    def store_ob(p: _Pivot, scope: str, bias: int, i: int):
        a, b = p.i, i
        if b <= a:
            return
        if bias == BEARISH:
            k = a + int(np.argmax(ph[a:b]))
        else:
            k = a + int(np.argmin(pl[a:b]))
        z = Zone(created=i, scope=scope, bias=bias, top=float(ph[k]), bottom=float(pl[k]), src=k)
        if bias == BEARISH:
            z.dead = _first_after(bear_src, i, lambda x, lv=z.top: x > lv)
        else:
            z.dead = _first_after(bull_src, i, lambda x, lv=z.bottom: x < lv)
        lst = live_obs[scope]
        lst[:] = [q for q in lst if q.dead is None or q.dead >= i]   # yang terhapus sebelum bar ini
        if len(lst) >= max_obs:                                     # orderBlocks.pop() = buang tertua
            old = lst.pop()
            if old.dead is None or old.dead > i:
                old.dead = i
        lst.insert(0, z)
        res.obs.append(z)

    def structure(i: int, internal: bool):
        nonlocal sw_trend, in_trend
        bull_bar = bear_bar = True
        if confluence_filter:
            bull_bar = h[i] - max(c[i], o[i]) > min(c[i], o[i] - l[i])
            bear_bar = h[i] - max(c[i], o[i]) < min(c[i], o[i] - l[i])
        scope = "internal" if internal else "swing"

        # --- bullish break ---
        p = in_hi if internal else sw_hi
        key = "in_hi" if internal else "sw_hi"
        lvl, plv = p.level, prev_lvl[key]
        prev_lvl[key] = lvl
        extra = ((not np.isnan(in_hi.level)) and (not np.isnan(sw_hi.level)) and in_hi.level != sw_hi.level
                 and bull_bar) if internal else True
        cross = (i > 0 and not np.isnan(lvl) and not np.isnan(plv) and c[i] > lvl and c[i - 1] <= plv)
        if cross and not p.crossed and extra:
            trend = in_trend if internal else sw_trend
            res.events.append(Event(i, scope, "CHoCH" if trend == BEARISH else "BOS", BULLISH, float(lvl), p.i))
            p.crossed = True
            if internal:
                in_trend = BULLISH
            else:
                sw_trend = BULLISH
            store_ob(p, scope, BULLISH, i)

        # --- bearish break ---
        p = in_lo if internal else sw_lo
        key = "in_lo" if internal else "sw_lo"
        lvl, plv = p.level, prev_lvl[key]
        prev_lvl[key] = lvl
        extra = ((not np.isnan(in_lo.level)) and (not np.isnan(sw_lo.level)) and in_lo.level != sw_lo.level
                 and bear_bar) if internal else True
        cross = (i > 0 and not np.isnan(lvl) and not np.isnan(plv) and c[i] < lvl and c[i - 1] >= plv)
        if cross and not p.crossed and extra:
            trend = in_trend if internal else sw_trend
            res.events.append(Event(i, scope, "CHoCH" if trend == BULLISH else "BOS", BEARISH, float(lvl), p.i))
            p.crossed = True
            if internal:
                in_trend = BEARISH
            else:
                sw_trend = BEARISH
            store_ob(p, scope, BEARISH, i)

    for i in range(n):
        # updateTrailingExtremes (math.max/min dengan na → na)
        t_top = max(h[i], t_top) if not np.isnan(t_top) else np.nan
        t_bot = min(l[i], t_bot) if not np.isnan(t_bot) else np.nan

        # getCurrentStructure: swing, internal, equal
        for size, leg, hi, lo, kind in ((swing_len, leg_sw, sw_hi, sw_lo, "sw"),
                                        (internal_len, leg_in, in_hi, in_lo, "in"),
                                        (eq_len, leg_eq, eq_hi, eq_lo, "eq")):
            if i == 0 or leg[i] == leg[i - 1]:
                continue
            k = i - size
            if leg[i] - leg[i - 1] == 1:        # pivot low
                if kind == "eq" and not np.isnan(lo.level) and not np.isnan(atr[i]) \
                        and abs(lo.level - l[k]) < eq_threshold * atr[i]:
                    res.eq.append((i, "EQL", float(l[k]), lo.i))
                set_pivot(lo, float(l[k]), k)
                if kind == "sw":
                    t_bot = float(l[k])
            else:                               # pivot high
                if kind == "eq" and not np.isnan(hi.level) and not np.isnan(atr[i]) \
                        and abs(hi.level - h[k]) < eq_threshold * atr[i]:
                    res.eq.append((i, "EQH", float(h[k]), hi.i))
                set_pivot(hi, float(h[k]), k)
                if kind == "sw":
                    t_top = float(h[k])

        structure(i, internal=True)
        structure(i, internal=False)

        # FVG (deleteFairValueGaps di Pine jalan sebelum deteksi; dead dihitung maju dari bar berikutnya)
        if i >= 2:
            d = (c[i - 1] - o[i - 1]) / (o[i - 1] * 100)
            cum_delta += abs(d)
            thr = (cum_delta / i * 2) if fvg_auto_threshold else 0.0
            if l[i] > h[i - 2] and c[i - 1] > h[i - 2] and d > thr:
                z = Zone(created=i, scope="fvg", bias=BULLISH, top=float(l[i]), bottom=float(h[i - 2]), src=i - 1)
                z.dead = _first_after(l, i + 1, lambda x, lv=z.bottom: x < lv)
                res.fvgs.append(z)
            if h[i] < l[i - 2] and c[i - 1] < l[i - 2] and -d > thr:
                z = Zone(created=i, scope="fvg", bias=BEARISH, top=float(l[i - 2]), bottom=float(h[i]), src=i - 1)
                z.dead = _first_after(h, i + 1, lambda x, lv=z.bottom: x > lv)   # perilaku asli Pine
                res.fvgs.append(z)

        res.internal_trend[i] = in_trend
        res.swing_trend[i] = sw_trend
        res.trail_top[i] = t_top
        res.trail_bottom[i] = t_bot

    return res
