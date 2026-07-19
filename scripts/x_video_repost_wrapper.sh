#!/bin/bash
# X Video Repost wrapper. Hermes cron calls this every 75 minutes (06:00-23:00 WIB window).
# Throttle wait + post = detached worker, so a long throttle sleep can't blow
# the cron budget → no false "failed".
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Time gate + exact 345-minute slot gate anchored at 06:00 WIB.
# Cron ticks every 15m; real dispatch only at:
# 06:00, 11:45, 17:30 (3x/day).
export TZ="Asia/Jakarta"
source "$(dirname "${BASH_SOURCE[0]}")/natsuki_env.sh"
HOUR=$(date +%H)
MIN=$(date +%M)
[ "$HOUR" -lt 6 ]  && exit 0
[ "$HOUR" -ge 23 ] && exit 0

NOW_MIN=$((10#$HOUR * 60 + 10#$MIN))
ANCHOR=$((6 * 60))
END=$((23 * 60))
INTERVAL=345
[ "$NOW_MIN" -lt "$ANCHOR" ] && exit 0
[ "$NOW_MIN" -ge "$END" ] && exit 0
DELTA=$((NOW_MIN - ANCHOR))
if [ $((DELTA % INTERVAL)) -ne 0 ]; then
    exit 0
fi

# Guard: don't stack runs.
LOCK="/tmp/x_video_repost.lock"
if [ -f "$LOCK" ]; then
    LPID=$(cat "$LOCK" 2>/dev/null)
    if [ -n "$LPID" ] && kill -0 "$LPID" 2>/dev/null; then
        echo "[$(date)] skip - worker $LPID still running" >> /tmp/x_video_repost_bg.log
        exit 0
    fi
fi

# Detach heavy work so cron returns instantly.
setsid bash "$SCRIPT_DIR/x_video_repost_worker.sh" >/dev/null 2>&1 < /dev/null &
echo "[$(date)] dispatched detached worker pid $!" >> /tmp/x_video_repost_bg.log
exit 0
