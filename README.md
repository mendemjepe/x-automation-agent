# X Automation Agent

A Playwright + LLM toolkit for autonomously growing an X (Twitter) account — contextual replies, quote tweets, video reposts, original threads, trend-driven content, and weekly views tracking.

**Supports Japanese 🇯🇵 and English 🇺🇸 content out of the box.**

Everything is **config-driven** — no handles, keys, or paths are hard-coded. Clone it, drop in your cookies + config, and run.

> ⚠️ **Use responsibly.** Automating X may violate the [X Terms of Service](https://x.com/tos). This code is provided for educational and personal-automation purposes. You are solely responsible for how you use it.

---

## Features

| Script | What it does |
|--------|--------------|
| `x_stealth_browser.py` | Shared browser engine — cookie session, multi-selector fallbacks, GraphQL API search, post/reply/quote/search/timeline primitives |
| `x_reply_hunter.py` | Finds JP + EN tweets and posts concise contextual AI-generated replies |
| `x_quote_hunter.py` | Finds JP + EN tweets and posts quote-tweets with AI commentary |
| `x_timeline_draft.py` | Reads timeline candidates → drafts quote/reply content |
| `x_video_repost.py` | Downloads a video from any tweet and reposts it with a generated caption |
| `x_auto_post_tweet.py` | Research → draft → original post / thread (JP article thread, 1x/day) |
| `x_post_pin.py` | Post a tweet then pin it to the profile |
| `x_delete_post.py` | Delete a post by status ID via the UI |
| `x_jp_trend_proxy_rewriter.py` | Scrapes JP trends → rewrites → posts |
| `x_cookie_health_check.py` | Verifies the X cookie/session is still valid |
| `x_views_tracker.py` | Tracks weekly views/impression snapshots |
| `x_config.py` | Central config loader (env → `config.json` → defaults) |
| `box_helper.py` | Compact box-format console output helper |
| `*_wrapper.sh` / `*_worker.sh` | Cron-safe wrappers and detached (xvfb) workers |
| `x_tg_notify.sh`, `x_throttle.sh`, `x_human_gate.sh` | Telegram notify, cross-cron throttle, "human hours" gate |

---

## What makes this different

- **JP + EN dual targeting** — replies and quotes to both Japanese and English tweets for maximum impressions
- **LLM chain fallback** — tries models in order, first that responds wins (works with local 9Router, OpenRouter, OpenAI, or any OpenAI-compatible endpoint)
- **Auto language detection** — generates replies in the same language as the target tweet (JP reply to JP tweet, EN reply to EN tweet)
- **Chromium + Firefox support** — defaults to Firefox for anti-detection; auto-falls back to Chromium if Firefox not installed
- **Human gate** — only runs between 06:00–23:00 local time (configurable)
- **Cross-cron throttle** — prevents spam across concurrent cron jobs
- **Cookie-only auth** — no OAuth app required, just export browser cookies

---

## Setup

### 1. Install

```bash
git clone https://github.com/mendemjepe/x-automation-agent.git
cd x-automation-agent
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python3 -m playwright install firefox chromium
```

For headless server (xvfb) + video repost (yt-dlp):

```bash
sudo apt install -y xvfb
pip install yt-dlp
```

### 2. Export your X cookies

Log in to X in a browser, export cookies as JSON using [Cookie-Editor](https://chrome.google.com/webstore/detail/cookie-editor/hlkenndednhfkekhgcdicdfddnkalmdm), and save to:

```
cookies/x_cookies.json
```

The `cookies/` folder is gitignored — your session never gets committed.

### 3. Configure

```bash
cp config.example.json config.json
cp .env.example .env
```

| Setting | Env var | Meaning |
|---------|---------|---------|
| Handle | `X_HANDLE` | your handle without `@` |
| Cookie file | `X_COOKIE_FILE` | path to the exported cookie JSON |
| LLM endpoint | `LLM_BASE_URL` | any OpenAI-compatible `/v1` endpoint |
| LLM key | `LLM_API_KEY` / `LLM_API_KEY_FILE` | API key inline or from a file |
| Model chain | `LLM_CHAIN` | comma-separated fallback models, e.g. `gpt-4o-mini,gpt-3.5-turbo` |
| Telegram | `TG_BOT_TOKEN`, `TG_CHAT_ID` | optional notifications |
| Proxy | `X_PROXY_URL` | optional residential proxy for scraping |
| Headless | `X_HEADLESS` | `true`/`false` |

Verify resolved config (secrets omitted):

```bash
python3 scripts/x_config.py
```

---

## Usage

```bash
# Check session health first
python3 scripts/x_cookie_health_check.py

# Hunt and reply to JP + EN viral tweets
python3 scripts/x_reply_hunter.py

# Quote-tweet JP + EN content
python3 scripts/x_quote_hunter.py

# Post a daily JP article thread (runs 12:17 WIB slot only)
python3 scripts/x_auto_post_tweet.py

# Repost a viral video with AI caption
python3 scripts/x_video_repost.py --auto

# Delete a post by status id
python3 scripts/x_delete_post.py <status_id>
```

### Running on a schedule (cron)

The `*_wrapper.sh` scripts are cron-safe. Recommended schedule:

```cron
# Reply hunter — every 33 minutes, 06:00-23:00 WIB
*/33 * * * * PYTHON=/path/to/.venv/bin/python3 /path/to/scripts/x_reply_hunter_wrapper.sh

# Quote hunter — every 47 minutes
*/47 * * * * PYTHON=/path/to/.venv/bin/python3 /path/to/scripts/x_quote_hunter_wrapper.sh

# Video repost — every 75 minutes (3x/day)
*/75 * * * * PYTHON=/path/to/.venv/bin/python3 /path/to/scripts/x_video_repost_wrapper.sh

# Article thread — daily at 12:17 WIB
17 12 * * * PYTHON=/path/to/.venv/bin/python3 /path/to/scripts/x_auto_post_wrapper.sh
```

---

## LLM behaviour

Scripts call an OpenAI-compatible chat endpoint and walk the `LLM_CHAIN` list until one responds. Works with:

- **Local 9Router** (default `http://127.0.0.1:20128/v1`) — if no key is configured and `~/.9router/db/data.sqlite` exists, the key is read from it automatically
- **OpenRouter** (`https://openrouter.ai/api/v1`)
- **OpenAI** (`https://api.openai.com/v1`)
- Any other OpenAI-compatible endpoint

---

## Project layout

```
.
├── config.example.json
├── .env.example
├── requirements.txt
├── cookies/               # your x_cookies.json (gitignored)
└── scripts/
    ├── x_config.py
    ├── x_stealth_browser.py
    ├── x_*.py
    └── *_wrapper.sh
```

---

## License

MIT — see [LICENSE](LICENSE).
