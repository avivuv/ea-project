"""
Brief trading manual (docs/manual/TRADING_PLAN.md §7): snapshot analisa untuk sesi Asia/London/NY.

HANYA MEMBACA data MT5 (terminal demo) — tidak pernah membuka/mengubah order.
Dijalankan Windows Task Scheduler (task "EA Manual Brief", Sen–Jum 06:00 / 13:30 / 21:00 WIB):

    python -m tg_signal.manual_brief            # tulis data/briefs/brief_YYYYMMDD_HHMM.md + cetak
    python -m tg_signal.manual_brief --notify   # + notifikasi Windows
"""
from __future__ import annotations

import argparse
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import MetaTrader5 as mt5
import numpy as np
import pandas as pd

from tg_signal import settings
from tg_signal.detectors import luxalgo_smc as lux
from tg_signal.detectors.news_calendar import high_impact_times

SYM = "XAUUSD"
WIB = timedelta(hours=7)
SLOPE_MIN = 0.1          # EMA50 H1 harus bergerak > 0.1 × ATR14 dalam 3 bar (filter SMC Top-Down)
NEWS_MIN = 60            # tidak entry ±60 menit dari news HIGH USD
MAX_LOSS_DAY = 2
MANUAL_MAGICS = (0, settings.MANUAL_MAGIC)
BRIEF_DIR = settings.DATA_DIR / "briefs"
EA_NAMES = {990022: "SMC Top-Down", 990055: "SMC LuxAlgo", 990044: "OB CHoCH M3", 990033: "ORB XAU",
            990034: "ORB ETH", 990011: "TG"}
# jendela entry (jam WIB, [mulai, selesai)) — TRADING_PLAN §1
WINDOWS = [("Asia", 6 * 60, 12 * 60), ("London", 14 * 60, 19 * 60 + 30), ("NY", 21 * 60, 24 * 60)]


@dataclass
class Brief:
    now_wib: datetime
    bias: int = 0
    lines: list[str] = field(default_factory=list)
    stop: list[str] = field(default_factory=list)     # alasan TIDAK TRADING
    warn: list[str] = field(default_factory=list)

    def add(self, s: str = "") -> None:
        self.lines.append(s)


def rates(tf, n: int) -> pd.DataFrame:
    """Bar yang sudah close (bar berjalan dibuang), index UTC."""
    r = mt5.copy_rates_from_pos(SYM, tf, 1, n)
    if r is None or len(r) == 0:
        raise RuntimeError(f"data {tf} kosong: {mt5.last_error()}")
    d = pd.DataFrame(r)
    d.index = pd.to_datetime(d["time"], unit="s", utc=True)
    return d[["open", "high", "low", "close"]]


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def wib(ts) -> str:
    return (pd.Timestamp(ts) + WIB).strftime("%d/%m %H:%M")


def h1_bias(h1: pd.DataFrame) -> tuple[int, dict]:
    e50, e200 = ema(h1.close, 50), ema(h1.close, 200)
    atr = (h1.high - h1.low).rolling(14).mean()
    slope = (e50.diff(3) / atr).iloc[-1]
    c = h1.close.iloc[-1]
    b = 1 if (c > e50.iloc[-1] and slope > SLOPE_MIN) else -1 if (c < e50.iloc[-1] and slope < -SLOPE_MIN) else 0
    return b, {"close": c, "e50": e50.iloc[-1], "e200": e200.iloc[-1], "slope": slope, "atr": atr.iloc[-1]}


def trend_word(x: int) -> str:
    return {1: "bullish", -1: "bearish"}.get(int(x), "netral")


def structure(df: pd.DataFrame, name: str, b: Brief, n_ev: int = 4) -> lux.SmcResult:
    r = lux.compute(df)
    i = len(df) - 1
    e50, e200 = ema(df.close, 50).iloc[-1], ema(df.close, 200).iloc[-1]
    b.add(f"- **{name}**: close {df.close.iloc[-1]:.2f} · EMA50 {e50:.2f} {'>' if e50 > e200 else '<'} EMA200 {e200:.2f} · "
          f"LuxAlgo internal **{trend_word(r.internal_trend[i])}**, swing {trend_word(r.swing_trend[i])}")
    for ev in r.events[-n_ev:]:
        b.add(f"    - {wib(df.index[ev.i])} {ev.scope} {ev.kind} {'↑' if ev.dir == lux.BULLISH else '↓'} {ev.level:.2f}")
    return r


def zones(df: pd.DataFrame, r: lux.SmcResult, scope: str, price: float, want: int) -> list[tuple]:
    """Zona OB/FVG searah `want` (+1 BUY = di bawah harga, -1 SELL = di atas harga), terdekat dulu."""
    i = len(df) - 1
    out = []
    items = [("OB " + scope, z) for z in r.active_obs(i, scope, 20)]
    if scope == "internal":
        items += [("FVG", z) for z in r.active_fvgs(i)]
    for kind, z in items:
        if z.bias != want:
            continue
        lo, hi = min(z.top, z.bottom), max(z.top, z.bottom)
        if (want == 1 and lo >= price) or (want == -1 and hi <= price):
            continue
        dist = price - hi if want == 1 else lo - price
        out.append((max(dist, 0.0), kind, lo, hi, df.index[z.created]))
    return sorted(out)[:3]


def manual_losses(now_utc: datetime) -> tuple[int, float, int]:
    """(jumlah setup loss, P/L USD, jumlah setup tutup) manual hari ini (WIB). Posisi yang dibuka bersamaan
    (arah sama, ≤5 menit) dihitung satu setup — mis. TP1+TP2 Entry Manual."""
    day0 = (now_utc + WIB).replace(hour=0, minute=0, second=0, microsecond=0) - WIB
    deals = mt5.history_deals_get(day0 - timedelta(days=2), now_utc + timedelta(days=1)) or []
    opened = {d.position_id: d for d in deals if d.entry == mt5.DEAL_ENTRY_IN}
    setups: dict = {}
    for d in deals:
        if d.entry != mt5.DEAL_ENTRY_OUT or d.magic not in MANUAL_MAGICS and opened.get(d.position_id, d).magic not in MANUAL_MAGICS:
            continue
        if datetime.fromtimestamp(d.time, timezone.utc) < day0:
            continue
        o = opened.get(d.position_id)
        key = (o.type, o.time // 300) if o else (d.position_id,)
        setups[key] = setups.get(key, 0.0) + d.profit + d.commission + d.swap
    pl = sum(setups.values())
    return sum(1 for v in setups.values() if v < 0), pl, len(setups)


def session_now(now_wib: datetime) -> str:
    m = now_wib.hour * 60 + now_wib.minute
    for name, a, z in WINDOWS:
        if a <= m < z:
            return f"jendela entry {name}"
    if 12 * 60 <= m < 14 * 60:
        return "pra-London (DILARANG ENTRY 12:00–13:59)"
    return "di luar jendela entry"


def build(now_utc: datetime, detail: bool = False) -> Brief:
    now_wib = (now_utc + WIB).replace(tzinfo=None)
    b = Brief(now_wib)
    tick = mt5.symbol_info_tick(SYM)
    price = tick.bid
    age_min = (now_utc - datetime.fromtimestamp(tick.time, timezone.utc)).total_seconds() / 60
    b.add(f"# Brief manual XAUUSD — {now_wib:%a %d %b %Y %H:%M} WIB")
    b.add()
    b.add(f"Harga **{price:.2f}** · {session_now(now_wib)} · aturan: docs/manual/TRADING_PLAN.md")
    if age_min > 30:
        b.stop.append(f"pasar tutup / tick terakhir {age_min:.0f} menit lalu")

    # ── bias H1 ──
    h1 = rates(mt5.TIMEFRAME_H1, 3000)
    bias, hb = h1_bias(h1)
    b.bias = bias
    b.add()
    b.add("## 1. Bias H1 (filter boleh/tidak trading)")
    b.add(f"- close H1 {hb['close']:.2f} · EMA50 {hb['e50']:.2f} · EMA200 {hb['e200']:.2f} · "
          f"slope EMA50 3 bar = **{hb['slope']:+.2f} × ATR** (syarat |slope| > {SLOPE_MIN}) · ATR14 {hb['atr']:.2f}")
    b.add(f"- Bias: **{ {1: 'BUY', -1: 'SELL', 0: 'FLAT'}[bias] }**")
    if bias == 0:
        b.stop.append(f"bias H1 FLAT (slope {hb['slope']:+.2f} × ATR, harga di sekitar EMA50) — chop, tunggu brief berikutnya")
    r_h1 = lux.compute(h1)
    b.add(f"- LuxAlgo H1: internal {trend_word(r_h1.internal_trend[-1])}, swing {trend_word(r_h1.swing_trend[-1])}")

    # ── struktur M15 & M3 ──
    m15 = rates(mt5.TIMEFRAME_M15, 3000)
    m3 = rates(mt5.TIMEFRAME_M3, 3000)
    b.add()
    b.add("## 2. Struktur (LuxAlgo)")
    r15 = structure(m15, "M15", b)
    structure(m3, "M3", b, 3)
    if bias != 0:
        e50, e200 = ema(m15.close, 50).iloc[-1], ema(m15.close, 200).iloc[-1]
        m15_ok = (np.sign(e50 - e200) == bias) or (r15.internal_trend[-1] == bias)
        if not m15_ok:
            b.warn.append("M15 belum mendukung bias (EMA50/200 dan tren internal LuxAlgo M15 berlawanan) — tunggu CHoCH M15")

    # ── zona ──
    b.add()
    b.add("## 3. Zona searah bias (kandidat — tulis rencana sebelum disentuh)")
    dirs = [bias] if bias != 0 else [1, -1]
    for want in dirs:
        zs = zones(m15, r15, "internal", price, want) + [
            (d, "H1 " + k, lo, hi, t) for d, k, lo, hi, t in zones(h1, r_h1, "swing", price, want)]
        b.add(f"- {'BUY (di bawah harga)' if want == 1 else 'SELL (di atas harga)'}:" + ("" if zs else " tidak ada zona aktif"))
        for d, kind, lo, hi, t in sorted(zs)[:4]:
            tf = "" if kind.startswith("H1") else "M15 "
            b.add(f"    - {tf}{kind} **{lo:.2f}–{hi:.2f}** ({'harga di dalam zona' if d == 0 else f'jarak {d:.1f}'}, "
                  f"terbentuk {wib(t)})")
    opp = [z for z in zones(m15, r15, "internal", price, -bias) if z[0] > 0][:1] if bias else []
    for d, kind, lo, hi, _ in opp:
        b.add(f"- Kandidat TP1 (zona lawan terdekat): {kind} {lo:.2f}–{hi:.2f}")

    # ── range sesi ──
    b.add()
    b.add("## 4. Range")
    day0 = pd.Timestamp(now_wib.replace(hour=0, minute=0, second=0, microsecond=0)) - WIB
    m15w = m15[m15.index >= day0.tz_localize("UTC")]
    asia = m15w[(m15w.index + WIB).hour < 14]
    if len(asia):
        b.add(f"- Asia hari ini (00:00–13:59): high {asia.high.max():.2f} · low {asia.low.min():.2f}")
    if len(m15w):
        b.add(f"- Hari ini: high {m15w.high.max():.2f} · low {m15w.low.min():.2f}")
    prev = h1[(h1.index >= day0.tz_localize("UTC") - pd.Timedelta(days=1)) & (h1.index < day0.tz_localize("UTC"))]
    if len(prev):
        b.add(f"- Kemarin: high {prev.high.max():.2f} · low {prev.low.min():.2f} · close {prev.close.iloc[-1]:.2f}")

    # ── news ──
    b.add()
    b.add("## 5. News HIGH USD (larangan entry ±60 menit)")
    events = [e for e in high_impact_times() if 0 <= (e + WIB).date().toordinal() - now_wib.date().toordinal() <= 1]
    if not events:
        b.add("- tidak ada hari ini/besok (atau kalender gagal diambil — cek manual)")
    for e in events:
        a, z = e + WIB - timedelta(minutes=NEWS_MIN), e + WIB + timedelta(minutes=NEWS_MIN)
        b.add(f"- {e + WIB:%a %d/%m %H:%M} WIB → tanpa entry {a:%H:%M}–{z:%H:%M}")
        mins = (e - now_utc).total_seconds() / 60
        if -NEWS_MIN <= mins <= NEWS_MIN:
            b.stop.append(f"dalam jendela news {e + WIB:%H:%M} WIB")
        elif 0 < mins <= 4 * 60:
            b.warn.append(f"news HIGH {e + WIB:%H:%M} WIB dalam {mins / 60:.1f} jam — posisi TP1 belum kena ditutup 15 menit sebelumnya")

    # ── batas harian & EA ──
    losses, pl, n_setup = manual_losses(now_utc)
    b.add()
    b.add("## 6. Manual hari ini & posisi EA")
    b.add(f"- Manual (magic 0 + {settings.MANUAL_MAGIC}): {n_setup} setup tutup, **{losses} loss**, P/L {pl:+.2f} USD "
          f"(batas {MAX_LOSS_DAY} loss)")
    if losses >= MAX_LOSS_DAY:
        b.stop.append(f"sudah {losses} loss manual hari ini (batas {MAX_LOSS_DAY})")
    poss = mt5.positions_get() or []
    ords = mt5.orders_get() or []
    if not poss and not ords:
        b.add("- Tidak ada posisi/pending terbuka")
    for p in poss:
        who = EA_NAMES.get(p.magic, "MANUAL" if p.magic in MANUAL_MAGICS else f"magic {p.magic}")
        d = "BUY" if p.type == mt5.POSITION_TYPE_BUY else "SELL"
        b.add(f"- posisi {who} {p.symbol} {d} {p.volume} @ {p.price_open:.2f} SL {p.sl:.2f} TP {p.tp:.2f} ({p.profit:+.2f})")
    for o in ords:
        who = EA_NAMES.get(o.magic, "MANUAL" if o.magic in MANUAL_MAGICS else f"magic {o.magic}")
        b.add(f"- pending {who} {o.symbol} type {o.type} @ {o.price_open:.2f}")

    if detail:
        b.add()
        b.add("## 7. Detail (untuk menyusun rencana)")
        d1 = rates(mt5.TIMEFRAME_D1, 4)
        for t, row in d1.iterrows():
            b.add(f"- D1 {wib(t)}: O {row.open:.2f} H {row.high:.2f} L {row.low:.2f} C {row.close:.2f}")
        for ev in r_h1.events[-5:]:
            b.add(f"- H1 {wib(h1.index[ev.i])} {ev.scope} {ev.kind} {'↑' if ev.dir == lux.BULLISH else '↓'} {ev.level:.2f}")
        b.add(f"- H1 strong/weak high {r_h1.trail_top[-1]:.2f} · low {r_h1.trail_bottom[-1]:.2f}")
        r3 = lux.compute(m3)
        i3 = len(m3) - 1
        for z in r3.active_obs(i3, "internal", 6):
            b.add(f"- M3 OB {'bull' if z.bias == 1 else 'bear'} {min(z.top, z.bottom):.2f}–{max(z.top, z.bottom):.2f} ({wib(m3.index[z.created])})")
        for z in r3.active_fvgs(i3)[:4]:
            b.add(f"- M3 FVG {'bull' if z.bias == 1 else 'bear'} {min(z.top, z.bottom):.2f}–{max(z.top, z.bottom):.2f} ({wib(m3.index[z.created])})")
        for z in r_h1.active_obs(len(h1) - 1, "internal", 4):
            b.add(f"- H1 OB internal {'bull' if z.bias == 1 else 'bear'} {min(z.top, z.bottom):.2f}–{max(z.top, z.bottom):.2f} ({wib(h1.index[z.created])})")
        last = m15.tail(8)
        b.add("- M15 8 bar terakhir (WIB, O/H/L/C): " + "; ".join(
            f"{(t + WIB):%H:%M} {r.open:.1f}/{r.high:.1f}/{r.low:.1f}/{r.close:.1f}" for t, r in last.iterrows()))

    # ── keputusan ──
    sess = session_now(now_wib)
    if sess.startswith("pra-London"):
        b.warn.append("sekarang 12:00–13:59: dilarang entry, analisa untuk London")
    b.lines[3:3] = [""] + decision(b, bias)
    return b


def decision(b: Brief, bias: int) -> list[str]:
    if b.stop:
        out = ["## ⛔ TIDAK TRADING"] + [f"- {s}" for s in b.stop]
    else:
        out = [f"## ✅ BOLEH TRADING — hanya {'BUY' if bias == 1 else 'SELL'}",
               "- Tulis rencana (zona, SL, TP1/TP2, invalidasi) dulu; entry hanya setelah CHoCH/BOS internal M3 di zona."]
    out += [f"- ⚠ {w}" for w in b.warn]
    return out


def notify(title: str, body: str) -> None:
    """Toast Windows via PowerShell (tanpa modul tambahan)."""
    esc = lambda s: s.replace("'", "''").replace("&", "dan").replace("<", "").replace(">", "")
    ps = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
        "$t=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        f"$x=$t.GetElementsByTagName('text');$x.Item(0).AppendChild($t.CreateTextNode('{esc(title)}'))>$null;"
        f"$x.Item(1).AppendChild($t.CreateTextNode('{esc(body)}'))>$null;"
        "$id='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($t))"
    )
    subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)


def main() -> None:
    ap = argparse.ArgumentParser(description="Brief trading manual XAUUSD (hanya baca, tanpa order)")
    ap.add_argument("--notify", action="store_true", help="tampilkan notifikasi Windows")
    ap.add_argument("--detail", action="store_true", help="tambah detail D1/H1/M3 untuk menyusun rencana")
    a = ap.parse_args()
    if not mt5.initialize(path=settings.MT5_TERMINAL_PATH):
        raise SystemExit(f"MT5 gagal: {mt5.last_error()}")
    try:
        acc = mt5.account_info()
        if acc is None or acc.trade_mode != 0:
            raise SystemExit("terminal bukan akun demo — brief dibatalkan")
        now_utc = datetime.now(timezone.utc)
        b = build(now_utc, a.detail)
    finally:
        mt5.shutdown()
    text = "\n".join(b.lines) + "\n"
    BRIEF_DIR.mkdir(parents=True, exist_ok=True)
    path = BRIEF_DIR / f"brief_{b.now_wib:%Y%m%d_%H%M}.md"
    path.write_text(text, encoding="utf-8")
    print(text)
    print(f"→ {path}")
    if a.notify:
        head = "TIDAK TRADING" if b.stop else "BOLEH TRADING"
        why = (b.stop or b.warn or ["lihat brief"])[0]
        notify(f"Brief XAU {b.now_wib:%H:%M} — {head}", f"{why[:120]} · data/briefs/{path.name}")


if __name__ == "__main__":
    main()
