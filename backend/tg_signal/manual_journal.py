"""
Catatan Entry Manual (magic settings.MANUAL_MAGIC): order diskresioner hasil analisa Claude di akun demo.

Dua file di data/ (gitignored):
- manual_live.log        : kejadian berformat log runner, dibaca dashboard & method_journal
                           (ANALISA = setup, ORDER, PENDING TERISI, MODIFY/REVIEW/BREAKEVEN = kelola, TUTUP, BATAL).
- manual_live_notes.csv  : satu baris per ticket — setup, alasan entry (per metode), rencana/invalidasi.
                           method_journal memakainya untuk kolom "Setup" & "Alasan entry" di sheet Trades.

Pemakaian dari skrip:
    from tg_signal import manual_journal as mjn
    mjn.event("ORDER BUY LIMIT 3738 SL 3722 TP 3760 lot 0.01 ticket 4331268238")
    mjn.note(4331268238, "BUY", "LIMIT", 3738, 3722, 3760, setup="...", alasan="...", rencana="...")

CLI:
    python -m tg_signal.manual_journal event "TUTUP BUY ticket 4331268238 TP 3760 +22.00"
    python -m tg_signal.manual_journal list
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
from pathlib import Path

from tg_signal import settings

METHOD_ID = "XAU_MANUAL"
LOG_NAME = "manual_live.log"
NOTES_COLS = ["ticket", "waktu_wib", "arah", "tipe", "entry", "sl", "tp", "lot", "setup", "alasan", "rencana"]


def log_path(data_dir: Path = settings.DATA_DIR) -> Path:
    return data_dir / LOG_NAME


def notes_path(data_dir: Path = settings.DATA_DIR) -> Path:
    return data_dir / LOG_NAME.replace(".log", "_notes.csv")


def event(msg: str, when: datetime | None = None, data_dir: Path = settings.DATA_DIR) -> None:
    """Tambah satu baris kejadian. `when` = jam WIB (jam lokal PC); default sekarang.
    Pesan dibuat singkat; alasan panjang masuk ke note() agar klasifikasi jenis tidak salah."""
    t = (when or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    p = log_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(f"{t} INFO [{METHOD_ID}] {msg.strip()}\n")


def note(ticket: int, arah: str, tipe: str, entry: float, sl: float, tp: float, lot: float | None = None,
         setup: str = "", alasan: str = "", rencana: str = "", when: datetime | None = None,
         data_dir: Path = settings.DATA_DIR) -> None:
    """Simpan/ganti catatan satu ticket (ticket yang sama ditimpa)."""
    rows = [r for r in load_notes(data_dir).values() if r["ticket"] != str(ticket)]
    rows.append({"ticket": str(ticket), "waktu_wib": (when or datetime.now()).strftime("%Y-%m-%d %H:%M:%S"),
                 "arah": arah.upper(), "tipe": tipe.upper(), "entry": entry, "sl": sl, "tp": tp,
                 "lot": "" if lot is None else lot, "setup": setup, "alasan": alasan, "rencana": rencana})
    p = notes_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=NOTES_COLS)
        w.writeheader()
        w.writerows(rows)


def load_notes(data_dir: Path = settings.DATA_DIR) -> dict[str, dict]:
    """ticket (str) → baris catatan."""
    p = notes_path(data_dir)
    if not p.exists():
        return {}
    with p.open(encoding="utf-8", newline="") as f:
        return {r["ticket"]: r for r in csv.DictReader(f)}


def main() -> None:
    ap = argparse.ArgumentParser(description="Catatan Entry Manual (magic %d)" % settings.MANUAL_MAGIC)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("event", help="tambah satu baris kejadian ke manual_live.log")
    e.add_argument("msg")
    sub.add_parser("list", help="tampilkan catatan per ticket")
    a = ap.parse_args()
    if a.cmd == "event":
        event(a.msg)
    else:
        for r in load_notes().values():
            print(f"{r['ticket']} {r['arah']} {r['tipe']} @ {r['entry']} SL {r['sl']} TP {r['tp']}\n"
                  f"  setup  : {r['setup']}\n  alasan : {r['alasan']}\n  rencana: {r['rencana']}")


if __name__ == "__main__":
    main()
