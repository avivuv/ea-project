#!/usr/bin/env bash
# Perintah trading manual — satu-satunya perintah shell yang diizinkan untuk sesi Claude headless
# (tg_signal/scripts/manual_session.ps1). Semua aturan TRADING_PLAN dicek di tg_signal/manual_watch.py.
#   ./manual.sh brief                      brief + detail (hanya baca)
#   ./manual.sh check|start --dir ... ...  validasi / pasang watcher Entry Manual (demo)
#   ./manual.sh status                     watcher aktif + log
#   ./manual.sh stop --why "..."           hentikan watcher
#   ./manual.sh note "teks"                catat REVIEW ke jurnal Entry Manual
cd "$(dirname "$0")" || exit 1
PY=/c/laragon/bin/python/python-3.10/python.exe
cmd="$1"
case "$cmd" in
  brief)              "$PY" -m tg_signal.manual_brief --detail ;;
  check|start|status|stop) "$PY" -m tg_signal.manual_watch "$@" ;;
  note)               shift; "$PY" -m tg_signal.manual_journal event "REVIEW $*" ;;
  *) echo "pakai: ./manual.sh brief|check|start|status|stop|note"; exit 1 ;;
esac
