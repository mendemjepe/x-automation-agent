#!/bin/bash
# Episode post worker — runs the heavy LLM + browser work in a detached process.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

export TZ="Asia/Jakarta"
source "${SCRIPT_DIR}/natsuki_env.sh"

HOUR=$(date +%H)
[ "$HOUR" -lt 6 ]  && { echo "[$(date)] skip - outside hours ($HOUR)" >> /tmp/x_episode_post_bg.log; exit 0; }
[ "$HOUR" -ge 23 ] && { echo "[$(date)] skip - outside hours ($HOUR)" >> /tmp/x_episode_post_bg.log; exit 0; }

# Guard: don't stack runs (episode waits 25-45m for 続き, so long-running)
LOCK="/tmp/x_episode_post.lock"
if [ -f "$LOCK" ]; then
    LPID=$(cat "$LOCK" 2>/dev/null)
    if [ -n "$LPID" ] && kill -0 "$LPID" 2>/dev/null; then
        echo "[$(date)] skip - worker $LPID still running" >> /tmp/x_episode_post_bg.log
        exit 0
    fi
fi

# Detach worker so cron returns instantly
setsid bash -c "
    echo \$\$ > $LOCK
    cd $SCRIPT_DIR
    LOG_FILE=\"/tmp/x_episode_post_\$(date +%Y%m%d_%H%M%S).log\"
    python3 x_episode_post.py > \"\$LOG_FILE\" 2>&1
    EXIT=\$?
    # Box output for bg log
    RESULT=\$(tail -20 \"\$LOG_FILE\" | grep -A20 '📖')
    if [ -z \"\$RESULT\" ]; then
        RESULT=\$(tail -5 \"\$LOG_FILE\")
    fi
    echo \"\$RESULT\" >> /tmp/x_episode_post_bg.log
    rm -f $LOCK
" >/dev/null 2>&1 < /dev/null &

echo "[$(date)] dispatched detached worker pid $!" >> /tmp/x_episode_post_bg.log
exit 0
