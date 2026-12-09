//+------------------------------------------------------------------+
//| SMC_LuxAlgo.mq5                                                  |
//| Port MQL5 dari "Smart Money Concepts [LuxAlgo]" (TradingView).   |
//| Karya asli © LuxAlgo, lisensi CC BY-NC-SA 4.0                    |
//| https://creativecommons.org/licenses/by-nc-sa/4.0/               |
//| Port ini: pemakaian pribadi/non-komersial, lisensi yang sama.    |
//|                                                                  |
//| Logika identik dengan tg_signal/detectors/luxalgo_smc.py:        |
//| dihitung ulang di setiap bar baru, hanya bar yang sudah close.   |
//+------------------------------------------------------------------+
#property copyright "Original © LuxAlgo (CC BY-NC-SA 4.0) — MQL5 port"
#property version   "1.10"
#property description "Smart Money Concepts (port LuxAlgo): BOS/CHoCH internal & swing, Order Blocks, FVG, EQH/EQL, Strong/Weak High/Low, Premium/Discount"
#property indicator_chart_window
#property indicator_buffers 2
#property indicator_plots   2
#property indicator_label1  "EMA cepat (TF tren)"
#property indicator_type1   DRAW_LINE
#property indicator_color1  clrDodgerBlue
#property indicator_width1  2
#property indicator_label2  "EMA lambat (TF tren)"
#property indicator_type2   DRAW_LINE
#property indicator_color2  clrDarkOrange
#property indicator_width2  2

enum ENUM_SMC_MODE  { MODE_HISTORICAL = 0, MODE_PRESENT = 1 };
enum ENUM_OB_FILTER { FILTER_ATR = 0, FILTER_CMR = 1 };
enum ENUM_OB_MITIG  { MITIG_CLOSE = 0, MITIG_HIGHLOW = 1 };

input group "Smart Money Concepts"
input ENUM_SMC_MODE  InpMode            = MODE_HISTORICAL; // Mode
input int            InpMaxBars         = 5000;            // Bar yang dihitung (warm-up termasuk)
input group "Real Time Internal Structure"
input bool           InpShowInternal    = true;            // Show Internal Structure
input int            InpInternalLen     = 5;               // Internal length
input bool           InpConfluence      = false;           // Confluence Filter
input color          InpIntBullColor    = clrSeaGreen;     // Internal bullish
input color          InpIntBearColor    = clrCrimson;      // Internal bearish
input group "Real Time Swing Structure"
input bool           InpShowSwing       = true;            // Show Swing Structure
input int            InpSwingLen        = 50;              // Swing length
input color          InpSwingBullColor  = clrSeaGreen;     // Swing bullish
input color          InpSwingBearColor  = clrCrimson;      // Swing bearish
input bool           InpShowStrongWeak  = true;            // Show Strong/Weak High/Low
input group "Order Blocks"
input bool           InpShowIntOB       = true;            // Internal Order Blocks
input int            InpIntOBCount      = 5;               // Jumlah internal OB
input bool           InpShowSwingOB     = false;           // Swing Order Blocks
input int            InpSwingOBCount    = 5;               // Jumlah swing OB
input ENUM_OB_FILTER InpOBFilter        = FILTER_ATR;      // Order Block Filter
input ENUM_OB_MITIG  InpOBMitigation    = MITIG_HIGHLOW;   // Order Block Mitigation
input color          InpIntBullOBColor  = C'190,210,250';  // Internal Bullish OB
input color          InpIntBearOBColor  = C'250,205,207';  // Internal Bearish OB
input color          InpSwBullOBColor   = C'150,175,235';  // Bullish OB (swing)
input color          InpSwBearOBColor   = C'230,160,165';  // Bearish OB (swing)
input group "EQH/EQL"
input bool           InpShowEQ          = true;            // Equal High/Low
input int            InpEQLen           = 3;               // Bars Confirmation
input double         InpEQThreshold     = 0.1;             // Threshold (x ATR200)
input group "Fair Value Gaps"
input bool           InpShowFVG         = true;            // Fair Value Gaps
input bool           InpFVGAuto         = true;            // Auto Threshold
input int            InpFVGExtend       = 1;               // Extend FVG (bar)
input color          InpFVGBullColor    = C'180,240,200';  // Bullish FVG
input color          InpFVGBearColor    = C'250,190,190';  // Bearish FVG
input group "Premium & Discount Zones"
input bool           InpShowPD          = false;           // Premium/Discount Zones
input color          InpPremiumColor    = C'250,215,215';  // Premium
input color          InpEquilColor      = C'225,225,228';  // Equilibrium
input color          InpDiscountColor   = C'205,240,225';  // Discount
input group "Trend EMA (multi-timeframe)"
input bool            InpShowEMA        = true;            // Tampilkan EMA tren
input ENUM_TIMEFRAMES InpEMATF          = PERIOD_M15;      // Timeframe tren
input int             InpEMAFast        = 50;              // EMA cepat
input int             InpEMASlow        = 200;             // EMA lambat
input bool            InpShowTrendLabel = true;            // Label tren di pojok chart
input bool            InpAlertEMACross  = false;           // Alert saat EMA cepat/lambat cross
input group "Alerts"
input bool           InpAlertIntCHoCH   = true;            // Alert CHoCH internal
input bool           InpAlertIntBOS     = false;           // Alert BOS internal
input bool           InpAlertSwing      = true;            // Alert BOS/CHoCH swing
input bool           InpAlertOBTouch    = true;            // Alert harga masuk OB internal
input bool           InpAlertPush       = false;           // Kirim juga push notification (HP)

#define PFX "SMCLX_"
#define PFX_TREND "SMCLXTREND_label"
#define BULL  1
#define BEAR -1

struct Pivot  { double level; double last; bool crossed; int idx; bool valid; };
struct SEvent { int i; int scope; int kind; int dir; double level; int piv; };   // scope 0=internal 1=swing; kind 0=BOS 1=CHoCH
struct SZone  { int created; int scope; int bias; double top; double bottom; int src; int dead; };   // scope 0=int 1=swing 2=fvg
struct SEqual { int i; int high; double level; int piv; double pivLevel; int size; };

// data jendela (indeks 0 = bar tertua)
int      N;
double   O[], H[], L[], C[], ATR[], PH[], PL[];
datetime T[];
SEvent   g_ev[];
SZone    g_ob[];
SZone    g_fvg[];
SEqual   g_eq[];
int      g_inTrend[], g_swTrend[];
double   g_tTop, g_tBot;
datetime g_tTopTime, g_tBotTime, g_tBarTime;
int      g_tBarIdx;
datetime g_lastBarTime = 0;
datetime g_alertFrom   = 0;
double   g_emaFast[], g_emaSlow[];
int      g_hFast = INVALID_HANDLE, g_hSlow = INVALID_HANDLE;
bool     g_emaPending = false;
int      g_lastTrend = 0;

//+------------------------------------------------------------------+
int OnInit()
{
   IndicatorSetString(INDICATOR_SHORTNAME, "SMC LuxAlgo (port)");
   SetIndexBuffer(0, g_emaFast, INDICATOR_DATA);
   SetIndexBuffer(1, g_emaSlow, INDICATOR_DATA);
   ArraySetAsSeries(g_emaFast, false);
   ArraySetAsSeries(g_emaSlow, false);
   PlotIndexSetDouble(0, PLOT_EMPTY_VALUE, EMPTY_VALUE);
   PlotIndexSetDouble(1, PLOT_EMPTY_VALUE, EMPTY_VALUE);
   string tf = StringSubstr(EnumToString(InpEMATF), 7);
   PlotIndexSetString(0, PLOT_LABEL, StringFormat("EMA%d %s", InpEMAFast, tf));
   PlotIndexSetString(1, PLOT_LABEL, StringFormat("EMA%d %s", InpEMASlow, tf));
   if(InpShowEMA)
   {
      g_hFast = iMA(_Symbol, InpEMATF, InpEMAFast, 0, MODE_EMA, PRICE_CLOSE);
      g_hSlow = iMA(_Symbol, InpEMATF, InpEMASlow, 0, MODE_EMA, PRICE_CLOSE);
      if(g_hFast == INVALID_HANDLE || g_hSlow == INVALID_HANDLE) return INIT_FAILED;
   }
   else
   {
      PlotIndexSetInteger(0, PLOT_DRAW_TYPE, DRAW_NONE);
      PlotIndexSetInteger(1, PLOT_DRAW_TYPE, DRAW_NONE);
   }
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   ObjectsDeleteAll(0, PFX);
   ObjectDelete(0, PFX_TREND);
   if(g_hFast != INVALID_HANDLE) IndicatorRelease(g_hFast);
   if(g_hSlow != INVALID_HANDLE) IndicatorRelease(g_hSlow);
   ChartRedraw();
}

//+------------------------------------------------------------------+
// EMA timeframe tren: nilai dari bar TF tren terakhir yang SUDAH close saat bar chart close
// (sama dengan aturan bias obc_strategy: EMA50 vs EMA200 bar M15 terakhir yang sudah close).
//+------------------------------------------------------------------+
bool FillEMA(const int rates_total, const datetime &time[], const int from)
{
   int    p    = PeriodSeconds(_Period);
   int    ptf  = PeriodSeconds(InpEMATF);
   datetime t0 = time[from] - (datetime)(2 * ptf);
   datetime t1 = time[rates_total - 1] + (datetime)p;
   datetime tt[];
   double   f[], s[];
   if(BarsCalculated(g_hFast) <= 0 || BarsCalculated(g_hSlow) <= 0) return false;
   int n1 = CopyTime(_Symbol, InpEMATF, t0, t1, tt);
   int n2 = CopyBuffer(g_hFast, 0, t0, t1, f);
   int n3 = CopyBuffer(g_hSlow, 0, t0, t1, s);
   if(n1 <= 0 || n1 != n2 || n1 != n3) return false;
   int k = 0;
   for(int i = from; i < rates_total; i++)
   {
      datetime target = time[i] + (datetime)p - (datetime)ptf;     // bar TF tren yang close ≤ close bar ini
      while(k + 1 < n1 && tt[k + 1] <= target) k++;
      if(tt[k] > target) { g_emaFast[i] = EMPTY_VALUE; g_emaSlow[i] = EMPTY_VALUE; continue; }
      g_emaFast[i] = f[k];
      g_emaSlow[i] = s[k];
   }
   return true;
}

void DrawTrendLabel(const int idx)
{
   ObjectDelete(0, PFX_TREND);
   if(!InpShowTrendLabel || !InpShowEMA || g_emaFast[idx] == EMPTY_VALUE || g_emaSlow[idx] == EMPTY_VALUE) return;
   bool bull = g_emaFast[idx] > g_emaSlow[idx];
   string tf = StringSubstr(EnumToString(InpEMATF), 7);
   string txt = StringFormat("Trend %s: %s  (EMA%d %s EMA%d)  →  hanya %s", tf, bull ? "BULLISH" : "BEARISH",
                             InpEMAFast, bull ? ">" : "<", InpEMASlow, bull ? "BUY" : "SELL");
   ObjectCreate(0, PFX_TREND, OBJ_LABEL, 0, 0, 0);
   ObjectSetInteger(0, PFX_TREND, OBJPROP_CORNER, CORNER_LEFT_UPPER);
   ObjectSetInteger(0, PFX_TREND, OBJPROP_XDISTANCE, 10);
   ObjectSetInteger(0, PFX_TREND, OBJPROP_YDISTANCE, 22);
   ObjectSetString(0, PFX_TREND, OBJPROP_TEXT, txt);
   ObjectSetString(0, PFX_TREND, OBJPROP_FONT, "Arial Bold");
   ObjectSetInteger(0, PFX_TREND, OBJPROP_FONTSIZE, 10);
   ObjectSetInteger(0, PFX_TREND, OBJPROP_COLOR, bull ? InpSwingBullColor : InpSwingBearColor);
   ObjectSetInteger(0, PFX_TREND, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, PFX_TREND, OBJPROP_HIDDEN, true);
}

//+------------------------------------------------------------------+
template<typename Tp> void Push(Tp &arr[], const Tp &v) { int k = ArraySize(arr); ArrayResize(arr, k + 1, 256); arr[k] = v; }

void ComputeATR()
{
   ArrayResize(ATR, N);
   double tr[];
   ArrayResize(tr, N);
   for(int i = 0; i < N; i++)
   {
      ATR[i] = EMPTY_VALUE;
      tr[i] = (i == 0) ? H[i] - L[i] : MathMax(H[i] - L[i], MathMax(MathAbs(H[i] - C[i-1]), MathAbs(L[i] - C[i-1])));
   }
   if(N < 200) return;
   double s = 0;
   for(int i = 0; i < 200; i++) s += tr[i];
   ATR[199] = s / 200.0;
   for(int i = 200; i < N; i++) ATR[i] = (tr[i] + 199.0 * ATR[i-1]) / 200.0;
}

void ComputeLegs(const int size, int &leg[])
{
   ArrayResize(leg, N);
   int state = 0;
   for(int i = 0; i < N; i++)
   {
      if(i >= size)
      {
         double hh = H[i], ll = L[i];
         for(int k = i - size + 1; k <= i; k++) { hh = MathMax(hh, H[k]); ll = MathMin(ll, L[k]); }
         if(H[i-size] > hh)      state = 0;   // bearish leg (pivot high baru)
         else if(L[i-size] < ll) state = 1;   // bullish leg (pivot low baru)
      }
      leg[i] = state;
   }
}

void SetPivot(Pivot &p, const double level, const int idx)
{
   p.last = p.valid ? p.level : EMPTY_VALUE;
   p.level = level; p.crossed = false; p.idx = idx; p.valid = true;
}

bool BullMitigated(const SZone &z, const int i) { double src = (InpOBMitigation == MITIG_CLOSE) ? C[i] : L[i]; return src < z.bottom; }
bool BearMitigated(const SZone &z, const int i) { double src = (InpOBMitigation == MITIG_CLOSE) ? C[i] : H[i]; return src > z.top; }

void StoreOB(const Pivot &p, const int scope, const int bias, const int i, SZone &live[])
{
   int a = p.idx;
   if(i <= a) return;
   int k = a;
   for(int j = a; j < i; j++)
   {
      if(bias == BEAR) { if(PH[j] > PH[k]) k = j; }
      else             { if(PL[j] < PL[k]) k = j; }
   }
   SZone z;
   z.created = i; z.scope = scope; z.bias = bias; z.top = PH[k]; z.bottom = PL[k]; z.src = k; z.dead = -1;
   int n = ArraySize(live);
   if(n >= 100)                                   // orderBlocks.pop(): buang tertua
   {
      int oldest = live[n-1].src;  // tandai mati di daftar global
      for(int q = ArraySize(g_ob) - 1; q >= 0; q--)
         if(g_ob[q].dead < 0 && g_ob[q].scope == scope && g_ob[q].created == live[n-1].created && g_ob[q].src == oldest) { g_ob[q].dead = i; break; }
      ArrayResize(live, n - 1);
      n--;
   }
   ArrayResize(live, n + 1);
   for(int q = n; q > 0; q--) live[q] = live[q-1];
   live[0] = z;
   Push(g_ob, z);
}

void KillLiveOBs(SZone &live[], const int i)
{
   int w = 0;
   for(int r = 0; r < ArraySize(live); r++)
   {
      bool dead = (live[r].bias == BEAR) ? BearMitigated(live[r], i) : BullMitigated(live[r], i);
      if(dead)
      {
         for(int q = ArraySize(g_ob) - 1; q >= 0; q--)
            if(g_ob[q].dead < 0 && g_ob[q].scope == live[r].scope && g_ob[q].created == live[r].created && g_ob[q].src == live[r].src) { g_ob[q].dead = i; break; }
      }
      else live[w++] = live[r];
   }
   ArrayResize(live, w);
}

//+------------------------------------------------------------------+
void Compute()
{
   ArrayResize(g_ev, 0); ArrayResize(g_ob, 0); ArrayResize(g_fvg, 0); ArrayResize(g_eq, 0);
   ArrayResize(g_inTrend, N); ArrayResize(g_swTrend, N);
   ComputeATR();
   ArrayResize(PH, N); ArrayResize(PL, N);
   double cumTR = 0;
   for(int i = 0; i < N; i++)
   {
      double tr = (i == 0) ? H[i] - L[i] : MathMax(H[i] - L[i], MathMax(MathAbs(H[i] - C[i-1]), MathAbs(L[i] - C[i-1])));
      cumTR += tr;
      double vol = (InpOBFilter == FILTER_ATR) ? ATR[i] : (i > 0 ? cumTR / i : EMPTY_VALUE);
      bool hv = (vol != EMPTY_VALUE) && (H[i] - L[i]) >= 2.0 * vol;
      PH[i] = hv ? L[i] : H[i];
      PL[i] = hv ? H[i] : L[i];
   }
   int legSw[], legIn[], legEq[];
   ComputeLegs(InpSwingLen, legSw);
   ComputeLegs(InpInternalLen, legIn);
   ComputeLegs(InpEQLen, legEq);

   Pivot swHi, swLo, inHi, inLo, eqHi, eqLo;
   Pivot all[6];
   for(int q = 0; q < 6; q++) { all[q].valid = false; all[q].crossed = false; all[q].idx = -1; all[q].level = EMPTY_VALUE; all[q].last = EMPTY_VALUE; }
   swHi = all[0]; swLo = all[1]; inHi = all[2]; inLo = all[3]; eqHi = all[4]; eqLo = all[5];
   int swTrend = 0, inTrend = 0;
   g_tTop = EMPTY_VALUE; g_tBot = EMPTY_VALUE; g_tTopTime = 0; g_tBotTime = 0; g_tBarTime = 0; g_tBarIdx = 0;
   double prevInHi = EMPTY_VALUE, prevInLo = EMPTY_VALUE, prevSwHi = EMPTY_VALUE, prevSwLo = EMPTY_VALUE;
   SZone liveIn[], liveSw[];
   double cumDelta = 0;

   for(int i = 0; i < N; i++)
   {
      // updateTrailingExtremes
      if(g_tTop != EMPTY_VALUE) { if(H[i] >= g_tTop) { g_tTop = H[i]; g_tTopTime = T[i]; } }
      if(g_tBot != EMPTY_VALUE) { if(L[i] <= g_tBot) { g_tBot = L[i]; g_tBotTime = T[i]; } }

      // deleteFairValueGaps (sebelum deteksi bar ini)
      for(int q = 0; q < ArraySize(g_fvg); q++)
      {
         if(g_fvg[q].dead >= 0) continue;
         if(g_fvg[q].bias == BULL && L[i] < g_fvg[q].bottom) g_fvg[q].dead = i;
         if(g_fvg[q].bias == BEAR && H[i] > g_fvg[q].bottom) g_fvg[q].dead = i;   // perilaku asli Pine
      }

      // getCurrentStructure: swing, internal, equal
      if(i > 0)
      {
         for(int s = 0; s < 3; s++)
         {
            int size = (s == 0) ? InpSwingLen : (s == 1) ? InpInternalLen : InpEQLen;
            int cur  = (s == 0) ? legSw[i] : (s == 1) ? legIn[i] : legEq[i];
            int prv  = (s == 0) ? legSw[i-1] : (s == 1) ? legIn[i-1] : legEq[i-1];
            if(cur == prv) continue;
            int k = i - size;
            if(cur - prv == 1)   // pivot low
            {
               if(s == 2)
               {
                  if(eqLo.valid && ATR[i] != EMPTY_VALUE && MathAbs(eqLo.level - L[k]) < InpEQThreshold * ATR[i])
                  { SEqual e; e.i = i; e.high = 0; e.level = L[k]; e.piv = eqLo.idx; e.pivLevel = eqLo.level; e.size = size; Push(g_eq, e); }
                  SetPivot(eqLo, L[k], k);
               }
               else if(s == 1) SetPivot(inLo, L[k], k);
               else { SetPivot(swLo, L[k], k); g_tBot = L[k]; g_tBotTime = T[k]; g_tBarTime = T[k]; g_tBarIdx = k; }
            }
            else                 // pivot high
            {
               if(s == 2)
               {
                  if(eqHi.valid && ATR[i] != EMPTY_VALUE && MathAbs(eqHi.level - H[k]) < InpEQThreshold * ATR[i])
                  { SEqual e; e.i = i; e.high = 1; e.level = H[k]; e.piv = eqHi.idx; e.pivLevel = eqHi.level; e.size = size; Push(g_eq, e); }
                  SetPivot(eqHi, H[k], k);
               }
               else if(s == 1) SetPivot(inHi, H[k], k);
               else { SetPivot(swHi, H[k], k); g_tTop = H[k]; g_tTopTime = T[k]; g_tBarTime = T[k]; g_tBarIdx = k; }
            }
         }
      }

      // displayStructure: internal lalu swing
      for(int sc = 0; sc < 2; sc++)
      {
         bool internal = (sc == 0);
         bool bullBar = true, bearBar = true;
         if(InpConfluence)
         {
            bullBar = H[i] - MathMax(C[i], O[i]) > MathMin(C[i], O[i] - L[i]);
            bearBar = H[i] - MathMax(C[i], O[i]) < MathMin(C[i], O[i] - L[i]);
         }
         // bullish
         {
            double lvl = internal ? inHi.level : swHi.level;
            double plv = internal ? prevInHi : prevSwHi;
            bool   val = internal ? inHi.valid : swHi.valid;
            if(internal) prevInHi = val ? lvl : EMPTY_VALUE; else prevSwHi = val ? lvl : EMPTY_VALUE;
            bool extra = internal ? (inHi.valid && swHi.valid && inHi.level != swHi.level && bullBar) : true;
            bool crossed = internal ? inHi.crossed : swHi.crossed;
            bool cross = i > 0 && val && plv != EMPTY_VALUE && C[i] > lvl && C[i-1] <= plv;
            if(cross && !crossed && extra)
            {
               int trend = internal ? inTrend : swTrend;
               SEvent e; e.i = i; e.scope = sc; e.kind = (trend == BEAR) ? 1 : 0; e.dir = BULL; e.level = lvl; e.piv = internal ? inHi.idx : swHi.idx;
               Push(g_ev, e);
               if(internal) { inHi.crossed = true; inTrend = BULL; StoreOB(inHi, 0, BULL, i, liveIn); }
               else         { swHi.crossed = true; swTrend = BULL; StoreOB(swHi, 1, BULL, i, liveSw); }
            }
         }
         // bearish
         {
            double lvl = internal ? inLo.level : swLo.level;
            double plv = internal ? prevInLo : prevSwLo;
            bool   val = internal ? inLo.valid : swLo.valid;
            if(internal) prevInLo = val ? lvl : EMPTY_VALUE; else prevSwLo = val ? lvl : EMPTY_VALUE;
            bool extra = internal ? (inLo.valid && swLo.valid && inLo.level != swLo.level && bearBar) : true;
            bool crossed = internal ? inLo.crossed : swLo.crossed;
            bool cross = i > 0 && val && plv != EMPTY_VALUE && C[i] < lvl && C[i-1] >= plv;
            if(cross && !crossed && extra)
            {
               int trend = internal ? inTrend : swTrend;
               SEvent e; e.i = i; e.scope = sc; e.kind = (trend == BULL) ? 1 : 0; e.dir = BEAR; e.level = lvl; e.piv = internal ? inLo.idx : swLo.idx;
               Push(g_ev, e);
               if(internal) { inLo.crossed = true; inTrend = BEAR; StoreOB(inLo, 0, BEAR, i, liveIn); }
               else         { swLo.crossed = true; swTrend = BEAR; StoreOB(swLo, 1, BEAR, i, liveSw); }
            }
         }
      }

      // deleteOrderBlocks
      KillLiveOBs(liveIn, i);
      KillLiveOBs(liveSw, i);

      // drawFairValueGaps (timeframe chart)
      if(i >= 2)
      {
         double d = (C[i-1] - O[i-1]) / (O[i-1] * 100.0);
         cumDelta += MathAbs(d);
         double thr = InpFVGAuto ? cumDelta / i * 2.0 : 0.0;
         if(L[i] > H[i-2] && C[i-1] > H[i-2] && d > thr)
         { SZone z; z.created = i; z.scope = 2; z.bias = BULL; z.top = L[i]; z.bottom = H[i-2]; z.src = i - 1; z.dead = -1; Push(g_fvg, z); }
         if(H[i] < L[i-2] && C[i-1] < L[i-2] && -d > thr)
         { SZone z; z.created = i; z.scope = 2; z.bias = BEAR; z.top = L[i-2]; z.bottom = H[i]; z.src = i - 1; z.dead = -1; Push(g_fvg, z); }
      }

      g_inTrend[i] = inTrend;
      g_swTrend[i] = swTrend;
   }
}

//+------------------------------------------------------------------+
// Gambar
//+------------------------------------------------------------------+
int g_obj = 0;
string Nm(const string tag) { return PFX + tag + "_" + IntegerToString(g_obj++); }
long   BarSec() { return PeriodSeconds(_Period); }

void Line(const datetime t1, const double p1, const datetime t2, const double p2, const color clr, const ENUM_LINE_STYLE st, const int w = 1)
{
   string n = Nm("L");
   ObjectCreate(0, n, OBJ_TREND, 0, t1, p1, t2, p2);
   ObjectSetInteger(0, n, OBJPROP_COLOR, clr);
   ObjectSetInteger(0, n, OBJPROP_STYLE, st);
   ObjectSetInteger(0, n, OBJPROP_WIDTH, w);
   ObjectSetInteger(0, n, OBJPROP_RAY_RIGHT, false);
   ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, n, OBJPROP_HIDDEN, true);
}

void Text(const datetime t, const double p, const string txt, const color clr, const bool above, const int fs = 7)
{
   string n = Nm("T");
   ObjectCreate(0, n, OBJ_TEXT, 0, t, p);
   ObjectSetString(0, n, OBJPROP_TEXT, txt);
   ObjectSetString(0, n, OBJPROP_FONT, "Arial");
   ObjectSetInteger(0, n, OBJPROP_FONTSIZE, fs);
   ObjectSetInteger(0, n, OBJPROP_COLOR, clr);
   ObjectSetInteger(0, n, OBJPROP_ANCHOR, above ? ANCHOR_LOWER : ANCHOR_UPPER);
   ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, n, OBJPROP_HIDDEN, true);
}

void Rect(const datetime t1, const double p1, const datetime t2, const double p2, const color fill, const color border)
{
   string n = Nm("R");
   ObjectCreate(0, n, OBJ_RECTANGLE, 0, t1, p1, t2, p2);
   ObjectSetInteger(0, n, OBJPROP_COLOR, fill);
   ObjectSetInteger(0, n, OBJPROP_FILL, true);
   ObjectSetInteger(0, n, OBJPROP_BACK, true);
   ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, n, OBJPROP_HIDDEN, true);
   if(border != clrNONE)
   {
      string b = Nm("B");
      ObjectCreate(0, b, OBJ_RECTANGLE, 0, t1, p1, t2, p2);
      ObjectSetInteger(0, b, OBJPROP_COLOR, border);
      ObjectSetInteger(0, b, OBJPROP_FILL, false);
      ObjectSetInteger(0, b, OBJPROP_BACK, false);
      ObjectSetInteger(0, b, OBJPROP_SELECTABLE, false);
      ObjectSetInteger(0, b, OBJPROP_HIDDEN, true);
   }
}

void DrawAll()
{
   ObjectsDeleteAll(0, PFX);
   g_obj = 0;
   int last = N - 1;
   datetime right = T[last] + (datetime)(20 * BarSec());

   // Structure
   int lastIdx[2][2] = {{-1, -1}, {-1, -1}};   // [scope][dir bull=0 bear=1] untuk mode Present
   for(int q = 0; q < ArraySize(g_ev); q++) lastIdx[g_ev[q].scope][g_ev[q].dir == BULL ? 0 : 1] = q;
   for(int q = 0; q < ArraySize(g_ev); q++)
   {
      SEvent e = g_ev[q];
      bool show = (e.scope == 0) ? InpShowInternal : InpShowSwing;
      if(!show) continue;
      if(InpMode == MODE_PRESENT && lastIdx[e.scope][e.dir == BULL ? 0 : 1] != q) continue;
      color clr = (e.dir == BULL) ? (e.scope == 0 ? InpIntBullColor : InpSwingBullColor) : (e.scope == 0 ? InpIntBearColor : InpSwingBearColor);
      Line(T[e.piv], e.level, T[e.i], e.level, clr, e.scope == 0 ? STYLE_DASH : STYLE_SOLID, 1);
      int mid = (int)MathRound(0.5 * (e.piv + e.i));
      Text(T[mid], e.level, e.kind == 1 ? "CHoCH" : "BOS", clr, e.dir == BULL, e.scope == 0 ? 7 : 9);
   }

   // Order Blocks: N terbaru yang masih hidup per scope
   for(int sc = 0; sc < 2; sc++)
   {
      bool show = (sc == 0) ? InpShowIntOB : InpShowSwingOB;
      int  lim  = (sc == 0) ? InpIntOBCount : InpSwingOBCount;
      if(!show) continue;
      int cnt = 0;
      for(int q = ArraySize(g_ob) - 1; q >= 0 && cnt < lim; q--)
      {
         if(g_ob[q].scope != sc || g_ob[q].dead >= 0) continue;
         cnt++;
         color fill = (sc == 0) ? (g_ob[q].bias == BULL ? InpIntBullOBColor : InpIntBearOBColor)
                                : (g_ob[q].bias == BULL ? InpSwBullOBColor : InpSwBearOBColor);
         Rect(T[g_ob[q].src], g_ob[q].top, right, g_ob[q].bottom, fill, sc == 0 ? clrNONE : fill);
      }
   }

   // FVG yang masih hidup
   if(InpShowFVG)
      for(int q = 0; q < ArraySize(g_fvg); q++)
      {
         if(g_fvg[q].dead >= 0) continue;
         int i = g_fvg[q].created;
         datetime t2 = T[i] + (datetime)(InpFVGExtend * BarSec());
         Rect(T[i-1], g_fvg[q].top, t2, g_fvg[q].bottom, g_fvg[q].bias == BULL ? InpFVGBullColor : InpFVGBearColor, clrNONE);
      }

   // EQH / EQL
   if(InpShowEQ)
   {
      int lastH = -1, lastL = -1;
      for(int q = 0; q < ArraySize(g_eq); q++) { if(g_eq[q].high) lastH = q; else lastL = q; }
      for(int q = 0; q < ArraySize(g_eq); q++)
      {
         SEqual e = g_eq[q];
         if(InpMode == MODE_PRESENT && q != (e.high ? lastH : lastL)) continue;
         color clr = e.high ? InpSwingBearColor : InpSwingBullColor;
         int k = e.i - e.size;
         Line(T[e.piv], e.pivLevel, T[k], e.level, clr, STYLE_DOT, 1);
         int mid = (int)MathRound(0.5 * (e.piv + k));
         Text(T[mid], e.level, e.high ? "EQH" : "EQL", clr, e.high, 7);
      }
   }

   // Strong / Weak High-Low
   if(InpShowStrongWeak && g_tTop != EMPTY_VALUE && g_tBot != EMPTY_VALUE)
   {
      int st = g_swTrend[last];
      Line(g_tTopTime, g_tTop, right, g_tTop, InpSwingBearColor, STYLE_SOLID, 1);
      Text(right, g_tTop, st == BEAR ? "Strong High" : "Weak High", InpSwingBearColor, true, 7);
      Line(g_tBotTime, g_tBot, right, g_tBot, InpSwingBullColor, STYLE_SOLID, 1);
      Text(right, g_tBot, st == BULL ? "Strong Low" : "Weak Low", InpSwingBullColor, false, 7);
   }

   // Premium / Discount
   if(InpShowPD && g_tTop != EMPTY_VALUE && g_tBot != EMPTY_VALUE)
   {
      double t = g_tTop, b = g_tBot;
      Rect(g_tBarTime, t, T[last], 0.95 * t + 0.05 * b, InpPremiumColor, clrNONE);
      Rect(g_tBarTime, 0.525 * t + 0.475 * b, T[last], 0.525 * b + 0.475 * t, InpEquilColor, clrNONE);
      Rect(g_tBarTime, 0.95 * b + 0.05 * t, T[last], b, InpDiscountColor, clrNONE);
      Text(T[last], t, "Premium", InpPremiumColor, true, 8);
      Text(T[last], b, "Discount", InpDiscountColor, false, 8);
   }
   ChartRedraw();
}

//+------------------------------------------------------------------+
void Notify(const string msg)
{
   string m = _Symbol + " " + EnumToString(_Period) + ": " + msg;
   Alert(m);
   if(InpAlertPush) SendNotification(m);
}

void CheckAlerts()
{
   int last = N - 1;
   if(T[last] <= g_alertFrom) return;
   for(int q = ArraySize(g_ev) - 1; q >= 0 && g_ev[q].i == last; q--)
   {
      SEvent e = g_ev[q];
      bool want = (e.scope == 0) ? ((e.kind == 1 && InpAlertIntCHoCH) || (e.kind == 0 && InpAlertIntBOS)) : InpAlertSwing;
      if(want)
         Notify(StringFormat("%s %s %s @ %s", e.scope == 0 ? "Internal" : "Swing", e.dir == BULL ? "Bullish" : "Bearish",
                             e.kind == 1 ? "CHoCH" : "BOS", DoubleToString(e.level, _Digits)));
   }
   if(InpAlertOBTouch && last >= 1)
   {
      int cnt = 0;
      for(int q = ArraySize(g_ob) - 1; q >= 0 && cnt < InpIntOBCount; q--)
      {
         if(g_ob[q].scope != 0 || g_ob[q].dead >= 0) continue;
         cnt++;
         if(g_ob[q].created >= last) continue;
         double top = MathMax(g_ob[q].top, g_ob[q].bottom), bot = MathMin(g_ob[q].top, g_ob[q].bottom);
         bool inNow  = L[last] <= top && H[last] >= bot;
         bool inPrev = L[last-1] <= top && H[last-1] >= bot;
         if(inNow && !inPrev)
            Notify(StringFormat("Harga masuk %s OB internal %s–%s", g_ob[q].bias == BULL ? "Bullish" : "Bearish",
                                DoubleToString(bot, _Digits), DoubleToString(top, _Digits)));
      }
   }
   g_alertFrom = T[last];
}

//+------------------------------------------------------------------+
int OnCalculate(const int rates_total, const int prev_calculated, const datetime &time[], const double &open[],
                const double &high[], const double &low[], const double &close[], const long &tick_volume[],
                const long &volume[], const int &spread[])
{
   if(rates_total < 10) return 0;
   ArraySetAsSeries(time, false); ArraySetAsSeries(open, false); ArraySetAsSeries(high, false);
   ArraySetAsSeries(low, false);  ArraySetAsSeries(close, false);

   int lastClosed = rates_total - 2;           // bar terakhir yang sudah close
   if(time[lastClosed] == g_lastBarTime && prev_calculated > 0 && !g_emaPending) return rates_total;
   bool first = (g_lastBarTime == 0);
   g_lastBarTime = time[lastClosed];

   int start = MathMax(0, lastClosed - InpMaxBars + 1);
   N = lastClosed - start + 1;
   ArrayResize(O, N); ArrayResize(H, N); ArrayResize(L, N); ArrayResize(C, N); ArrayResize(T, N);
   for(int i = 0; i < N; i++)
   { O[i] = open[start+i]; H[i] = high[start+i]; L[i] = low[start+i]; C[i] = close[start+i]; T[i] = time[start+i]; }

   Compute();
   DrawAll();

   // EMA tren multi-timeframe
   if(InpShowEMA)
   {
      if(prev_calculated == 0)
         for(int i = 0; i < rates_total; i++) { g_emaFast[i] = EMPTY_VALUE; g_emaSlow[i] = EMPTY_VALUE; }
      g_emaPending = !FillEMA(rates_total, time, start);
      if(!g_emaPending)
      {
         DrawTrendLabel(lastClosed);
         int tr = (g_emaFast[lastClosed] == EMPTY_VALUE || g_emaSlow[lastClosed] == EMPTY_VALUE) ? 0
                  : (g_emaFast[lastClosed] > g_emaSlow[lastClosed] ? BULL : BEAR);
         if(!first && InpAlertEMACross && g_lastTrend != 0 && tr != 0 && tr != g_lastTrend)
            Notify(StringFormat("EMA%d/%d %s cross: trend %s", InpEMAFast, InpEMASlow,
                                StringSubstr(EnumToString(InpEMATF), 7), tr == BULL ? "BULLISH" : "BEARISH"));
         if(tr != 0) g_lastTrend = tr;
      }
      ChartRedraw();
   }

   if(first) g_alertFrom = T[N-1];             // jangan alert histori saat pertama dipasang
   else CheckAlerts();
   return rates_total;
}
//+------------------------------------------------------------------+
