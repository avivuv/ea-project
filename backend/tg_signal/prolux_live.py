"""
SMC Top-Down versi LuxAlgo di akun DEMO (magic PROLUX_MAGIC) — sama dengan `pro_live --variant lux`.
Modul terpisah agar trading.bat bisa membedakan prosesnya dari pro_live.

    python -m tg_signal.prolux_live --mode DEMO
"""
from tg_signal.pro_live import main

if __name__ == "__main__":
    main(default_variant="lux")
