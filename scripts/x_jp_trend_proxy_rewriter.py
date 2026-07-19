#!/usr/bin/env python3
"""
JP Trend Proxy Rewriter for @your-handle.
Scrapes Japanese trends/news through JP residential OpenVPN (tun0), generates
an original Japanese tweet via 9router, then optionally posts via existing X
cookie/browser stack WITHOUT routing the X account through the VPN.

Usage:
  python3 x_jp_trend_proxy_rewriter.py --dry-run
  python3 x_jp_trend_proxy_rewriter.py --post
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from x_config import cfg
import argparse
import html
import json
import os
import random
import re
import sqlite3
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LLM_BASE_URL = "http://127.0.0.1:20128/v1"
LLM_MODEL = (cfg.llm_chain[0] if cfg.llm_chain else "gpt-4o-mini")
BREACH = Path.home() / ".breach_proxy" / "proxy_up.sh"
OUT_JSON = Path("/tmp/x_jp_trend_proxy_last.json")

TARGET_DOMAINS = [
    "search.yahoo.co.jp",
    "news.yahoo.co.jp",
    "trends24.in",
    "api.ipify.org",
]


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def sh(cmd, timeout=60, check=False):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True, timeout=timeout, check=check)


def vpn_up(node="primary"):
    if not BREACH.exists():
        raise RuntimeError(f"proxy helper not found: {BREACH}")
    log(f"🔌 JP VPN up ({node})")
    sh(f"bash {BREACH} down >/dev/null 2>&1 || true", timeout=20)
    r = sh(f"bash {BREACH} up {node}", timeout=70)
    log((r.stdout + r.stderr).strip())
    if "CONNECTED" not in (r.stdout + r.stderr):
        raise RuntimeError("JP VPN connect failed")
    add_routes()
    ip = curl_tun("https://api.ipify.org", timeout=15).strip()
    log(f"🇯🇵 exit IP: {ip}")
    return ip


def vpn_down():
    log("🧹 JP VPN down")
    sh(f"bash {BREACH} down >/dev/null 2>&1 || true", timeout=30)
    sh("sudo rm -f /tmp/breach_proxy.pid 2>/dev/null || true", timeout=10)


def get_tun_peer():
    r = sh("ip -4 addr show tun0 2>/dev/null", timeout=10)
    m = re.search(r"peer\s+(\d+\.\d+\.\d+\.\d+)", r.stdout)
    return m.group(1) if m else None


def add_routes():
    peer = get_tun_peer()
    if not peer:
        raise RuntimeError("tun0 peer not found")
    for host in TARGET_DOMAINS:
        r = sh(f"getent ahostsv4 {host} | awk '{{print $1}}' | sort -u", timeout=10)
        ips = [x.strip() for x in r.stdout.splitlines() if x.strip()]
        for ip in ips:
            sh(f"sudo ip route replace {ip}/32 via {peer} dev tun0 2>/dev/null || true", timeout=5)
    log("🛣️ JP routes added for scrape targets")


def curl_tun(url, timeout=20):
    cmd = [
        "curl", "-s", "-L", "-m", str(timeout), "--interface", "tun0",
        "-H", "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "-H", "Accept-Language: ja,en;q=0.8",
        url,
    ]
    r = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout + 5)
    return r.stdout or ""


def clean_text(s):
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def scrape_yahoo_realtime():
    log("🔎 scrape Yahoo Realtime")
    body = curl_tun("https://search.yahoo.co.jp/realtime", timeout=20)
    items = []

    # visible trend anchors
    for t in re.findall(r'<a[^>]*href="/realtime/search[^\"]*"[^>]*>([^<]+)</a>', body):
        t = clean_text(t)
        if t and t not in items:
            items.append(t)

    # query params often contain richer current trend list
    for q in re.findall(r'/realtime/search\?p=([^&\"]+)', body):
        t = urllib.parse.unquote(q)
        t = clean_text(t)
        if t and t not in items and len(t) <= 40:
            items.append(t)

    return items[:40]


def scrape_trends24():
    log("🔎 scrape Trends24 Japan")
    body = curl_tun("https://trends24.in/japan/", timeout=20)
    items = []
    patterns = [
        r'class="trend-name"[^>]*>([^<]+)<',
        r'<a[^>]*href="/japan/[^"]*"[^>]*>([^<]+)</a>',
        r'data-trend-name="([^"]+)"',
        r'<li[^>]*>\s*<a[^>]*>([^<]+)</a>',
    ]
    for pat in patterns:
        for t in re.findall(pat, body, flags=re.S):
            t = clean_text(t)
            if t and t not in items and len(t) <= 60:
                items.append(t)
        if items:
            break
    return items[:30]


def scrape_yahoo_news():
    log("📰 scrape Yahoo News")
    body = curl_tun("https://news.yahoo.co.jp/", timeout=20)
    items = []
    patterns = [
        r'<a[^>]*href="https://news.yahoo.co.jp/pickup[^"]*"[^>]*>([^<]+)</a>',
        r'<a[^>]*href="/pickup/[^"]*"[^>]*>([^<]+)</a>',
        r'title="([^"]{10,80})"[^>]*href="https://news.yahoo.co.jp/pickup',
    ]
    for pat in patterns:
        for t in re.findall(pat, body, flags=re.S):
            t = clean_text(t)
            if t and t not in items:
                items.append(t)
    return items[:15]


def is_bad_topic(t):
    bad = ["暗号", "仮想通貨", "ビットコイン", "NFT", "エアドロ", "PR", "広告"]
    return any(b in t for b in bad)


def choose_topic(yahoo, trends24, news):
    # Prefer native X-ish trends and Yahoo realtime over hard news.
    pool = []
    for t in trends24[:20]:
        pool.append({"source": "trends24", "topic": t, "weight": 3})
    for t in yahoo[:25]:
        pool.append({"source": "yahoo_realtime", "topic": t, "weight": 2})
    for t in news[:10]:
        pool.append({"source": "yahoo_news", "topic": t, "weight": 1})

    pool = [p for p in pool if p["topic"] and not is_bad_topic(p["topic"])]
    if not pool:
        raise RuntimeError("no topic candidates")
    weighted = []
    for p in pool:
        weighted.extend([p] * p["weight"])
    return random.choice(weighted), pool[:25]


def _get_llm_key():
    try:
        conn = sqlite3.connect(os.path.expanduser("~/.9router/db/data.sqlite"))
        row = conn.execute("SELECT key FROM apiKeys WHERE isActive=1 LIMIT 1").fetchone()
        conn.close()
        return row[0] if row else ""
    except Exception:
        return ""


def generate_tweet(chosen, candidates):
    topic = chosen["topic"]
    source = chosen["source"]
    context_lines = "\n".join(f"- [{c['source']}] {c['topic']}" for c in candidates[:18])

    sys_prompt = """あなたはXで自然に伸びる日本語投稿を書く人です。トレンドをそのまま説明せず、自分の感想・視点・問いかけに変換する。

ルール:
- 日本語のみ
- 110〜180文字くらい
- 1投稿だけ。説明や引用符なし
- コピー・要約・ニュース見出しの丸写し禁止
- 誹謗中傷、断定しすぎ、炎上狙いは禁止
- ハッシュタグは最大2個。無理につけない
- 自然な日本人Xユーザーっぽい文体
- 「〜だと思う」「結局〜」「こういうの〜」など会話調OK
"""

    user_prompt = f"""今日の日本トレンド一覧:
{context_lines}

今回使う話題: {topic}
取得元: {source}

この話題から、自然に反応されやすいオリジナル投稿を1つ作って。"""

    key = _get_llm_key()
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    payload = {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.85,
        "max_tokens": 260,
        "stream": False,
    }
    last_err = None
    for model in cfg.llm_chain:
        payload["model"] = model
        try:
            r = requests.post(f"{LLM_BASE_URL}/chat/completions", headers=headers, json=payload, timeout=45)
            r.raise_for_status()
            text = r.json()["choices"][0]["message"]["content"].strip()
            text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
            text = text.strip('"').strip("'").strip()
            text = re.sub(r"\s+", " ", text)
            if text and len(text) > 10:
                if len(text) > 280:
                    text = text[:277] + "…"
                return text
        except Exception as e:
            last_err = e
            log(f"⚠️ LLM model {model} failed: {e}")

    # Deterministic fallback: still usable if router/model is slow.
    fallback_topic = chosen["topic"]
    templates = [
        f"{fallback_topic} が話題になってるけど、こういう時ほど一つの見出しだけで判断しない方がいい。流れの裏にある空気まで見ると、全然違う景色になることがある。",
        f"結局、{fallback_topic} みたいな話題って“何が起きたか”より“なぜここまで反応されたか”の方が面白い。今の日本の空気がそのまま出る。",
        f"{fallback_topic} が伸びてるのを見ると、ネットの関心って本当に一瞬で変わるなと思う。だからこそ、その瞬間の違和感を拾える人が強い。",
    ]
    log(f"⚠️ using fallback tweet after LLM failure: {last_err}")
    return random.choice(templates)


def post_to_x(tweet):
    from x_stealth_browser import post_tweet, stop_playwright
    try:
        success, url = post_tweet(tweet, headless=True, browser_type="chromium")
        return success, url
    finally:
        try:
            stop_playwright()
        except Exception:
            pass


def run(post=False, node="primary"):
    jp_ip = None
    try:
        jp_ip = vpn_up(node)
        yahoo = scrape_yahoo_realtime()
        trends24 = scrape_trends24()
        news = scrape_yahoo_news()
    finally:
        vpn_down()

    log(f"📊 yahoo={len(yahoo)} trends24={len(trends24)} news={len(news)}")
    chosen, pool = choose_topic(yahoo, trends24, news)
    log(f"🎯 chosen: [{chosen['source']}] {chosen['topic']}")
    tweet = generate_tweet(chosen, pool)
    log(f"✍️ tweet: {tweet}")

    result = {
        "time": datetime.now().isoformat(),
        "jp_ip": jp_ip,
        "chosen": chosen,
        "tweet": tweet,
        "yahoo_realtime": yahoo[:20],
        "trends24": trends24[:20],
        "yahoo_news": news[:10],
        "posted": False,
        "url": None,
    }

    if post:
        log("📤 posting to X using normal @your-handle environment (not VPN)")
        success, url = post_to_x(tweet)
        result["posted"] = bool(success)
        result["url"] = url
        if success:
            print(f"THREAD PUBLISHED\n{url}\nTweet: {tweet}")
        else:
            print(f"POST FAILED\n{url}\nTweet: {tweet}")
    else:
        print(f"DRY RUN\nTopic: {chosen['topic']}\nTweet: {tweet}")

    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    log(f"💾 saved: {OUT_JSON}")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--post", action="store_true", help="post tweet to @your-handle")
    ap.add_argument("--dry-run", action="store_true", help="generate only")
    ap.add_argument("--node", choices=["primary", "backup"], default="primary")
    args = ap.parse_args()
    run(post=args.post and not args.dry_run, node=args.node)
