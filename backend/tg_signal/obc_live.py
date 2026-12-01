"""
Runner live metode "OB CHoCH M3" (obc_strategy) di akun DEMO — keputusan user 1 Des 2026.

    python -m tg_signal.obc_live --mode DEMO     # order sungguhan di akun demo (magic OBC_MAGIC)
    python -m tg_signal.obc_live --mode LOG      # hanya catat setup, tanpa order

Konfigurasi (backtest 1 Des 2026, varian terbaik):
  bias EMA50 > EMA200 M15 · zona OB M15 (BOS, tanpa syarat FVG), hanya sentuhan pertama, tanpa Breaker Block ·
  konfirmasi CHoCH M3 dalam 2 jam · limit di ujung FVG M3 kaki CHoCH (tanpa FVG → skip), berlaku 30 menit ·
  SL ujung swing ± $0.3 · TP 3R, SL tidak digeser · risiko $1–$10 · 1 setup/posisi aktif · tanpa filter
  sesi/news/harian.

Cara kerja: tiap bar M1 baru, OBC_BARS bar terakhir disimulasikan ulang dengan logika yang SAMA dengan backtest
(obc_strategy.run, probe). Bila CHoCH M3 terkonfirmasi di bar terakhir → limit yang sama dikirim ke MT5
(harga sudah melewati limit → market). Pending dibatalkan setelah 30 menit, atau bila harga menyentuh TP / SL
sebelum terisi. SL/TP ikut di order.
Marker untuk indikator ProPOI: Common\\Files\\obc_poi.csv. Pause: data/PAUSE atau data/PAUSE_OBC.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from tg_signal import obc_strategy as ob
from tg_signal import settings
from tg_signal.executor import MT5Executor

log = logging.getLogger("tg_signal.obc")
CFG = ob.Cfg(bias="M15", ob_fvg=False, touch=1, conf="M3", bb="off", nofvg="skip", rr=3.0, sl_buf=0.3)
HEARTBEAT = settings.DATA_DIR / "obc_heartbeat"
STATE_PATH = settings.DATA_DIR / "obc_live_state.json"
TRADES_PATH = settings.DATA_DIR / "obc_live_trades.csv"
LOOP_SEC = 5
SHOW_HOURS = 24            # marker CHoCH yang ditampilkan
ZONE_NEAR = 30.0           # $ — zona yang ditampilkan: tengah zona ≤ ini dari harga


class ObcTrader:
    def __init__(self, ex: MT5Executor, mode: str):
        self.ex, self.mode = ex, mode
        self.state = {"live": {}, "used": []}
        if STATE_PATH.exists():
            self.state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        self.last_bar = None

    def save(self) -> None:
        self.state["used"] = self.state["used"][-500:]
        STATE_PATH.write_text(json.dumps(self.state, indent=1, default=str), encoding="utf-8")

    # ── tiap bar M1 baru ────────────────────────────────────────────────────
    def on_bar(self) -> None:
        df = self.ex.rates_df("M1", settings.OBC_BARS)
        bar_t = df.index[-1]
        if bar_t == self.last_bar:
            return
        self.last_bar = bar_t
        tick = self.ex.tick()
        # bar berjalan sintetis → bar terakhir yang sudah close = indeks n-2 (sama seperti batas loop backtest)
        nxt = pd.DataFrame({"open": [tick.bid], "high": [tick.bid], "low": [tick.bid], "close": [tick.bid],
                            "spread": [tick.spread]}, index=[bar_t + pd.Timedelta(minutes=1)])
        df = pd.concat([df, nxt])
        self.sync(df)
        mk = ob.Market(df)
        probe: dict = {}
        ob.run(mk, CFG, probe)
        last_i = mk.n - 2
        a = probe.get("armed")
        if a and a["arm_i"] == last_i:
            sg = 1 if a["dir"] else -1
            lo, hi = sorted((sg * a["top"], sg * a["bottom"]))
            log.info("%s ARMED: harga menyentuh OB M15 %.2f–%.2f (bias EMA M15 searah), tunggu CHoCH M3 "
                     "(level %.2f)", "BUY" if a["dir"] else "SELL", lo, hi, sg * a["level"])
        for c in probe.get("chochs", []):
            if c["i"] == last_i:
                sg = 1 if c["dir"] else -1
                log.info("%s CHoCH %s: close %s %.2f", "BUY" if c["dir"] else "SELL", c["tf"],
                         "di atas swing high" if c["dir"] else "di bawah swing low", sg * c["level"])
        if "order" in probe and not self.state["live"]:
            self.place(probe["order"], mk, tick)
        elif "order" in probe:
            log.info("SETUP DILEWATI: masih ada order/posisi OBC aktif")
        self.save()
        try:
            self.export_markers(mk, probe, tick)
        except Exception:
            log.exception("gagal menulis marker OBC")

    def place(self, o: dict, mk: ob.Market, tick) -> None:
        is_buy = o["dir"]
        d, sg = ("BUY", 1) if is_buy else ("SELL", -1)
        key = f"{d}-{pd.Timestamp(mk.t[o['arm_i']]).isoformat()}"
        if key in self.state["used"]:
            return
        self.state["used"].append(key)
        kind, price, sl = "LIMIT", sg * o["lim"], sg * o["sl"]
        lo, hi = sorted((sg * o["top"], sg * o["bottom"]))
        zone = f"OB M15 {lo:.2f}–{hi:.2f}"
        if settings.is_paused(settings.PAUSE_OBC):
            log.info("SETUP DILEWATI (PAUSE): %s LIMIT @ %.2f SL %.2f | %s", d, price, sl, zone)
            return
        cur = tick.ask if is_buy else tick.bid
        if sg * (cur - price) <= 0:                 # harga sudah melewati limit → market
            kind, price = "MARKET", cur
        risk = abs(price - sl)
        tp = price + sg * CFG.rr * risk
        info = f"{d} {kind} @ {price:.2f} SL {sl:.2f} TP {tp:.2f} (risiko {risk / settings.PIP_SIZE:.0f} pips) | {zone}"
        if not (ob.RISK_MIN <= risk <= ob.RISK_MAX):
            log.info("SETUP DILEWATI (risiko di luar $%g–$%g): %s", ob.RISK_MIN, ob.RISK_MAX, info)
            return
        rec = {"key": key, "kind": "pending" if kind == "LIMIT" else "position", "dir": d, "price": price,
               "sl": sl, "tp": tp, "risk": risk, "zone": zone, "placed": datetime.now(timezone.utc).isoformat(),
               "bars": 0, "ticket": None}
        if self.mode == "DEMO":
            try:
                if kind == "LIMIT":
                    rec["ticket"] = self.ex.place_limit(d, settings.OBC_LOT, price, sl, tp, comment="obc")
                else:
                    f = self.ex.open_market_at(d, settings.OBC_LOT, sl, tp, comment="obc")
                    rec.update(ticket=f.ticket, price=f.price)
            except RuntimeError as e:
                log.error("ORDER GAGAL %s: %s", info, e)
                return
        self.state["live"][d] = rec
        log.info("ORDER %s %s (ticket %s)", self.mode, info, rec["ticket"] or "paper")

    # ── marker indikator ProPOI ─────────────────────────────────────────────
    def export_markers(self, mk: ob.Market, probe: dict, tick) -> None:
        """Common\\Files\\obc_poi.csv, 8 kolom (format pro_poi.csv): rec,dir,kind,t1(epoch jam server),p1,p2,p3,flag.
        OBCZONE  : OB M15 segar (belum disentuh), p1/p2 = bawah/atas, flag 1 = bias searah
        OBCARMED : OB yang sedang disentuh, tunggu CHoCH M3
        OBCCHOCH : t1 = waktu swing, p1 = level, p2 = epoch bar break; flag 0 = level yang ditunggu
        OBCORD   : order/posisi aktif, p1 entry, p2 SL, p3 TP; kind pending|position"""
        i = mk.n - 2
        off = int(settings.MT5_UTC_OFFSET_H * 3600)
        ep = lambda t64: int(np.datetime64(t64, "s").astype(np.int64)) + off
        px = tick.bid
        touched = {e[8] for e in mk.events if e[0] <= i}
        bias = mk.bias[CFG.bias]
        rows = [f"HDR,,,{int(time.time()) + off},0,0,0,0"]
        for zid, (d, kind, fvg, top, bottom, start, dead) in enumerate(mk.zl):
            if kind != "OB" or zid in touched or not (start <= i < dead and i - start <= ob.ZONE_AGE):
                continue
            sg = 1 if d else -1
            lo, hi = sorted((sg * top, sg * bottom))
            if abs((lo + hi) / 2 - px) > ZONE_NEAR:
                continue
            rows.append(f"OBCZONE,{'BUY' if d else 'SELL'},OB,{ep(mk.t[start])},{lo:.2f},{hi:.2f},0,"
                        f"{int(bool(bias[d][i]))}")
        a = probe.get("armed")
        if a:
            d, sg = ("BUY", 1) if a["dir"] else ("SELL", -1)
            lo, hi = sorted((sg * a["top"], sg * a["bottom"]))
            rows.append(f"OBCARMED,{d},OB,{ep(mk.t[a['arm_i']])},{lo:.2f},{hi:.2f},0,1")
            rows.append(f"OBCCHOCH,{d},wait,{ep(a['swing_t'])},{sg * a['level']:.2f},{ep(mk.t[i])},0,0")
        since = mk.t[i] - np.timedelta64(SHOW_HOURS, "h")
        for c in probe.get("chochs", []):
            if mk.t[c["i"]] < since:
                continue
            d, sg = ("BUY", 1) if c["dir"] else ("SELL", -1)
            rows.append(f"OBCCHOCH,{d},{c['tf']},{ep(c['swing_t'])},{sg * c['level']:.2f},{ep(mk.t[c['i']])},0,1")
        for d, rec in self.state["live"].items():
            t = int(pd.Timestamp(rec["placed"]).timestamp()) + off
            rows.append(f"OBCORD,{d},{rec['kind']},{t},{rec['price']:.2f},{rec['sl']:.2f},{rec['tp']:.2f},1")
        path = self.ex.common_files_dir() / "obc_poi.csv"
        tmp = path.with_suffix(".tmp")
        tmp.write_text("\n".join(rows) + "\n", encoding="ascii")
        tmp.replace(path)

    # ── pantau order yang sudah dikirim ─────────────────────────────────────
    def sync(self, df: pd.DataFrame) -> None:
        last = df.iloc[-2]                              # bar M1 terakhir yang sudah close
        for d, rec in list(self.state["live"].items()):
            sg = 1 if d == "BUY" else -1
            if rec["kind"] == "pending":
                rec["bars"] += 1
                filled = self._filled(rec, last)
                if filled is None:
                    continue
                if filled:
                    rec["kind"] = "position"
                    log.info("PENDING TERISI %s @ %.2f (ticket %s)", d, rec["price"], rec["ticket"] or "paper")
                    continue
                ask_adj = 0.0 if sg == 1 else last["spread"]
                hi, lo = (last["high"], last["low"]) if sg == 1 else (-last["low"] - ask_adj, -last["high"] - ask_adj)
                why = ("harga sampai TP sebelum terisi" if hi >= sg * rec["tp"]
                       else "harga sampai SL sebelum terisi" if lo <= sg * rec["sl"]
                       else f"{ob.PEND_WAIT} menit tanpa fill" if rec["bars"] >= ob.PEND_WAIT else None)
                if why:
                    if self.mode == "DEMO" and not self.ex.cancel_order(rec["ticket"]):
                        log.error("gagal membatalkan pending %s", rec["ticket"])
                        continue
                    log.info("PENDING %s @ %.2f dibatalkan: %s", d, rec["price"], why)
                    del self.state["live"][d]
                continue
            self._check_closed(d, rec, last)

    def _filled(self, rec, last) -> bool | None:
        """True terisi · False masih pending · None = order hilang (dicatat & dihapus)."""
        if self.mode != "DEMO":
            hit = last["low"] + last["spread"] <= rec["price"] if rec["dir"] == "BUY" else last["high"] >= rec["price"]
            return bool(hit)
        if rec["ticket"] in self.ex.pending_tickets():
            return False
        if self.ex.position_of(rec["ticket"]) or self.ex.entry_deal(rec["ticket"]):
            return True
        log.warning("pending %s hilang dari MT5 (dibatalkan manual?)", rec["ticket"])
        del self.state["live"][rec["dir"]]
        return None

    def _check_closed(self, d, rec, last) -> None:
        if self.mode == "DEMO":
            if rec["ticket"] in self.ex.open_tickets():
                return
            c = self.ex.closed_info(rec["ticket"])
            if c is None:
                return
            exit_px, usd, why, when = c.exit_price, c.profit_usd, c.reason, c.time
        else:
            sg = 1 if d == "BUY" else -1
            lo, hi = (last["low"], last["high"]) if sg == 1 else (-last["high"] - last["spread"],
                                                                 -last["low"] - last["spread"])
            if lo <= sg * rec["sl"]:
                exit_px, why = rec["sl"], "SL"
            elif hi >= sg * rec["tp"]:
                exit_px, why = rec["tp"], "TP"
            else:
                return
            usd = round(sg * (exit_px - rec["price"]) / settings.PIP_SIZE * settings.USD_PER_PIP_001
                        * settings.OBC_LOT / 0.01, 2)
            when = datetime.now(timezone.utc)
        r = round((1 if d == "BUY" else -1) * (exit_px - rec["price"]) / rec["risk"], 2)
        log.info("TUTUP %s %s → %s %+.2fR (%+.2f USD) | entry %.2f exit %.2f", rec["ticket"] or "paper", d, why,
                 r, usd, rec["price"], exit_px)
        new = not TRADES_PATH.exists()
        with TRADES_PATH.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["mode", "ticket", "dir", "placed", "closed", "entry", "sl", "tp", "exit", "R", "usd",
                            "outcome", "poi"])
            w.writerow([self.mode, rec["ticket"], d, rec["placed"], when, rec["price"], rec["sl"], rec["tp"],
                        exit_px, r, usd, why, rec["zone"]])
        del self.state["live"][d]


def main() -> None:
    ap = argparse.ArgumentParser(description="Runner live OB CHoCH M3 (akun demo)")
    ap.add_argument("--mode", default="DEMO", choices=("LOG", "DEMO"))
    args = ap.parse_args()
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(settings.DATA_DIR / "obc_live.log", encoding="utf-8")])
    ex = MT5Executor(magic=settings.OBC_MAGIC)
    ex.connect()
    st = ex.status()
    if args.mode == "DEMO" and not st["demo"]:
        raise SystemExit("Akun MT5 bukan DEMO — OB CHoCH M3 hanya boleh jalan di akun demo.")
    if args.mode == "DEMO" and not st["algo_trading"]:
        raise SystemExit("Tombol 'Algo Trading' di MT5 masih MATI — nyalakan dulu.")
    log.info("OBC %s login %s (demo=%s) saldo %.2f | %s | lot %s | magic %s", args.mode, st["login"], st["demo"],
             st["balance"], CFG.name, settings.OBC_LOT, settings.OBC_MAGIC)
    trader = ObcTrader(ex, args.mode)
    try:
        while True:
            HEARTBEAT.touch()
            try:
                if msg := ex.ensure_connected():
                    log.warning(msg)
                trader.on_bar()
            except Exception:
                log.exception("siklus gagal")
            time.sleep(LOOP_SEC)
    finally:
        ex.shutdown()


if __name__ == "__main__":
    main()
