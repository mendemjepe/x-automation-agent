#!/bin/bash
# X Auto Post Tweet WORKER — runs detached (no cron budget limit).
# Dispatched by x_auto_post_wrapper.sh. Does throttle wait + post + self-deliver.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export TZ="Asia/Jakarta"
source "$(dirname "${BASH_SOURCE[0]}")/natsuki_env.sh"
export X_BROWSER="chromium"

LOCK="/tmp/x_auto_post.lock"
echo $$ > "$LOCK"
trap 'rm -f "$LOCK"' EXIT

# Cross-cron throttle: may sleep up to ~900s+ — fine here, we're detached.
source "$SCRIPT_DIR/x_throttle.sh"
x_throttle_wait "AutoPost"

LOG_FILE="/tmp/x_auto_post_$(date +%Y%m%d_%H%M%S).log"
timeout --kill-after=10 600 ${PYTHON:-python3} "$SCRIPT_DIR/x_auto_post_tweet.py" >"$LOG_FILE" 2>&1
RESULT=$?

# Mark throttle — we just posted (or tried)
x_throttle_done

# Parse the box the python script already prints (📤 Status / 🔗 First/Last / 📝 Topic).
STATUS_LINE=$(grep -oP '📤 Status\s*:\s*\K.*' "$LOG_FILE" | tail -1)
TOPIC=$(grep -oP '📝 Topic\s*:\s*\K.*' "$LOG_FILE" | tail -1)
POSTS=$(grep -oP '📌 Posts\s*:\s*\K.*' "$LOG_FILE" | tail -1)
FIRST_URL=$(grep -oP '🔗 First\s*:\s*\K.*' "$LOG_FILE" | tail -1)
LAST_URL=$(grep -oP '🔗 Last\s*:\s*\K.*' "$LOG_FILE" | tail -1)
TS=$(date '+%Y-%m-%d %H:%M:%S')

# Truth: only "Posted" if the script reported a real post. Otherwise be honest.
if echo "$STATUS_LINE" | grep -q "✅"; then
    STATUS="$STATUS_LINE"
elif [ "$RESULT" -eq 124 ]; then
    STATUS="⚠️ Nothing landed (timeout 200s)"
else
    STATUS="${STATUS_LINE:-⚠️ Nothing landed (exit $RESULT)}"
fi

source "$SCRIPT_DIR/box_helper.sh"
source "$SCRIPT_DIR/x_tg_notify.sh"
BOX=$(box "✍️ ARTICLE THREAD" \
    "🕐 Time    : $TS" \
    "📊 Status  : $STATUS" \
    "📝 Topic   : ${TOPIC:-(see log)}" \
    "📌 Posts   : ${POSTS:-0}" \
    "🔗 First   : ${FIRST_URL:-N/A}" \
    "🔗 Last    : ${LAST_URL:-N/A}")
echo "$BOX" >> /tmp/x_auto_post_bg.log
x_tg_notify "$BOX"

find /tmp -name "x_auto_post_*.log" -mtime +1 -delete 2>/dev/null
