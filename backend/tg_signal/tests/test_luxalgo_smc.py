import numpy as np
import pandas as pd

from tg_signal.detectors import luxalgo_smc as lux


def _path(points: list[float], step: float = 0.5, wick: float = 0.2) -> pd.DataFrame:
    """Harga bergerak linear antar titik, 1 bar per `step`; candle kecil di sekitar close."""
    closes = [points[0]]
    for a, b in zip(points, points[1:]):
        k = max(1, int(round(abs(b - a) / step)))
        closes += list(np.linspace(a, b, k + 1)[1:])
    c = np.array(closes)
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) + wick
    l = np.minimum(o, c) - wick
    idx = pd.date_range("2026-01-01", periods=len(c), freq="5min", tz="UTC")
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c}, index=idx)


def test_bos_then_choch_internal():
    # naik → turun tembus low (BOS bearish, trend awal 0) → lower high → naik tembus lower high (CHoCH bullish)
    df = _path([100, 110, 104, 108, 98, 103, 96, 112])
    r = lux.compute(df, swing_len=40, internal_len=3)
    ev = [(e.kind, e.dir) for e in r.events if e.scope == "internal"]
    assert ("CHoCH", lux.BULLISH) in ev
    first_bull_choch = next(e for e in r.events if e.scope == "internal" and e.kind == "CHoCH" and e.dir == 1)
    # sebelum CHoCH bullish, trend internal bearish
    assert r.internal_trend[first_bull_choch.i - 1] == lux.BEARISH
    assert r.internal_trend[first_bull_choch.i] == lux.BULLISH
    # close bar break di atas level, close sebelumnya tidak
    assert df.close.iloc[first_bull_choch.i] > first_bull_choch.level


def test_bullish_ob_is_lowest_candle_between_pivot_and_break():
    df = _path([100, 110, 104, 108, 98, 103, 96, 112])
    r = lux.compute(df, swing_len=40, internal_len=3)
    e = next(e for e in r.events if e.scope == "internal" and e.dir == 1 and e.kind == "CHoCH")
    ob = next(z for z in r.obs if z.created == e.i and z.bias == lux.BULLISH and z.scope == "internal")
    seg = df.low.iloc[e.pivot_i:e.i]
    assert ob.src == e.pivot_i + int(np.argmin(seg.to_numpy()))
    assert ob.bottom == seg.min()


def test_ob_mitigated_when_low_breaks():
    df = _path([100, 110, 104, 108, 98, 103, 96, 112, 90])
    r = lux.compute(df, swing_len=40, internal_len=3)
    ob = next(z for z in r.obs if z.bias == lux.BULLISH and z.scope == "internal")
    assert ob.dead is not None
    assert df.low.iloc[ob.dead] < ob.bottom
    assert (df.low.iloc[ob.created:ob.dead] >= ob.bottom).all()
    assert not ob.alive(ob.dead) and ob.alive(ob.dead - 1)


def test_bullish_fvg_and_fill():
    o = [10, 10.2, 10.4, 12.5, 12.8, 12.6, 9.0]
    c = [10.2, 10.4, 12.5, 12.8, 12.6, 12.4, 8.8]
    h = [10.3, 10.5, 12.6, 13.0, 12.9, 12.7, 9.1]
    l = [9.9, 10.1, 10.3, 12.3, 12.5, 12.3, 8.7]
    df = pd.DataFrame({"open": o, "high": h, "low": l, "close": c})
    r = lux.compute(df, fvg_auto_threshold=False)
    bull = [z for z in r.fvgs if z.bias == lux.BULLISH]
    assert bull, "FVG bullish tidak terdeteksi"
    z = bull[0]
    assert z.created == 3 and z.bottom == 10.5 and z.top == 12.3
    assert z.dead == 6                         # low 8.7 < tepi bawah 10.5


def test_atr_matches_pine_rma_seed():
    rng = np.random.default_rng(1)
    c = 100 + rng.normal(0, 1, 400).cumsum()
    h, l = c + 1, c - 1
    atr = lux._atr_rma(h, l, c, 200)
    assert np.isnan(atr[198]) and not np.isnan(atr[199])
    tr = np.r_[h[0] - l[0], np.maximum(h[1:] - l[1:], np.maximum(abs(h[1:] - c[:-1]), abs(l[1:] - c[:-1])))]
    assert np.isclose(atr[199], tr[:200].mean())
    assert np.isclose(atr[200], (atr[199] * 199 + tr[200]) / 200)
