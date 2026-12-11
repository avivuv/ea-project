# tg_signal — Telegram Signal Scalper (XAUUSD)

Modul di branch `scalping`. Membaca sinyal scalping XAUUSD dari grup Telegram,
menunggu konfirmasi FVG/OB di M1/M5, eksekusi via library `MetaTrader5`, monitoring via NiceGUI.
Full Python — tidak ada EA MQL5 untuk eksekusi.

> **3 Des 2026: metode live sinyal Telegram dihapus** (run_live, tg_client, entry_plan, risk, journal TG,
> tab dashboard). Yang tersisa dari TG hanya parser/store/backtest untuk riset riwayat sinyal di database.

## Baca dulu
- [docs/scalping/PLAN.md](../../docs/scalping/PLAN.md) — tahapan, status, keputusan
- [docs/scalping/SIGNAL_SPEC.md](../../docs/scalping/SIGNAL_SPEC.md) — format pesan & konversi harga (kontrak parser)
- [docs/scalping/RULES.md](../../docs/scalping/RULES.md) — mode, state machine, risk, keamanan, coding

## Aturan untuk Claude
- Komunikasi dalam Bahasa Indonesia.
- Cek status tahap di PLAN.md sebelum mengerjakan; update checklist setelah selesai.
- Jangan pernah menjalankan kode yang membuka order di akun LIVE. Uji eksekusi hanya mode `DEMO`.
- Jangan membaca, menampilkan, atau commit isi `.env`, `*.session`, atau database SQLite di `data/`.
  Log (`data/*.log`, mis. `live.log`) dan CSV boleh dibaca untuk analisa (izin user 16 Nov 2026); jangan di-commit.
- Jangan kirim isi pesan grup ke layanan luar.
- Perubahan format/aturan parsing: update SIGNAL_SPEC.md dulu, lalu test, lalu kode.
- Keputusan baru (O1–O7 di PLAN) dicatat di tabel "Sudah diputuskan".

## Fakta penting
- 2 digit sinyal = 2 digit terakhir bagian bulat harga (`62-58` @4165 → 4162/4158), resolve per angka ke kandidat terdekat.
- 1 pip = $0.10 harga; SL 30 pips = $3.00 dari entry aktual.
- Laporan harian (ZERO/MID/LAST-TP/SL): rekap kumulatif; baris baru `✅ …-TP` memicu admin TP (PLAN D14).
- Sinyal valid sampai hit TP/SL (dihitung dari zona); setelah itu tidak dipakai lagi — tanpa timeout, tanpa re-entry.

## Menjalankan
`python` di PATH adalah 3.14 — **pakai Python 3.10 Laragon** (MetaTrader5 & dependency terpasang di sana):
```powershell
cd c:\laragon\www\ea-project\backend
$py = "C:\laragon\bin\python\python-3.10\python.exe"
& $py -m pip install -r requirements.txt
& $py -m pytest tg_signal/tests
& $py -m tg_signal.ingest --stats              # hasil parse + kandidat gagal
& $py -m tg_signal.backtest_tg               # backtest (lihat docs/scalping/BACKTEST_2026-11.md)
& $py -m tg_signal.executor --check         # cek akun demo, Algo Trading, harga
& $py -m tg_signal.mac_live --once        # runner Trend MA Cross XAU H4+H1 (demo); tanpa --once = jalan terus
& $py -m tg_signal.prolux_live --mode DEMO  # SMC Top-Down versi LuxAlgo (OB Lux M15 + break Lux M5), magic 990055, uji paralel
& $py -m tg_signal.obc_live --mode DEMO   # OB CHoCH M3: bias EMA M15 → OB M15 → CHoCH M3 → limit FVG, RR 3 (magic 990044)
& $py -m tg_signal.obc_pairs               # backtest OB CHoCH M3 di XAU 2023–2026 + pair lain
& $py -m tg_signal.dashboard               # monitoring http://127.0.0.1:8080 (tiap tab metode: download jurnal .xlsx)
& $py -m tg_signal.method_journal --group pro --from 2026-11-11  # jurnal swing|mac|pro|obc|orb|manual (trade MT5 + log runner)
& $py -m tg_signal.manual_journal list     # Entry Manual (magic 990099): catatan alasan entry per ticket
& $py -m tg_signal.manual_brief --notify   # brief trading manual (hanya baca): bias H1, zona, news, batas loss → data/briefs/
```
Trading manual (magic 0 + 990099) mengikuti [docs/manual/TRADING_PLAN.md](../../docs/manual/TRADING_PLAN.md)
(jadwal brief 06:00/13:30/21:00 WIB, larangan 12:00–13:59 & ±60 mnt news, bias H1 flat = tidak trading, maks 2 loss/hari).
Task Windows "EA Manual Session" (06:00/13:30/21:00 WIB) = brief → Claude headless (`scripts/manual_session.ps1`,
prompt `scripts/manual_session_prompt.md`) → watcher `manual_watch.py` (aturan plan dipaksa di kode; tag PLAN/DISKRESI).
Perintah sesi: `./manual.sh brief|check|start|status|stop|note`. Daftar ulang task: `powershell -File tg_signal/scripts/register_brief_task.ps1`.
Indikator SMC LuxAlgo: port Python `detectors/luxalgo_smc.py` (backtest A/B: `python -m tg_signal.lux_ab [obc]`)
dan port MT5 `mt5/SMC_LuxAlgo.mq5` (+ EMA 50/200 M15 multi-timeframe & label tren; salin ke `MQL5/Indicators` terminal demo, compile:
`MetaEditor64.exe /compile:SMC_LuxAlgo.mq5 /log:SMC_LuxAlgo.log`). Logika keduanya identik.

Entry Manual = order diskresioner hasil analisa Claude (demo). Setiap order/kelola/tutup dicatat via
`manual_journal.event()` (ANALISA, ORDER, PENDING TERISI, MODIFY/REVIEW/BREAKEVEN, TUTUP, BATAL) dan
alasan per ticket via `manual_journal.note()`; skrip ad-hoc WAJIB `mt5.initialize(path=settings.MT5_TERMINAL_PATH)`
+ cek akun demo sebelum `order_send`.

## Env (`backend/.env`)
`TG_API_ID`, `TG_API_HASH`, `TG_GROUP`, `TG_MODE` (LOG|DEMO|LIVE), `TG_LIVE_CONFIRM`, `TG_DASH_PASSWORD`
