#!/bin/bash
# x_human_gate.sh — gerbang "jam manusia" + jitter acak untuk semua aktivitas X @your-handle
#
# Tujuan: bikin pola aktivitas terlihat seperti manusia, bukan bot 24 jam.
#   1. Hanya aktif 06:00–23:00 WIB (Asia/Jakarta)
#   2. Jitter acak 0–N detik sebelum eksekusi (hindari menit bulat :00/:30)
#   3. Skip acak (kadang manusia memang tidak buka X di slot itu)
#
# Usage: x_human_gate.sh <max_jitter_seconds> <skip_chance_percent> -- <command...>
# Exit 0 + no output = slot dilewati (no_agent cron tetap diam, tidak spam)

set -euo pipefail
export TZ="Asia/Jakarta"

MAX_JITTER="${1:-180}"
SKIP_CHANCE="${2:-0}"
shift 2
[ "${1:-}" = "--" ] && shift

HOUR=$(date +%H)
HOUR=$((10#$HOUR))   # strip leading zero

# Gerbang jam: aktif 06:00–22:59 WIB (jam 23 sudah "mau tidur")
if [ "$HOUR" -lt 6 ] || [ "$HOUR" -ge 23 ]; then
    # Di luar jam manusia → diam total
    exit 0
fi

# Skip acak (variasi natural — manusia tidak selalu aktif tiap slot)
if [ "$SKIP_CHANCE" -gt 0 ]; then
    ROLL=$((RANDOM % 100))
    if [ "$ROLL" -lt "$SKIP_CHANCE" ]; then
        exit 0
    fi
fi

# Jitter acak: tunda 0..MAX_JITTER detik supaya tidak pernah di menit bulat
if [ "$MAX_JITTER" -gt 0 ]; then
    JIT=$((RANDOM % (MAX_JITTER + 1)))
    sleep "$JIT"
fi

# Jalankan perintah aslinya
exec "$@"
