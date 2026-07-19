#!/usr/bin/env python3
"""
X Auto Article Thread — 1x/day article-style Japanese thread for @your-handle.
- Generates a 4-5 reply thread (5 tweets total) about AI/tech/culture.
- Posts main tweet, then replies to previous tweet sequentially.
- No image: long-form text thread is the content.
"""

import sys, os, json, random, subprocess, time, re
from typing import List, Dict, Tuple
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from x_config import cfg

SYS_PATH = os.environ.get("LAST30_SKILL_PATH", "")
LLM_BASE_URL = "http://127.0.0.1:20128/v1"
LLM_MODELS = [
    (cfg.llm_chain[0] if cfg.llm_chain else "gpt-4o-mini"),
]

TOPICS = [
    # AI / tech infrastructure
    "AI agents hype vs reality",
    "AI replacing junior developers",
    "OpenAI vs open-source models",
    "AI infrastructure layer",
    "Japan AI adoption work culture",
    "Nvidia stock bubble",
    "LLM reliability hallucination",
    "AI automation productivity",

    # Japan / work / society
    "Japanese work culture and productivity",
    "Japan startup ecosystem",
    "Tokyo tech scene",
    "remote work in Japan",
    "quiet quitting in Japan",
    "Japan aging society and automation",
    "Japanese creators and internet culture",

    # markets / macro / business
    "yen weakness and Japanese households",
    "Japan stock market reform",
    "global interest rate pivot",
    "startup funding winter",
    "tech layoffs and productivity",
    "creator economy monetization",

    # culture / internet behavior
    "attention economy burnout",
    "internet clout economy",
    "digital minimalism trend",
    "social media authenticity",
    "online communities and loneliness",
    "discipline and daily habits",

    # Japan gossip / entertainment discourse (use JP keywords for last30days)
    "日本 芸能 ゴシップ 炎上",
    "日本 文春 芸能 炎上",
    "日本 アイドル 炎上 ファン反応",
    "日本 YouTuber 炎上 反応",
    "日本 俳優 ゴシップ 事務所",
    "日本 ネット炎上 週刊誌",
    "日本 芸能界 メディア倫理",
    "日本 有名人 SNS 炎上",
]


def _get_llm_key() -> str:
    try:
        import sqlite3 as _sq
        db = _sq.connect(os.path.expanduser("~/.9router/db/data.sqlite"))
        row = db.execute("SELECT key FROM apiKeys WHERE isActive=1 ORDER BY createdAt LIMIT 1").fetchone()
        db.close()
        return row[0] if row else ""
    except Exception:
        return ""


def _parse_first_json(text: str):
    if not text:
        return None
    # direct parse
    try:
        return json.loads(text)
    except Exception:
        pass
    # fenced or embedded JSON
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    m = re.search(r"(\{\s*\"tweets\"\s*:\s*\[.*\]\s*\})", text, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    return None


def _call_llm(system: str, user: str, max_tokens: int = 1200) -> str:
    import requests
    key = _get_llm_key()
    for model in LLM_MODELS:
        try:
            r = requests.post(
                f"{LLM_BASE_URL}/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                    "max_tokens": max_tokens,
                    "temperature": 0.85,
                    "stream": False,
                },
                timeout=30,
            )
            if r.status_code == 200:
                txt = r.text
                # 9router sometimes appends data: [DONE]
                try:
                    dec = json.JSONDecoder()
                    obj, _ = dec.raw_decode(txt)
                except Exception:
                    obj = r.json()
                content = obj.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                if content:
                    print(f"LLM OK: {model}")
                    return content
            else:
                print(f"LLM [{model}] status {r.status_code}: {r.text[:120]}")
        except Exception as e:
            print(f"LLM [{model}] failed: {e}")
    return ""


JAPAN_PY = "/usr/bin/python3.12" if os.path.exists("/usr/bin/python3.12") else sys.executable


def research_topic() -> dict:
    topic = random.choice(TOPICS)
    print(f"Research: {topic}")
    try:
        r = subprocess.run(
            [JAPAN_PY, f"{SYS_PATH}/last30days.py", topic, "--emit=compact", "--max-results=4"],
            capture_output=True,
            text=True,
            timeout=100,
            cwd=SYS_PATH,
        )
        return {"topic": topic, "raw": r.stdout[:1800], "stderr": r.stderr[:300]}
    except Exception as e:
        return {"topic": topic, "raw": "", "error": str(e)}


def _fallback_thread(topic: str) -> List[str]:
    return [
        "AIはもう、ただの「便利な道具」ではない。\n\n少しずつ、仕事・思考・意思決定・創作の土台そのものになり始めている。",
        "インターネットは情報の探し方を変えた。\n\nSNSは意見の広がり方を変えた。\n\nそして今、AIは人間の働き方そのものを変えようとしている。",
        "AIの強さは、質問に答えることだけではない。\n\n文脈を整理し、要約し、コードを書き、戦略を作り、反復作業を高速で実行できる。\n\nつまり、作業の速度とスケールを変える存在だ。",
        "ただし、AIを「真実を知っている存在」だと思うのは危険だ。\n\nAIは人間のように理解しているわけではない。\n\nだから、説得力のある間違いも出す。",
        "未来は「人間 vs AI」ではない。\n\nAIを使える人間と、使えない人間の差が広がっていく。\n\nAIは魔法ではない。\nでも、考える力がある人にとっては、自分の能力を何倍にも広げるインフラになる。",
    ]


def draft_thread(research: dict) -> dict:
    topic = research.get("topic", "AI")
    raw = research.get("raw", "")
    system = (
        "You write Japanese X/Twitter threads for a sharp account. "
        "Tone: natural Japanese, concise but substantive, observant, not hype, not salesy. "
        "Audience: Japan. Topic bias: AI, tech, work culture, infrastructure, human judgment. "
        "Return ONLY valid JSON: {\"tweets\":[\"...\",\"...\",\"...\",\"...\",\"...\"]}. "
        "Write exactly 5 tweets total: main tweet + 4 replies. Each tweet must be <= 260 Japanese characters. "
        "No hashtags, no emoji, no URLs, no source links, no citations in the tweet text. "
        "Make it read like one coherent article thread."
    )
    user = f"Topic: {topic}\n\nRecent context:\n{raw}\n\nCreate the Japanese X thread now."
    out = _call_llm(system, user, max_tokens=1600)
    obj = _parse_first_json(out)
    tweets = obj.get("tweets") if isinstance(obj, dict) else None
    if isinstance(tweets, list):
        clean = []
        for t in tweets[:5]:
            t = str(t).strip().strip('"')
            t = re.sub(r"https?://\S+|www\.\S+", "", t).strip()
            t = re.sub(r"\n{3,}", "\n\n", t)
            if t and len(t) <= 280:
                clean.append(t)
        if len(clean) >= 4:
            print(f"Thread draft OK: {len(clean)} tweets")
            return {"tweets": clean[:5], "topic": topic, "source": "LLM"}
    print("Thread draft fallback")
    return {"tweets": _fallback_thread(topic), "topic": topic, "source": "fallback"}


def _latest_status_url(username=None) -> str:
    try:
        from x_stealth_browser import new_browser, close_browser, navigate_and_wait
        browser, ctx = new_browser(headless=True, use_xvfb=True, browser_type="firefox")
        page = ctx.new_page()
        if not navigate_and_wait(page, f"https://x.com/{username}", wait_ms=5000):
            close_browser(browser)
            return ""
        page.wait_for_timeout(3500)
        urls = page.evaluate('''(user) => {
            const links = [...document.querySelectorAll(`a[href*="/${user}/status/"]`)];
            return links.map(a => a.href.split('/analytics')[0].split('/photo/')[0]).filter(Boolean);
        }''', username)
        close_browser(browser)
        for u in urls:
            if "/status/" in u:
                return u
    except Exception as e:
        print(f"latest url lookup failed: {e}")
    return ""


def post_piece(text: str, reply_to_url: str = None) -> Tuple[bool, str]:
    try:
        from x_stealth_browser import post_tweet, set_default_browser_type
        try:
            set_default_browser_type("firefox")
        except Exception:
            pass
        ok, msg = post_tweet(text, reply_to_url=reply_to_url, headless=True)
        if ok and (not msg or "status/" not in msg):
            latest = _latest_status_url(cfg.handle)
            if latest:
                msg = latest
        return ok, msg
    except Exception as e:
        return False, str(e)


def main():
    os.environ["TZ"] = "Asia/Jakarta"
    try:
        time.tzset()
    except Exception:
        pass
    h = int(time.strftime("%H"))
    if h < 11 or h >= 13:
        sys.exit(0)

    start_ts = time.strftime("%Y-%m-%d %H:%M:%S")
    topic = ""
    posted = []
    status = "❌ Failed"

    try:
        research = research_topic()
        thread = draft_thread(research)
        tweets = thread["tweets"][:5]
        topic = thread["topic"]

        reply_to = None
        for i, text in enumerate(tweets, 1):
            print(f"Posting {i}/{len(tweets)} ({len(text)} chars)")
            ok, msg = post_piece(text, reply_to_url=reply_to)
            if not ok:
                status = f"❌ Failed at {i}: {msg[:50]}"
                break
            posted.append(msg)
            reply_to = msg if msg and "status/" in msg else _latest_status_url(cfg.handle)
            if i < len(tweets):
                time.sleep(random.randint(8, 18))
        else:
            status = "✅ Thread posted"
    except Exception as e:
        status = f"❌ Error: {str(e)[:60]}"

    end_ts = time.strftime("%Y-%m-%d %H:%M:%S")
    print("```")
    print("🧵 X ARTICLE THREAD")
    print("━" * 48)
    print(f"🕐 Start   : {start_ts}")
    print(f"🕑 End     : {end_ts}")
    print(f"📝 Topic   : {topic}")
    print(f"📌 Posts   : {len(posted)}")
    print(f"📤 Status  : {status}")
    if posted:
        print(f"🔗 First   : {posted[0]}")
        print(f"🔗 Last    : {posted[-1]}")
    print("━" * 48)
    print("```")


if __name__ == "__main__":
    main()
