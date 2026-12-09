# Glosarium Istilah Backtest

Istilah yang dipakai di laporan backtest repo ini (`docs/intraday/BACKTEST.md`,
`docs/scalping/BACKTEST_2026-11.md`, output skrip `backend/intraday/*.py`, dll).

---

## 1. Ukuran dasar per trade

| Istilah | Arti | Contoh / catatan |
|---|---|---|
| **n / Trade** | Jumlah trade dalam backtest. | n < 100 → hasil masih sangat dipengaruhi kebetulan. |
| **Pips** | Satuan gerak harga. XAUUSD: 1 pip = 0,10 USD harga. | TP 30 pips = harga bergerak 3 USD. |
| **bp (basis point)** | 0,01%. Dipakai di `seasonality.py` karena harga emas naik ~3× sejak 2014, jadi pips tidak sebanding antar tahun. | `avg_bp 2,5` = rata-rata +0,025% per trade. |
| **R (R-multiple)** | Hasil trade dibagi risikonya (jarak entry→SL). Kena SL = −1R; untung 2× jarak SL = +2R. | Membuat strategi dengan SL berbeda bisa dibandingkan. |
| **RR (risk:reward)** | Target untung dibanding risiko. TP 1,5R → RR 1:1,5. | RR besar biasanya WR kecil, dan sebaliknya. |
| **avg R / Rata² R / Expectancy** | Rata-rata hasil per trade (dalam R). **Angka terpenting**: >0 berarti strategi untung secara rata-rata. | ORB NY 15m: +0,06R/trade → 100 trade ≈ +6R sebelum compounding. |
| **Biaya (spread, slippage, komisi)** | Spread = selisih bid/ask; slippage = selisih harga order vs harga isi. | Di skrip: spread bar entry (min 2 pips) + slippage 0,5 pip per sisi. Edge kecil sering hilang setelah biaya. |
| **Hold** | Lama posisi terbuka. | |

## 2. Ukuran kinerja keseluruhan

| Istilah | Rumus | Cara baca |
|---|---|---|
| **WR (Win Rate)** | trade untung ÷ total trade | WR saja **tidak** bilang untung/rugi. WR 11% bisa profit bila winner-nya besar (ORB London); WR 80% bisa rugi bila loser-nya besar (grid/martingale). |
| **PF (Profit Factor)** | total untung ÷ total rugi (nilai absolut) | <1 rugi · 1,0–1,2 tipis (rawan hilang oleh biaya/varians) · 1,3–1,6 layak · >2 bagus, tapi curigai overfit bila n kecil. Contoh: BUMI H4 PF 1,43. |
| **Net profit / %/thn** | total hasil, atau rata-rata per tahun | `latih_%/thn` vs `uji_%/thn` = perbandingan return tahunan di data latih vs uji. |
| **CAGR** | pertumbuhan modal tahunan majemuk | Dipakai di simulasi compounding (lot %-modal). |
| **DD (Max Drawdown)** | penurunan terbesar dari puncak equity ke lembah berikutnya | Dalam R (mis. DD 34R) atau % modal (mis. DD 13%). Ukuran "sakit" terbesar yang harus ditahan. Dengan risk 1%/trade, DD 34R ≈ −30% modal. |
| **Recovery factor** | net profit ÷ max DD | >3 enak; <1 berarti profit belum menutup DD terburuk. |
| **Losing streak** | loss beruntun terpanjang | WR 20% → wajar sekali 15–20 loss beruntun. Penting untuk kesiapan mental & ukuran lot. |

## 3. Sharpe Ratio dan kerabatnya

### Sharpe Ratio
**Return rata-rata dibagi fluktuasinya** — "berapa untung yang didapat per satu unit
goyangan equity".

```
Sharpe = rata-rata return per periode ÷ standar deviasi return per periode × √(periode per tahun)
```

Di `seasonality.py` (1 trade per hari bursa):
```python
sharpe = tr.pct.mean() / tr.pct.std() * np.sqrt(252)
```

Contoh: rata-rata +0,02%/hari, std 0,5%/hari → 0,02 ÷ 0,5 × √252 ≈ 0,04 × 15,9 = **0,63**.

| Sharpe (tahunan) | Cara baca |
|---|---|
| < 0 | rugi |
| 0 – 0,5 | lemah, hampir tak beda dari acak |
| 0,5 – 1 | cukup (umum untuk trend-following satu pasar) |
| 1 – 2 | bagus |
| > 2 | sangat bagus — di backtest retail sering tanda **overfit** atau biaya belum dihitung |

Catatan penting:
- **Faktor √252 hanya benar bila ada 1 return per hari.** Untuk strategi yang jarang
  trade (mis. 50 trade/tahun) pakai √(jumlah trade per tahun), atau hitung dari
  return equity harian (hari tanpa trade = 0).
- Risk-free rate biasanya diabaikan di trading forex/emas (dianggap 0).
- Sharpe menghukum goyangan **naik** sama beratnya dengan goyangan turun, jadi
  strategi dengan sedikit winner besar (trend-following, ORB) cenderung Sharpe-nya
  terlihat lebih rendah dari "rasanya".
- Grid/martingale bisa punya Sharpe tinggi selama belum kena MC — Sharpe tidak
  melihat risiko ekor (*tail risk*). Selalu lihat bersama DD.

### Sortino Ratio
Sama seperti Sharpe, tapi pembaginya hanya deviasi return **negatif** (downside).
Lebih adil untuk strategi dengan winner besar. Biasanya Sortino > Sharpe.

### Calmar Ratio
`CAGR ÷ max DD (%)`. Contoh: +6%/thn dengan DD 15% → Calmar 0,4.
>1 bagus; menjawab "berapa tahun profit untuk menebus DD terburuk".

## 4. Validitas — apakah edge-nya nyata?

| Istilah | Arti |
|---|---|
| **Latih / Uji (in-sample / out-of-sample)** | Parameter dipilih di data latih (mis. 2014–2019), lalu diuji di data yang tidak pernah dilihat (2020–2026). Kalau hanya bagus di latih → overfit. |
| **Overfitting** | Parameter terlalu "pas" dengan data masa lalu (menghafal noise). Makin banyak variasi dicoba (mis. 42 variasi), makin besar peluang satu terlihat bagus karena kebetulan. |
| **Robust / tetangga parameter** | Parameter di sekitar yang terbaik (mis. EMA 40/50/60) juga harus positif. Kalau hanya satu titik yang bagus → kebetulan. |
| **Tahun+ / tahun_naik** | Berapa tahun yang positif, mis. `10/13`. Edge nyata biasanya positif di mayoritas tahun, bukan hanya 1–2 tahun bagus. |
| **t-stat** | `rata-rata ÷ (std ÷ √n)` (kolom `t` di `hourly_table`). \|t\| > 2 ≈ kecil kemungkinannya kebetulan (~95%); \|t\| < 1 = noise. Bila mencoba banyak kombinasi, butuh \|t\| lebih tinggi (≥3). |
| **Walk-forward** | Latih–uji diulang bergeser (latih 2014–18 uji 2019, latih 2015–19 uji 2020, …). Lebih ketat dari satu split. |
| **Konsentrasi profit** | Berapa porsi profit dari sedikit trade. Mis. "5 trade terbaik = 137R dari total 87R" → tanpa 5 trade itu strategi rugi; rapuh. |
| **Long/short R** | Hasil dipisah per arah. Kalau hanya BUY yang untung di periode emas naik, bisa jadi cuma ikut tren pasar, bukan edge. |
| **Monte Carlo** | Urutan trade diacak ribuan kali untuk melihat sebaran DD/streak yang mungkin terjadi, bukan hanya satu urutan historis. |

## 5. Istilah akun & money management

| Istilah | Arti |
|---|---|
| **MC (Margin Call)** | Equity tidak cukup menahan posisi; broker menutup paksa. Di laporan EA grid (mis. Venus "22 MC") = jumlah kejadian akun jebol. |
| **Risk % per trade** | Lot dihitung agar kena SL = x% modal. Simulasi: risk 1% → DD 12–29%; ≥3% hampir pasti DD > 30%. |
| **Lot minimum** | Akun kecil sering tidak bisa memasang lot sekecil yang dibutuhkan risk %, sehingga risk riil lebih besar dari rencana. |
| **Compounding** | Lot ikut naik saat modal naik (dan turun saat DD). |
| **Grid / Martingale** | Menambah posisi saat harga melawan (martingale: lot dilipatgandakan). WR tinggi & kurva mulus sampai satu kali MC menghapus semuanya. |

---

### Ringkasan cara membaca satu baris hasil
1. **avg R / expectancy > 0** setelah biaya? (wajib)
2. **PF ≥ 1,3** dan **n cukup** (≥ 100–200)?
3. **Uji (out-of-sample)** masih positif, **tahun+** mayoritas, **tetangga** parameter juga positif?
4. **DD** dan **losing streak** sanggup ditahan dengan risk % yang dipakai?
5. Baru lihat **Sharpe/Sortino/Calmar** untuk membandingkan antar strategi yang sudah lolos 1–4.
