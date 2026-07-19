#!/usr/bin/env bash
# JP trend scraper/rewrite/poster for @your-handle.
# Scrapes via JP residential IP, posts from normal @your-handle environment.
set -euo pipefail

export TZ=Asia/Jakarta
LOG="/tmp/x_jp_trend_proxy_rewriter_$(date +%Y%m%d_%H%M%S).log"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$SCRIPT_DIR/x_jp_trend_proxy_rewriter.py"

# Avoid overlap
LOCK="/tmp/x_jp_trend_proxy_rewriter.lock"
exec 9>"$LOCK"
if ! flock -n 9; then
  exit 0
fi

# Default is dry-run unless first arg is --post
MODE="${1:---dry-run}"

python3 -u "$SCRIPT" "$MODE" 2>&1 | tee "$LOG"
