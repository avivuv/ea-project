# Trading Plan Manual — XAUUSD (final, 11 Des 2026)

Berlaku untuk **trading manual** saja:
- order kamu sendiri dari MT5 (magic 0)
- Entry Manual Claude (magic 990099, watcher hasil analisa)

**EA tidak terpengaruh** (SMC Top-Down, SMC LuxAlgo, OBC, ORB, Trend MA Cross jalan 24 jam dengan filternya sendiri).
Semua waktu dalam **WIB**. Akun: demo.

---

## 1. Jadwal harian

| Jam WIB | Kegiatan | Keterangan |
|---|---|---|
| **06:00** | **Brief 1 – sesi Asia** | Review malam (news, high/low), analisa, tulis rencana |
| 06:00–11:59 | Jendela entry Asia | Hanya kalau setup lengkap (§3). Pasar sering masih mencerna news semalam |
| **12:00–13:59** | **DILARANG ENTRY** | Pra-London: satu-satunya blok negatif di backtest (PF 0.79 semua varian) |
| **13:30** | **Brief 2 – sesi London** | Tandai high/low Asia, analisa, tulis rencana |
| 14:00–19:29 | Jendela entry London | Frankfurt buka 14:00, London 15:00 (Desember) |
| 19:30 | Cek pra-NY | Ada news HIGH USD? Posisi yang TP1-nya belum kena ditutup 15 menit sebelum news |
| **21:00** | **Brief 3 – sesi NY** | Analisa ulang dari struktur **setelah** news |
| 21:00–23:59 | Jendela entry NY | Blok terbaik di backtest (PF 1.66 semua varian, 2.05 versi kita) |
| 00:00–05:59 | Tidak entry baru | Istirahat; posisi yang masih jalan dikelola sesuai rencana |

**News HIGH USD**: tidak entry **60 menit sebelum s/d 60 menit sesudah** rilis.
Hari dengan news besar (FOMC, CPI, NFP): jendela entry sebelum news dianggap tutup.
Pagi berikutnya hanya boleh entry kalau bias H1 tidak flat (§2).

## 2. Filter hari/sesi: boleh trading atau tidak

Trading **hanya kalau** bias H1 jelas:

- **BUY**: close H1 > EMA50 H1 **dan** EMA50 naik > 0.1 × ATR14 H1 dalam 3 bar.
- **SELL**: close H1 < EMA50 H1 **dan** EMA50 turun > 0.1 × ATR14 H1 dalam 3 bar.
- Selain itu = **FLAT → tidak trading**. Tunggu brief berikutnya.

Filter ini sama dengan yang dipakai EA SMC Top-Down. Contoh 10 Des: EMA50 H1 datar dari 09:00,
harga bolak-balik 3754 ↔ 3803. EA diam, sedangkan 3 entry manual kena SL.

## 3. Syarat entry (semua wajib)

Zona, CHoCH/BOS dan tren dibaca **hanya** dari indikator **SMC LuxAlgo** di MT5 (`SMC_LuxAlgo.mq5`, beserta EMA 50/200 M15).
Versi "kita" (poi.py + CHoCH fractal) tidak dipakai untuk manual. Versi itu tetap jalan di EA SMC Top-Down sebagai pembanding A/B.

1. **Rencana tertulis dulu**: zona, SL, TP1/TP2, invalidasi. Ditulis di brief atau di chat dengan Claude.
   Tanpa rencana = tidak entry.
2. **Searah bias H1** (§2). Tidak ada entry melawan bias, sekalipun harga "sudah terlalu tinggi/rendah".
3. **M15 mendukung**: EMA50 M15 di sisi bias terhadap EMA200 M15, **atau**
   tren internal LuxAlgo M15 searah.
4. **Zona**: OB atau FVG LuxAlgo M15/H1 searah bias. Ambil yang paling dekat dengan harga, **sudah ditulis sebelum disentuh**.
5. **Trigger**: setelah harga masuk zona, ada **CHoCH/BOS internal LuxAlgo M3** searah bias
   (close bar M3 menembus level). Entry market sesudah bar itu close.
   **Tanpa limit buta.**
6. **SL**: struktural, yaitu di bawah zona (BUY) / di atas zona (SELL). Bukan di low sweep yang terlalu jauh.
   Risiko **3–18 USD harga** (30–180 pips).
7. **TP1** di zona berlawanan terdekat (OB lawan). **TP2** di high/low struktur berikutnya.
   **TP2 ≥ 1.5R**. Kalau harga sudah dekat TP1 saat trigger, skip.

## 4. Manajemen posisi

- Lot standar: **0.01 ke TP1 + 0.02 ke TP2** (total 0.03). Boleh 1 posisi 0.01 saja.
- TP1 kena → SL posisi TP2 dipindah ke **BE**.
- **Exit dini**: H1 close melewati titik invalidasi → tutup manual.
- Satu sisi kena TP → pending arah berlawanan dibatalkan dulu, analisa ulang.
- Rencana **batal** sebelum trigger kalau M15 close menembus zona. Zona itu tidak dipakai lagi (tidak ada re-entry di zona yang sama).

## 5. Batas harian

- **Maksimal 2 loss per hari** (gabungan magic 0 + 990099). Setelah itu berhenti sampai besok.
- Maksimal **3 setup per hari**.
- Tidak menambah lot setelah loss.

## 6. Hubungan dengan EA

Akun demo memakai mode **hedging** dan setiap EA hanya mengelola posisi dengan magic-nya sendiri.
Karena itu posisi manual **tidak dipengaruhi** posisi EA dan tidak perlu disesuaikan dengan EA.
Arah posisi EA tidak dipakai sebagai syarat entry manual.

## 7. Sesi otomatis (scheduler)

Task Windows **`EA Manual Session`** (Senin–Jumat 06:00, 13:30, 21:00 WIB) menjalankan
`backend/tg_signal/scripts/manual_session.ps1`:
1. brief + notifikasi (di bawah);
2. **Claude Code headless** menganalisa dengan dua layer:
   - **Layer 1, plan:** zona LuxAlgo searah bias H1, sesuai §3.
   - **Layer 2, penilaian trader di luar indikator:** konteks D1/H4, liquidity, round number, extension,
     perilaku sesi, hari Jumat. Layer ini bisa memveto, memperbaiki level, atau mengusulkan setup
     **`DISKRESI`**, yang boleh melawan bias H1;
3. kalau valid, watcher Entry Manual langsung dipasang (`tg_signal/manual_watch.py`, magic 990099) tanpa konfirmasi
   (izin user 11 Des 2026). Kalau tidak valid, keputusannya dicatat di jurnal. Hasil akhir dikirim sebagai notifikasi
   "Sesi … – Claude", dan log lengkap disimpan di `data/sessions/`.

Aturan keras **dipaksa kode** (`manual_watch.py`), bukan hanya prompt:
- hanya akun demo
- jendela entry
- bias H1 searah (kecuali `DISKRESI`)
- brief tidak ⛔
- maksimal 2 loss
- news ±60 menit
- risiko 3–18 dan TP2 ≥ 1.5R
- lot 0.01 + 0.02
- satu watcher aktif

Claude headless hanya boleh memakai `./manual.sh` (brief, check, start, status, stop, note) dan Read.
Setup `PLAN` vs `DISKRESI` dicatat terpisah di jurnal supaya bisa dibandingkan setelah beberapa minggu.

Kendali: `./manual.sh status`, `./manual.sh stop --why "..."`; matikan sesi otomatis:
`Disable-ScheduledTask -TaskName "EA Manual Session"`.

Brief `python -m tg_signal.manual_brief` hanya membaca data dan tidak membuka order. Isinya:
- harga, bias H1 (EMA50 + slope), status FLAT/BUY/SELL
- EMA 50/200 dan struktur LuxAlgo M15 & M3
- zona OB/FVG M15 & OB swing H1 searah bias yang terdekat
- high/low sesi Asia, news HIGH USD hari ini dan jam larangan entry
- loss manual hari ini, posisi EA yang terbuka
- **keputusan: BOLEH TRADING / TIDAK TRADING** beserta alasannya

Hasil: `backend/tg_signal/data/briefs/brief_YYYYMMDD_HHMM.md` (gitignored) + notifikasi Windows.
Brief ini **bukan sinyal**. Kalau statusnya BOLEH, kamu atau Claude tetap menulis rencana (§3) sebelum entry.

Atur ulang task: `powershell -File backend/tg_signal/scripts/register_brief_task.ps1`.
Hapus: `Unregister-ScheduledTask -TaskName "EA Manual Session"`.

## 8. Dasar data

Backtest SMC Top-Down XAUUSD 2023 – 1 Des 2026, entry dikelompokkan per jam WIB (R total, PF):

| Jam WIB | Versi kita (583 trade) | LuxAlgo (114) | Semua varian (2455) |
|---|---|---|---|
| 00–05 | +27R, 1.38 | +3R, 1.21 | 1.19 |
| 06–11 | +35R, 1.50 | +3R, 1.25 | 1.35 |
| 12–13 | +1R, 1.02 | +2R, 1.20 | **0.79** |
| 14–18 | +18R, 1.18 | +21R, 2.75 | 1.22 |
| 19–20 | +8R, 1.11 | +13R, 1.93 | 1.21 |
| 21–23 | **+43R, 2.05** | +8R, 1.80 | **1.66** |

Sumber: `data/lux_ab_pro_trades.csv`. Data versi LuxAlgo per jam masih sedikit (14–23 trade), jadi hanya indikasi.
