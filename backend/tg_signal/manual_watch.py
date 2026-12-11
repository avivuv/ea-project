"""
Watcher Entry Manual (magic settings.MANUAL_MAGIC, AKUN DEMO SAJA) — eksekusi rencana analisa sesi
(docs/manual/TRADING_PLAN.md). Aturan plan dicek DI KODE sebelum watcher dipasang dan sebelum order:
akun demo, jendela entry, bias H1 searah, batas 2 loss/hari, news ±60 menit, risiko 3–18, TP2 ≥ 1.5R,
lot 0.01 (TP1) + 0.02 (TP2), satu watcher aktif.

Alur: harga menyentuh zona (`near` = tepi yang disentuh duluan, `far` = tepi dalam) → tunggu CHoCH/BOS
internal LuxAlgo M3 searah → order market 2 posisi. BE runner setelah TP1. Batal sebelum trigger bila harga
menyentuh SL atau M15 close melewati `m15x`. Exit dini bila H1 close melewati `h1x`. Posisi yang TP1-nya
belum kena ditutup 15 menit sebelum news HIGH USD. Sisa posisi ditutup Sabtu 02:45 WIB.

    python -m tg_signal.manual_watch start --dir SELL --near 3675 --far 3690 --sl 3693 --tp1 3641 --tp2 3610 \\
        --start 06:00 --until 11:59 --reason "..."        # validasi + jalankan di background
    python -m tg_signal.manual_watch check ...           # validasi saja (tanpa memasang)
    python -m tg_signal.manual_watch status              # watcher aktif + 15 baris log terakhir
    python -m tg_signal.manual_watch stop --why "..."    # hentikan watcher (posisi terbuka TIDAK ditutup)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import MetaTrader5 as mt5
import pandas as pd

from tg_signal import manual_brief as mb
from tg_signal import manual_journal as mjn
from tg_signal import settings
from tg_signal.detectors.luxalgo_smc import BEARISH, BULLISH, compute
from tg_signal.detectors.news_calendar import high_impact_times

SYM = "XAUUSD"
MAGIC = settings.MANUAL_MAGIC
LOTS = (0.01, 0.02)
RISK_MIN, RISK_MAX = 3.0, 18.0
MIN_RR_TP2 = 1.5
NEWS_MIN = 60                 # tanpa entry ±60 menit news HIGH USD
NEWS_CLOSE_MIN = 15           # posisi TP1 belum kena ditutup 15 menit sebelum news
WIB = timedelta(hours=7)
STATE = settings.DATA_DIR / "manual_watch.json"
OUT = settings.DATA_DIR / "manual_watch.out"
BACKEND = settings.DATA_DIR.parent.parent
PYW = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")


def log(msg: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def connect() -> None:
    if not mt5.initialize(path=settings.MT5_TERMINAL_PATH):
        raise SystemExit(f"MT5 gagal: {mt5.last_error()}")
    a = mt5.account_info()
    if a is None or a.trade_mode != 0 or "Trial" not in a.server:
        raise SystemExit(f"BUKAN akun demo ({None if a is None else a.server}) — berhenti")


def hhmm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def pid_alive(pid: int) -> bool:
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return str(pid) in r.stdout


def adhoc_watchers() -> list[str]:
    """PID watcher ad-hoc (skrip zone_watch*.py di luar repo) yang masih jalan."""
    return subprocess.run(["powershell", "-NoProfile", "-Command",
                           "(Get-CimInstance Win32_Process -Filter \"Name like 'python%'\" | "
                           "Where-Object { $_.CommandLine -match 'zone_watch' }).ProcessId"],
                          capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.split()


def active() -> dict | None:
    if not STATE.exists():
        return None
    st = json.loads(STATE.read_text(encoding="utf-8"))
    return st if st.get("pid") and pid_alive(st["pid"]) else None


# ── validasi rencana (aturan TRADING_PLAN di kode) ──
def validate(a) -> list[str]:
    err = []
    s = 1 if a.dir == "BUY" else -1
    if active():
        err.append(f"masih ada watcher aktif (pid {active()['pid']}) — maks satu setup berjalan")
    other = adhoc_watchers()
    if other:
        err.append(f"masih ada watcher ad-hoc zone_watch aktif (pid {', '.join(other)})")
    a0, a1 = hhmm(a.start), hhmm(a.until)
    win = next(((n, w0, w1) for n, w0, w1 in mb.WINDOWS if w0 <= a0 and a1 <= w1 and a0 < a1), None)
    if win is None:
        err.append(f"jam {a.start}–{a.until} tidak berada di dalam satu jendela entry {[(n, w0 // 60, w1 // 60) for n, w0, w1 in mb.WINDOWS]}")
    now_wib = datetime.now(timezone.utc) + WIB
    if now_wib.hour * 60 + now_wib.minute >= a1:
        err.append(f"batas {a.until} WIB sudah lewat")
    if now_wib.weekday() >= 5:
        err.append("akhir pekan — pasar tutup")
    # geometri zona
    if not (s * (a.near - a.far) >= 0 and s * (a.far - a.sl) > 0):
        err.append(f"geometri zona salah untuk {a.dir}: harus " + ("sl < far ≤ near" if s == 1 else "near ≤ far < sl"))
    if not (s * (a.tp1 - a.near) > 0 and s * (a.tp2 - a.tp1) >= 0):
        err.append("TP salah: " + ("near < tp1 ≤ tp2" if s == 1 else "tp2 ≤ tp1 < near"))
    risk = s * (a.near - a.sl)
    if not (RISK_MIN <= risk <= RISK_MAX):
        err.append(f"risiko di tepi zona {risk:.2f} di luar {RISK_MIN:.0f}–{RISK_MAX:.0f}")
    elif s * (a.tp2 - a.near) < MIN_RR_TP2 * risk:
        err.append(f"TP2 {s * (a.tp2 - a.near) / risk:.2f}R < {MIN_RR_TP2}R")
    # kondisi pasar (brief)
    b = mb.build(datetime.now(timezone.utc))
    if b.bias != s and a.tag != "DISKRESI":
        err.append(f"bias H1 {['SELL', 'FLAT', 'BUY'][b.bias + 1]} tidak searah {a.dir} (hanya boleh dengan --tag DISKRESI)")
    err += [f"brief: {x}" for x in b.stop if "jendela news" not in x]
    price = mt5.symbol_info_tick(SYM).bid
    if s * (price - a.sl) <= 0:
        err.append(f"harga {price:.2f} sudah melewati SL {a.sl}")
    if s * (a.tp1 - price) <= 0:
        err.append(f"harga {price:.2f} sudah melewati TP1 {a.tp1}")
    return err


# ── order ──
def filling():
    fm = mt5.symbol_info(SYM).filling_mode
    return mt5.ORDER_FILLING_FOK if fm & 1 else (mt5.ORDER_FILLING_IOC if fm & 2 else mt5.ORDER_FILLING_RETURN)


def market(s: int, lot: float, sl: float, tp: float, comment: str):
    assert lot in LOTS, f"lot {lot} tidak sesuai plan"
    connect()                                     # cek ulang akun demo tepat sebelum order
    tk = mt5.symbol_info_tick(SYM)
    req = {"action": mt5.TRADE_ACTION_DEAL, "symbol": SYM, "volume": lot,
           "type": mt5.ORDER_TYPE_BUY if s == 1 else mt5.ORDER_TYPE_SELL, "price": tk.ask if s == 1 else tk.bid,
           "sl": round(sl, 2), "tp": round(tp, 2), "deviation": 50, "magic": MAGIC, "comment": comment[:31],
           "type_time": mt5.ORDER_TIME_GTC, "type_filling": filling()}
    res = mt5.order_send(req)
    if res is None or res.retcode != mt5.TRADE_RETCODE_DONE:
        raise RuntimeError(f"order gagal: {None if res is None else (res.retcode, res.comment)}")
    return res.order, res.price


def pos(ticket):
    p = mt5.positions_get(ticket=ticket)
    return p[0] if p else None


def set_sl(ticket, sl) -> bool:
    p = pos(ticket)
    if not p:
        return False
    r = mt5.order_send({"action": mt5.TRADE_ACTION_SLTP, "symbol": SYM, "position": ticket, "sl": round(sl, 2),
                        "tp": p.tp, "magic": MAGIC})
    return r is not None and r.retcode == mt5.TRADE_RETCODE_DONE


def close(s: int, ticket, why: str):
    p = pos(ticket)
    if not p:
        return None
    tk = mt5.symbol_info_tick(SYM)
    return mt5.order_send({"action": mt5.TRADE_ACTION_DEAL, "symbol": SYM, "volume": p.volume,
                           "type": mt5.ORDER_TYPE_SELL if s == 1 else mt5.ORDER_TYPE_BUY, "position": ticket,
                           "price": tk.bid if s == 1 else tk.ask, "deviation": 50, "magic": MAGIC,
                           "comment": why[:31], "type_time": mt5.ORDER_TIME_GTC, "type_filling": filling()})


def deal_result(ticket):
    out = [d for d in (mt5.history_deals_get(position=ticket) or []) if d.entry == mt5.DEAL_ENTRY_OUT]
    if not out:
        return None
    d = out[-1]
    return d.price, d.profit + d.commission + d.swap, {mt5.DEAL_REASON_TP: "TP", mt5.DEAL_REASON_SL: "SL"}.get(d.reason, "manual")


def rates(tf, n):
    d = pd.DataFrame(mt5.copy_rates_from_pos(SYM, tf, 0, n))
    d["time"] = pd.to_datetime(d.time, unit="s", utc=True)
    return d.set_index("time")


def zone_txt(a) -> str:
    lo, hi = sorted((a.near, a.far))
    return f"{lo:.0f}–{hi:.0f}"


# ── loop watcher ──
def run(a) -> None:
    s = 1 if a.dir == "BUY" else -1
    D = a.dir
    connect()
    day = (datetime.now(timezone.utc) + WIB).date()
    t_start = datetime.combine(day, datetime.min.time()) + timedelta(minutes=hhmm(a.start)) - WIB
    t_until = datetime.combine(day, datetime.min.time()) + timedelta(minutes=hhmm(a.until)) - WIB
    t_start, t_until = t_start.replace(tzinfo=timezone.utc), t_until.replace(tzinfo=timezone.utc)
    news = high_impact_times()
    armed, ext, done_bar, trade, last_h1 = False, None, None, None, None
    log(f"watcher {D} zona {zone_txt(a)} SL {a.sl} TP {a.tp1}/{a.tp2} jendela {a.start}–{a.until} WIB")
    while True:
        try:
            if not mt5.terminal_info():
                connect()
            now = datetime.now(timezone.utc)
            if trade is None:
                if now >= t_until:
                    mjn.event(f"REVIEW batas waktu {a.until} WIB: zona {D} {zone_txt(a)} tanpa trigger tidak dipakai lagi")
                    log("batas waktu, berhenti")
                    return
                m3 = rates(mt5.TIMEFRAME_M3, 3001)
                closed = m3.iloc[:-1]
                bar_t = closed.index[-1]
                if bar_t == done_bar:
                    time.sleep(3)
                    continue
                done_bar = bar_t
                b = closed.iloc[-1]
                m15 = rates(mt5.TIMEFRAME_M15, 3).iloc[:-1]
                if s * (m15.close.iloc[-1] - a.m15x) < 0:
                    mjn.event(f"BATAL zona {D} {zone_txt(a)}: M15 {m15.index[-1] + WIB:%H:%M} WIB close "
                              f"{m15.close.iloc[-1]:.2f} melewati {a.m15x:.0f}")
                    log("M15 close melewati zona, berhenti")
                    return
                touch = b.low if s == 1 else b.high
                if not armed:
                    if s * (touch - a.near) <= 0:
                        armed, ext = True, touch
                        mjn.event(f"REVIEW zona {D} {zone_txt(a)} tersentuh ({'low' if s == 1 else 'high'} {touch:.2f}), "
                                  f"tunggu break {'bullish' if s == 1 else 'bearish'} internal LuxAlgo M3")
                        log(f"zona tersentuh {touch:.2f}")
                    else:
                        log(f"bar {bar_t + WIB:%H:%M} WIB {'low' if s == 1 else 'high'} {touch:.2f} close {b.close:.2f} — belum sampai zona")
                        continue
                else:
                    ext = min(ext, touch) if s == 1 else max(ext, touch)
                if s * (ext - a.sl) <= 0:
                    mjn.event(f"BATAL zona {D} {zone_txt(a)}: harga {ext:.2f} menyentuh SL rencana {a.sl:.0f} sebelum trigger")
                    log("rencana gugur, berhenti")
                    return
                r = compute(closed)
                want = BULLISH if s == 1 else BEARISH
                ev = [e for e in r.events if e.scope == "internal" and e.i == len(closed) - 1 and e.dir == want]
                if not ev:
                    log(f"bar {bar_t + WIB:%H:%M} WIB armed ekstrem {ext:.2f} — belum ada break")
                    continue
                e = ev[0]
                info = f"{e.kind} M3 @ {e.level:.2f}, close {b.close:.2f}, ekstrem {ext:.2f}"
                # aturan saat trigger
                block = []
                if now < t_start:
                    block.append(f"belum jam {a.start} WIB")
                if any(abs((now - n).total_seconds()) <= NEWS_MIN * 60 for n in news):
                    block.append("jendela news ±60 menit")
                losses = mb.manual_losses(now)[0]
                if losses >= mb.MAX_LOSS_DAY:
                    block.append(f"sudah {losses} loss manual hari ini")
                tk = mt5.symbol_info_tick(SYM)
                entry = tk.ask if s == 1 else tk.bid
                risk = s * (entry - a.sl)
                if not (RISK_MIN <= risk <= RISK_MAX):
                    block.append(f"risiko {risk:.2f} di luar {RISK_MIN:.0f}–{RISK_MAX:.0f}")
                elif s * (a.tp2 - entry) < MIN_RR_TP2 * risk:
                    block.append(f"TP2 < {MIN_RR_TP2}R")
                if s * (a.tp1 - entry) <= 0:
                    block.append("harga sudah di TP1")
                if block:
                    mjn.event(f"REVIEW trigger {info} DILEWATI: entry {entry:.2f} SL {a.sl:.2f} — {'; '.join(block)}")
                    log("trigger dilewati: " + "; ".join(block))
                    if losses >= mb.MAX_LOSS_DAY:
                        return
                    continue
                mjn.event(f"REVIEW {D} trigger: zona {zone_txt(a)} tersentuh, {info} (internal LuxAlgo M3)")
                t1, p1 = market(s, LOTS[0], a.sl, a.tp1, f"claude {D} tp1")
                t2, p2 = market(s, LOTS[1], a.sl, a.tp2, f"claude {D} tp2")
                for t, p, lot, tp, por in ((t1, p1, LOTS[0], a.tp1, "TP1"), (t2, p2, LOTS[1], a.tp2, "TP2/runner")):
                    mjn.event(f"ORDER {D} MARKET {p:.2f} SL {a.sl:.2f} TP {tp:.0f} lot {lot} ticket {t}")
                    mjn.note(t, D, "MARKET", round(p, 2), round(a.sl, 2), tp, lot,
                             setup=f"[{a.tag}] {D} market setelah {e.kind} internal LuxAlgo M3 di zona {zone_txt(a)}",
                             alasan=f"{a.reason} Trigger: {info}.",
                             rencana=(f"SL {a.sl:.2f}. TP1 {a.tp1:.0f}, TP2 {a.tp2:.0f}. BE runner setelah TP1. Keluar dini bila "
                                      f"H1 close {'<' if s == 1 else '>'} {a.h1x:.0f}. Tutup {NEWS_CLOSE_MIN} mnt sebelum news "
                                      f"HIGH bila TP1 belum kena; sisa ditutup Sabtu 02:45 WIB. ({por})"))
                trade = {"t1": t1, "t2": t2, "entry": p2, "be": False}
                save_state(a, status="posisi terbuka", tickets=[t1, t2])
                log(f"ENTRY {D} {p1:.2f}/{p2:.2f} SL {a.sl} tickets {t1} {t2}")
                continue

            # ── kelola posisi ──
            for key in ("t1", "t2"):
                tkt = trade[key]
                if tkt and pos(tkt) is None:
                    res = deal_result(tkt)
                    if res:
                        px, usd, why = res
                        mjn.event(f"TUTUP {D} ticket {tkt} {why} {px:.2f} {usd:+.2f} USD")
                        log(f"tutup {tkt} {why} {usd:+.2f}")
                        if key == "t1" and why == "TP" and trade["t2"] and not trade["be"]:
                            if set_sl(trade["t2"], trade["entry"]):
                                trade["be"] = True
                                mjn.event(f"BREAKEVEN {D} ticket {trade['t2']} SL {a.sl:.2f} -> {trade['entry']:.2f} (TP1 kena)")
                        trade[key] = None
            if not trade["t1"] and not trade["t2"]:
                mjn.event(f"REVIEW setup {D} selesai; watcher berhenti, analisa ulang sebelum setup baru")
                log("selesai")
                return
            h1 = rates(mt5.TIMEFRAME_H1, 3).iloc[:-1]
            if h1.index[-1] != last_h1:
                last_h1 = h1.index[-1]
                if s * (h1.close.iloc[-1] - a.h1x) < 0:
                    mjn.event(f"REVIEW {D} H1 {last_h1 + WIB:%H:%M} WIB close {h1.close.iloc[-1]:.2f} melewati {a.h1x:.0f} "
                              "(struktur gagal) -> close lebih awal")
                    for key in ("t1", "t2"):
                        if trade[key]:
                            close(s, trade[key], "claude h1 exit")
            soon = [n for n in news if 0 <= (n - now).total_seconds() <= NEWS_CLOSE_MIN * 60]
            if soon and trade["t1"]:
                mjn.event(f"REVIEW news HIGH {soon[0] + WIB:%H:%M} WIB, TP1 belum kena -> tutup semua posisi {D}")
                for key in ("t1", "t2"):
                    if trade[key]:
                        close(s, trade[key], "claude pre-news")
            w = now + WIB
            if w.weekday() == 5 and w.hour * 60 + w.minute >= 165:
                mjn.event(f"REVIEW Sabtu 02:45 WIB jelang tutup pasar -> tutup posisi {D} tersisa")
                for key in ("t1", "t2"):
                    if trade[key]:
                        close(s, trade[key], "claude weekend")
            time.sleep(5)
        except SystemExit:
            raise
        except Exception as ex:
            log(f"error: {ex!r}")
            time.sleep(10)


def save_state(a, **extra) -> None:
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    st.update({k: getattr(a, k) for k in ("dir", "near", "far", "sl", "tp1", "tp2", "m15x", "h1x", "start", "until", "reason", "tag")})
    st.update(extra)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def spawn(a) -> int:
    args = [PYW if os.path.exists(PYW) else sys.executable, "-m", "tg_signal.manual_watch", "run"]
    for k in ("dir", "near", "far", "sl", "tp1", "tp2", "m15x", "h1x", "start", "until", "reason", "tag"):
        args += [f"--{k}", str(getattr(a, k))]
    base = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    out = open(OUT, "a", encoding="utf-8")
    try:   # lepas dari job Task Scheduler / Claude agar watcher tetap hidup setelah pemanggil selesai
        p = subprocess.Popen(args, cwd=BACKEND, stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                             creationflags=base | subprocess.CREATE_BREAKAWAY_FROM_JOB, close_fds=True)
    except OSError:
        p = subprocess.Popen(args, cwd=BACKEND, stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                             creationflags=base, close_fds=True)
    return p.pid


def plan_args(p) -> None:
    p.add_argument("--dir", required=True, choices=["BUY", "SELL"])
    p.add_argument("--near", type=float, required=True, help="tepi zona yang disentuh duluan")
    p.add_argument("--far", type=float, required=True, help="tepi zona sisi dalam")
    p.add_argument("--sl", type=float, required=True)
    p.add_argument("--tp1", type=float, required=True)
    p.add_argument("--tp2", type=float, required=True)
    p.add_argument("--m15x", type=float, help="batal bila M15 close melewati ini (default = far)")
    p.add_argument("--h1x", type=float, help="exit dini bila H1 close melewati ini (default = far)")
    p.add_argument("--start", required=True, help="HH:MM WIB, entry tidak sebelum ini")
    p.add_argument("--until", required=True, help="HH:MM WIB, tanpa entry baru setelah ini")
    p.add_argument("--reason", required=True, help="alasan analisa (masuk jurnal)")
    p.add_argument("--tag", default="PLAN", choices=["PLAN", "DISKRESI"],
                   help="PLAN = setup TRADING_PLAN; DISKRESI = penilaian Claude di luar plan (boleh lawan bias H1)")


def main() -> None:
    ap = argparse.ArgumentParser(description="Watcher Entry Manual (demo) sesuai TRADING_PLAN")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("start", "check", "run"):
        plan_args(sub.add_parser(c))
    sub.add_parser("status")
    st = sub.add_parser("stop")
    st.add_argument("--why", default="dihentikan manual")
    a = ap.parse_args()

    if a.cmd == "status":
        cur = active()
        print(json.dumps(cur, ensure_ascii=False, indent=1) if cur else "tidak ada watcher manual_watch aktif")
        other = adhoc_watchers()
        if other:
            print(f"watcher ad-hoc zone_watch aktif: pid {', '.join(other)} (watcher baru akan ditolak)")
        if OUT.exists():
            print("\n".join(OUT.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]))
        return
    if a.cmd == "stop":
        cur = active()
        if not cur:
            print("tidak ada watcher aktif")
            return
        subprocess.run(["taskkill", "/PID", str(cur["pid"]), "/F"], capture_output=True)
        mjn.event(f"BATAL watcher {cur['dir']} {min(cur['near'], cur['far']):.0f}–{max(cur['near'], cur['far']):.0f}: {a.why}")
        print(f"watcher pid {cur['pid']} dihentikan (posisi terbuka tidak ditutup)")
        return

    a.m15x = a.far if a.m15x is None else a.m15x
    a.h1x = a.far if a.h1x is None else a.h1x
    if a.cmd == "run":
        try:
            run(a)
        finally:
            save_state(a, status="selesai", pid=None)
        return

    connect()
    try:
        err = validate(a)
    finally:
        mt5.shutdown()
    if err:
        print("DITOLAK — rencana tidak memenuhi TRADING_PLAN:")
        print("\n".join(f"- {x}" for x in err))
        raise SystemExit(2)
    if a.cmd == "check":
        print("OK — rencana memenuhi TRADING_PLAN (belum dipasang)")
        return
    mjn.event(f"ANALISA [{a.tag}] {a.dir} zona {zone_txt(a)} (trigger CHoCH/BOS internal LuxAlgo M3): {a.reason}; "
              f"SL {a.sl:.0f} TP1 {a.tp1:.0f} TP2 {a.tp2:.0f}; batal M15 close melewati {a.m15x:.0f}; "
              f"jendela {a.start}–{a.until} WIB")
    pid = spawn(a)
    save_state(a, pid=pid, status="memantau", since=datetime.now().isoformat(timespec="seconds"))
    print(f"OK — watcher {a.dir} zona {zone_txt(a)} dipasang (pid {pid}); log: {OUT}")


if __name__ == "__main__":
    main()
