#!/usr/bin/env python3
"""
X Episode Post — viral 話題エピソード style tweets for Natsuki.
Format: everyday situation + dramatic dialogue + cliffhanger cut
(そしたらまさかの、/ なんと、) → replies asking for continuation →
then posts the 続き (part 2) as a self-reply for double impressions.

Runs every 4-5h via Hermes cron (no_agent).
"""

import sys, os, json, random, time, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from x_config import cfg

LLM_BASE_URL = "http://127.0.0.1:20128/v1"
LLM_MODEL = (cfg.llm_chain[0] if cfg.llm_chain else "gpt-4o-mini")
STATE_FILE = "/tmp/x_episode_post_state.json"

# Scenario seeds — rotated to keep stories varied
SCENARIOS = [
    "免許センター・役所の窓口での理不尽なやり取り",
    "コンビニバイト中に遭遇した変な客",
    "電車で向かいに座った人の不思議な行動",
    "スーパーのレジで前に並んでたおばあちゃん",
    "深夜のファミレスで隣の席から聞こえた会話",
    "エレベーターに乗り合わせた親子の会話",
    "美容院で隣の席の人の衝撃的な注文",
    "タクシー運転手さんから聞いた話",
    "病院の待合室で起きた出来事",
    "居酒屋で隣のテーブルのサラリーマン",
    "新幹線で隣に座った外国人観光客",
    "マンションの隣人の謎の行動",
    "会社の面接で面接官に言われた一言",
    "郵便局・銀行の窓口での出来事",
    "小学生の甥っ子・姪っ子の天才的な一言",
    "カフェで勉強してた学生二人の会話",
    "ドラッグストアの店員さんの神対応",
    "夜のコンビニ駐車場で見た光景",
    "バスで運転手さんとおじいちゃんのやり取り",
    "回転寿司で隣の家族に起きたこと",
    "ジムの更衣室で聞こえた会話",
    "100均で店員さんに質問してた男性",
    "歯医者の受付での気まずいやり取り",
    "ラーメン屋の頑固オヤジと常連客",
    "公園でベンチに座ってたおじさんの話",
]

CLIFFHANGERS = ["そしたらまさかの、", "そしたらなんと、", "その直後、信じられないことに、", "次の瞬間、まさかの展開に、"]


def _get_llm_key() -> str:
    if cfg.llm_key:
        return cfg.llm_key
    try:
        import sqlite3 as _sq
        db = _sq.connect(os.path.expanduser("~/.9router/db/data.sqlite"))
        row = db.execute("SELECT key FROM apiKeys WHERE isActive=1 ORDER BY createdAt LIMIT 1").fetchone()
        db.close()
        return row[0] if row else ""
    except Exception:
        return ""


def _call_llm(system: str, user: str, max_tokens: int = 900) -> str:
    import requests
    key = _get_llm_key()
    try:
        r = requests.post(
            f"{LLM_BASE_URL}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={
                "model": LLM_MODEL,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "max_tokens": max_tokens,
                "temperature": 0.95,
                "stream": False,
            },
            timeout=45,
        )
        if r.status_code == 200:
            try:
                dec = json.JSONDecoder()
                obj, _ = dec.raw_decode(r.text)
            except Exception:
                obj = r.json()
            return obj.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
        print(f"LLM status {r.status_code}: {r.text[:120]}")
    except Exception as e:
        print(f"LLM failed: {e}")
    return ""


def _parse_json(text: str):
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    m = re.search(r"(\{.*\})", text, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    return None


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {"used_scenarios": []}


def save_state(state):
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(state, f)
    except Exception:
        pass


def pick_scenario(state) -> str:
    used = state.get("used_scenarios", [])
    pool = [s for s in SCENARIOS if s not in used]
    if not pool:
        pool = SCENARIOS[:]
        used = []
    sc = random.choice(pool)
    used.append(sc)
    state["used_scenarios"] = used[-15:]  # remember last 15
    return sc


def draft_episode(scenario: str) -> dict:
    cliff = random.choice(CLIFFHANGERS)
    system = (
        "あなたは日本のX(Twitter)でバズるエピソードツイートの名人です。"
        "実体験風の短い物語を書きます。特徴: 日常の場面 + 臨場感あるセリフの掛け合い + "
        "最後は続きが気になるところでカット。読者が思わずリプで続きを聞きたくなる構成。"
        "文体: 話し言葉、句読点少なめ、「」でセリフ、絵文字なし、ハッシュタグなし。"
        "返答は必ずJSONのみ: {\"main\": \"本編ツイート\", \"tsuzuki\": \"続きツイート\"}. "
        f"mainは必ず「{cliff}」で終わること。mainは100〜135文字。"
        "tsuzukiは続き(オチ)で、意外性があって笑えるか心温まる結末。120〜200文字。"
        "実在の人物名・店名は出さない。信憑性のある内容にする。"
    )
    user = f"シチュエーション: {scenario}\n\nこのシチュエーションでバズるエピソードツイートを書いてください。"
    out = _call_llm(system, user)
    obj = _parse_json(out)
    if isinstance(obj, dict) and obj.get("main") and obj.get("tsuzuki"):
        main = str(obj["main"]).strip()
        tsuzuki = str(obj["tsuzuki"]).strip()
        # sanitize
        for t in (main, tsuzuki):
            if len(t) > 270:
                return {}
        if not main.endswith(("、", "。", "…", "！", "？")):
            main += "、"
        return {"main": main, "tsuzuki": tsuzuki}
    return {}


def post_piece(text: str, reply_to_url: str = None):
    from x_stealth_browser import post_tweet, set_default_browser_type
    try:
        set_default_browser_type("chromium")
    except Exception:
        pass
    return post_tweet(text, reply_to_url=reply_to_url, headless=True)


def main():
    os.environ["TZ"] = "Asia/Jakarta"
    try:
        time.tzset()
    except Exception:
        pass
    h = int(time.strftime("%H"))
    # Post window 06:00-23:00 WIB (= 08:00-01:00 JST, prime JP hours)
    if h < 6 or h >= 23:
        print(f"skip - outside hours ({h})")
        sys.exit(0)

    state = load_state()
    scenario = pick_scenario(state)
    print(f"Scenario: {scenario}")

    episode = {}
    for attempt in range(3):
        episode = draft_episode(scenario)
        if episode:
            break
        print(f"draft retry {attempt+1}")
        time.sleep(5)

    if not episode:
        print("❌ LLM failed to draft episode")
        sys.exit(1)

    print(f"Main ({len(episode['main'])} chars): {episode['main'][:60]}...")

    ok, url = post_piece(episode["main"])
    if not ok:
        print(f"❌ Main post failed: {url}")
        sys.exit(1)
    print(f"✅ Main posted: {url}")
    save_state(state)

    # Wait 25-45 min before posting continuation — lets replies build up
    # (curiosity gap drives engagement). Detached worker keeps process alive.
    wait = random.randint(25 * 60, 45 * 60)
    print(f"⏳ Waiting {wait//60}m before 続き...")
    time.sleep(wait)

    ok2, url2 = post_piece(episode["tsuzuki"], reply_to_url=url if "status/" in str(url) else None)
    if ok2:
        print(f"✅ 続き posted: {url2}")
    else:
        print(f"⚠️ 続き failed: {url2}")

    print("```")
    print("📖 X EPISODE POST")
    print("━" * 40)
    print(f"🎬 Scenario : {scenario}")
    print(f"🔗 Main     : {url}")
    print(f"🔗 続き     : {url2 if ok2 else 'failed'}")
    print("━" * 40)
    print("```")


if __name__ == "__main__":
    main()
