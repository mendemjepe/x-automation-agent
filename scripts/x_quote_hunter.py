#!/usr/bin/env python3
"""
X Quote Hunter -> AUTO QUOTE TWEET (from @your-handle)
For: @your-handle
Scope: For You timeline, skip crypto & geo-tag Indonesia
Action: Post quote tweets directly using @your-handle session
Interval: Every 30 minutes
Uses: x_stealth_browser.py (CloakBrowser with fresh cookies)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from x_config import cfg
import json
import time
import random
import re
import sys
import os
from datetime import datetime
from pathlib import Path

# Import stealth browser functions
from x_stealth_browser import (
    post_tweet,
    get_tweet_views_detail,
    get_timeline_tweets,
    search_tweets,
    check_cookie_health,
)

# Browser type for anti-detection: 'chromium', 'firefox', 'webkit'
# Firefox recommended for X — different TLS/canvas fingerprint
BROWSER_TYPE = os.environ.get("BROWSER_TYPE", "firefox")

# Auto-post mode: post directly without draft approval
DRAFT_MODE = False

# Module-level run counters so the SIGALRM deadline handler can emit an
# ACCURATE per-run summary even when main() exits early via os._exit().
quote_count = 0
reply_count = 0

# Telegram config (for reporting only)
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = "1039204485"

# LLM config for contextual quote tweets
# LLM model chain (configure via LLM_CHAIN / config.json)
LLM_API_URL = os.environ.get("LLM_API_URL", "http://127.0.0.1:20128/v1")
LLM_API_KEY = None  # fetched from 9router DB
LLM_MODEL = os.environ.get("LLM_MODEL", (cfg.llm_chain[0] if cfg.llm_chain else "gpt-4o-mini"))

def _get_llm_key():
    """Get API key from 9router SQLite DB"""
    import sqlite3
    try:
        conn = sqlite3.connect(os.path.expanduser("~/.9router/db/data.sqlite"))
        cursor = conn.cursor()
        cursor.execute("SELECT key FROM apiKeys WHERE isActive=1 LIMIT 1")
        row = cursor.fetchone()
        conn.close()
        if row:
            return row[0]
    except Exception as e:
        print(f"⚠️ Failed to get API key: {e}")
    return None

# Fallback chain for LLM calls (max 3 models for speed)
LLM_MODELS = [
    cfg.llm_chain[0] if cfg.llm_chain else "gpt-4o-mini",
    "virtuals/google-gemini-3-5-flash",    # external fallback
]

# Config
MAX_INTERACTIONS_PER_RUN = 1  # Total interactions per run - keep it 1 for stability
MAX_QUOTE_TWEETS_PER_RUN = 1  # Max quote tweets per run
MAX_REPLIES_PER_RUN = 0       # No replies (quote-only mode)
MIN_VIEWS_THRESHOLD = 50000    # Minimum view count to engage (50k)
ENABLE_VIEW_SCRAPE = False     # DISABLED: terlalu lambat (buka browser baru per tweet), boros 20-30s/tweet

# Output format functions for box header style
import unicodedata

def wcwidth(text):
    """Calculate visible width of text (emoji = 2, ascii = 1)"""
    return sum(2 if unicodedata.east_asian_width(c) in ('W','F') else 1 for c in text)

def ljust_vis(text, width):
    """Left-justify with visual width awareness"""
    v = wcwidth(text)
    return text + " " * (width - v) if v < width else text

def box_header(title, job_id, timestamp, inner_width=80):
    """Generate box header with title, job_id, timestamp"""
    lines = []
    top = "╔" + "═" * (inner_width + 2) + "═╗"
    mid = "╠" + "═" * (inner_width + 2) + "═╣"
    bot = "╚" + "═" * (inner_width + 2) + "═╝"
    # Title line
    line1 = f"║ {ljust_vis(title, inner_width)} ║"
    # Job ID and timestamp
    right_part = f"│  {job_id}  │  {timestamp}  "
    right_width = wcwidth(right_part)
    padding = inner_width - right_width - 2
    line2 = f"║{' ' * (padding + 1)}{right_part}║"
    lines.append(top)
    lines.append(line1)
    lines.append(mid)
    lines.append(line2)
    return lines, mid, bot

def box_footer(bot):
    return [bot]

def box_row(content, inner_width, mid_line=None):
    """Generate a row in the box"""
    return f"║ {ljust_vis(content, inner_width)} ║"

def box_separator(mid_line):
    return mid_line

# Indonesian detection
INDONESIAN_PATTERNS = [
    r'\b(aku|saya|kamu|lu|lo|gue|gua|dia|mereka|kita|kami)\b',
    r'\b(Indonesia|indonesia|Jakarta|Surabaya|Bandung|Bali|Medan|Jogja)\b',
    r'\b(nasi padang|sate|rendang|indomie|soto|bakso|warteg)\b',
    r'\b(anjir|bulol|baper|cewekcowok|receh|garing)\b',
    r'#\w*(Indonesia|indonesia|Jakarta|Bandung|Surabaya)\w*',
]
INDONESIAN_REGEX = re.compile('|'.join(INDONESIAN_PATTERNS), re.IGNORECASE)

# Crypto detection - skip these
CRYPTO_PATTERNS = [
    r'\$[A-Z]{2,10}',
    r'\b(Bitcoin|BTC|ETH|Ethereum|Solana|crypto|defi|nft|airdrop|trading coin)\b',
    r'\b(Whale|bullish|bearish|hold|dump|pump|token|blockchain|web3|dex)\b',
    r'\b(metamask|wallet|private key|seed phrase|gas fee|RPC)\b',
    r'\b(satoshi|halving|fork|masternode|staking|yield farm)\b',
    r'\b(XRP|Ripple|Cardano|ADA|Doge|Dogecoin|Shiba|Inu)\b',
]
CRYPTO_REGEX = re.compile('|'.join(CRYPTO_PATTERNS), re.IGNORECASE)

def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", file=sys.stderr)

def is_indonesian(text):
    """Check if text is Indonesian (skip these)"""
    if not text:
        return False
    matches = INDONESIAN_REGEX.findall(text)
    return len(matches) >= 2

def is_crypto(text):
    """Check if text is crypto-related (skip these)"""
    if not text:
        return False
    return bool(CRYPTO_REGEX.search(text))

def detect_language(text):
    """Detect language of text - returns lang code"""
    if not text:
        return "en"
    
    # Korean (Hangul) — check first, no overlap with CJK Han
    kr_chars = len(re.findall(r'[\uac00-\ud7af]', text))
    if kr_chars > 3:
        return "ko"

    # Japanese — kana OR kanji. Source is lang:ja search + JP timeline,
    # so kanji-only tweets are JP not zh.
    kana_chars = len(re.findall(r'[\u3040-\u309f\u30a0-\u30ff]', text))
    if kana_chars > 2:
        return "ja"
    cn_chars = len(re.findall(r'[\u4e00-\u9fff\u3400-\u4dbf]', text))
    if cn_chars > 3:
        return "ja"  # kanji-only → JP (not zh — source is lang:ja)
    
    # Arabic
    ar_chars = len(re.findall(r'[\u0600-\u06ff]', text))
    if ar_chars > 5:
        return "ar"
    
    # Spanish
    spanish_patterns = [r'\b(que|como|esta|pero|para|con|son|los|las|del|una|por|está|tiene|hace|este|esta)\b']
    if re.search('|'.join(spanish_patterns), text.lower()) and len(text.split()) < 50:
        spanish_words = len(re.findall('|'.join(spanish_patterns), text.lower()))
        if spanish_words >= 2:
            return "es"
    
    # French
    french_patterns = [r'\b(les|des|une|pour|est|que|dans|ce|avec|pas|sur|plus|par|son|ses|tout|elle)\b']
    french_words = len(re.findall('|'.join(french_patterns), text.lower()))
    if french_words >= 2:
        return "fr"
    
    # German
    german_patterns = [r'\b(dass|ist|ein|eine|nicht|als|auch|es|an|werden|aus|noch|nur|bei|hat|oder)\b']
    german_words = len(re.findall('|'.join(german_patterns), text.lower()))
    if german_words >= 2:
        return "de"
    
    # Portuguese
    pt_patterns = [r'\b(o|que|é|um|uma|para|com|não|as|os|mas|em|seu|sua|muito|já|tudo)\b']
    pt_words = len(re.findall('|'.join(pt_patterns), text.lower()))
    if pt_words >= 2:
        return "pt"
    
    # Default to English
    return "en"

def generate_reply_draft(text, category, lang="en"):
    """Generate reply draft in the same language as the tweet (template-based, fast)"""
    templates = {
        "en": {
            "news": ["the framing here matters more than the headline", "this is less surprising than people are making it", "the context they left out changes everything", "watch what happens in the next 48 hours"],
            "sports": ["the result was decided long before today", "the stat that actually matters isn't the score", "people keep misreading what this team is doing", "this changes the dynamic for the whole season"],
            "tech": ["the launch is the easy part, retention is where it dies", "this solves a problem most people don't actually have", "the real question is who controls the data", "the gap between the demo and the product is still wide"],
            "funny": ["the fact that this needs explaining is the funniest part", "the comments will be worse than the thing itself", "whoever made this decision has a lot to answer for", "this is the kind of thing that ends careers"],
            "question": ["the answer exists but nobody wants to say it", "the framing of the question already contains the answer", "the real issue is why this keeps coming up", "most people already know the answer and are avoiding it"],
            "general": ["the actual story here is being ignored", "this changes something people haven't thought about yet", "most people will miss what this actually implies", "the downstream effects of this are underestimated"],
        },
        "ja": {
            "news": ["これは大きい 🐸", "注目に値する 📰", "シェアしとく 📢", "ブックマーク確定 📌"],
            "sports": ["最高だ ⚽", "レジェンド 🐐", "何度も見返す 🔄", "鳥肌たった 🏆"],
            "tech": ["未来きた 🤖", "思わず見た 🖥️", "革新的 ✨", "衝撃的 🚀"],
            "funny": ["吹いた 💀", "頭がバグった 🧠", "夜中に笑った 😂", "人間ってこういうことある 😂"],
            "question": ["いい質問！ 👆", "実は私も気になってた 🤔", "誰かやっと聞いた 💯", "正直私も知りたい 👀"],
            "general": ["刺さる 🎯", "こういうの需要あり ✨", "今日必要だった 💯", "その通り 💯", "正しい 🙌"],
        },
        "ko": {
            "news": ["이거 크다 🐸", "더 많은 사람이 보면 좋겠다 📰", "주목받을 자격 있다 👀", "공유한다 📢"],
            "sports": ["최고야 ⚽", "레전드 🐐", "재탕 가치 무한 🔄", "우리가 사랑하는 게임 🏆"],
            "tech": ["미래 왔어 🤖", "못 지나쳐 🖥️", "혁신적이다 ✨", "우리 지금 미래에 살고 있어 🚀"],
            "funny": ["웃기네 💀", "뇌가 뻗었어 🧠", "새벽에 웃었다 😂", "인간 참 😅"],
            "question": ["좋은 질문이야! 👆", "나도 사실 궁금했어 🤔", "누군가 물어봤어 💯", "솔직히 나도 궁금해 👀"],
            "general": ["다르다 🎯", "이것만은 해야해 ✨", "오늘 필요했어 💯", "맞아 💯", "옳다 🙌"],
        },
        "zh": {
            "news": ["这很重大 🐸", "希望更多人看到 📰", "值得关注 👀", "转发 📢"],
            "sports": ["太精彩了 ⚽", "传奇 🐐", "值得反复看 🔄", "这就是我们爱这项运动 🏆"],
            "tech": ["未来已来 🤖", "忍不住看 🖥️", "创新 ✨", "我们活在未来 🚀"],
            "funny": ["笑死 💀", "脑子宕机 🧠", "半夜笑出声 😂", "人类迷惑 😅"],
            "question": ["好问题！ 👆", "我也正好在想 🤔", "终于有人问了 💯", "说实话我也好奇 👀"],
            "general": ["戳心了 🎯", "拿这个当信号 ✨", "今天正需要 💯", "确实 💯", "说得好 🙌"],
        },
        "es": {
            "news": ["esto es enorme 🐸", "necesitamos más gente cubriendo esto 📰", "merece más atención 👀", "compartiendo con todos 📢"],
            "sports": ["escenas absolutas ⚽", "comportamiento GOAT 🐐", "valor de repetición infinito 🔄", "esto es por lo que amamos el juego 🏆"],
            "tech": ["el futuro ya llegó 🤖", "no puedo pasar de esto 🖥️", "innovador ✨", "vivimos en el futuro 🚀"],
            "funny": ["estoy gritando 💀", "esto rompió mi cerebro 🧠", "yo riéndome a las 3am 😂", "el estado absoluto de la humanidad 🤡"],
            "question": ["¡gran pregunta! 👆", "esto es exactamente lo que pensaba 🤔", "alguien finalmente lo preguntó 💯", "honestamente curioso también 👀"],
            "general": ["esto llega diferente 🎯", "toma esto como señal ✨", "necesitaba esto hoy 💯", "exactamente 💯", "predica 🙌"],
        },
        "fr": {
            "news": ["c'est énorme 🐸", "il faut plus de gens pour couvrir ça 📰", "mérite plus d'attention 👀", "je partage avec tout le monde 📢"],
            "sports": ["scènes absolues ⚽", "comportement GOAT 🐐", "valeur de rewatch infinie 🔄", "c'est pour ça qu'on aime ce jeu 🏆"],
            "tech": ["le futur est là 🤖", "je ne peux pas ignorer 🖥️", "innovant ✨", "on vit dans le futur 🚀"],
            "funny": ["je crie 💀", "ça a cassé mon cerveau 🧠", "moi qui ris à 3h du mat' 😂", "l'état absolu de l'humanité 🤡"],
            "question": ["grande question! 👆", "c'est exactement ce que je pensais 🤔", "quelqu'un afinally posé la question 💯", "honnêtement curieux aussi 👀"],
            "general": ["ça tape différemment 🎯", "prends ça comme un signe ✨", "j'avais besoin de ça aujourd'hui 💯", "exactement 💯", "prêche 🙌"],
        },
        "de": {
            "news": ["das ist riesig 🐸", "wir brauchen mehr Leute, die darüber berichten 📰", "verdient mehr Aufmerksamkeit 👀", "teile das mit allen 📢"],
            "sports": ["absolute Szenen ⚽", "GOAT-Verhalten 🐐", "Replay-Wert: unendlich 🔄", "deshalb lieben wir das Spiel 🏆"],
            "tech": ["die Zukunft ist da 🤖", "kann man nicht ignorieren 🖥️", "innovativ ✨", "wir leben in der Zukunft 🚀"],
            "funny": ["ich schreie 💀", "das hat mein Gehirn gebrochen 🧠", "ich lache um 3 Uhr nachts 😂", "der absolute Zustand der Menschheit 🤡"],
            "question": ["große Frage! 👆", "das denke ich auch gerade 🤔", "jemand hat es endlich gefragt 💯", "ehrlich gesagt neugierig 👀"],
            "general": ["das sitzt anders 🎯", "nimm das als Zeichen ✨", "brauchte ich heute 💯", "genau 💯", "predige 🙌"],
        },
        "pt": {
            "news": ["isso é enorme 🐸", "precisamos de mais pessoas cobrindo isso 📰", "merece mais atenção 👀", "compartilhando com todos 📢"],
            "sports": ["cenas absolutas ⚽", "comportamento GOAT 🐐", "valor de replay infinito 🔄", "é por isso que amamos o jogo 🏆"],
            "tech": ["o futuro chegou 🤖", "não dá pra ignorar 🖥️", "inovador ✨", "vivemos no futuro 🚀"],
            "funny": ["estou gritando 💀", "isso quebrou meu cérebro 🧠", "eu rindo às 3am 😂", "o estado absoluto da humanidade 🤡"],
            "question": ["ótima pergunta! 👆", "isso é exatamente o que eu estava pensando 🤔", "alguém finalmente perguntou 💯", "honestamente curioso também 👀"],
            "general": ["isso atinge diferente 🎯", "pegou isso como sinal ✨", "precisava disso hoje 💯", "exatamente 💯", "pregando 🙌"],
        },
        "ar": {
            "news": ["هذا كبير 🐸", "نحتاج لمزيد من التغطية 📰", "يستحق المزيد من الاهتمام 👀", "مشاركة مع الجميع 📢"],
            "sports": ["مشاهد رائعة ⚽", "سلوك GOAT 🐐", "قيمة إعادة المشاهدة: لا نهائية 🔄", "هذا ما نحب في اللعبة 🏆"],
            "tech": ["المستقبل هنا 🤖", "لا يمكنني تجاهل هذا 🖥️", "مبتكر ✨", "نحن نعيش في المستقبل 🚀"],
            "funny": ["أصيح 💀", "هذا كسر عقلي 🧠", "أضحك في الثالثة فجراً 😂", "حالة البشرية المطلقة 🤡"],
            "question": ["سؤال رائع! 👆", "هذا بالضبط ما كنت أفكر فيه 🤔", "أخيراً سأل شخص ما 💯", "بصراحة أنا أيضاً فضولي 👀"],
            "general": ["يضرب بشكل مختلف 🎯", "خذ هذا كإشارة ✨", "كنت بحاجة لهذا اليوم 💯", "تماماً صحيح 💯", "قولت الصح 🙌"],
        },
    }

    lang_templates = templates.get(lang, templates["en"])
    selected = lang_templates.get(category, lang_templates["general"])
    draft = random.choice(selected)

    text_lower = text.lower()
    if any(x in text_lower for x in ['shocking', 'wow', 'unbelievable', 'insane', '信じられない', '驚', '厉害', '최고', 'increíble']):
        draft = f"🤯 {draft}"
    elif any(x in text_lower for x in ['sad', 'cry', ' rip', 'passed away', '死了', '최애', 'triste']):
        draft = f"❤️ {draft}"
    elif any(x in text_lower for x in ['win', 'achievement', 'success', 'congrats', '勝', '축하', 'felicidades']):
        draft = f"🎉 {draft}"

    return draft


def _analyze_image(image_url, lang="en"):
    """Ask a vision-capable model what's IN the tweet image, so the quote can
    react to the actual visual content (charts, scoreboards, photos), not just
    the text. Returns a short factual description, or '' on any failure.
    Many JP/sports/entertainment tweets are image-first — text alone misses the point."""
    if not image_url:
        return ""
    import requests as _rq
    from json import JSONDecoder as _JD
    api_key = _get_llm_key()
    # Vision-capable models verified working on the gateway (Jul 2026).
    # ag/antigravity is DEAD (timeout); alibaba qwen-vl is fastest vision-OK (~340ms).
    vision_models = ["alibaba/qwen-vl-max", "cx/gpt-5.5", "virtuals/google-gemini-3-5-flash"]
    sys_prompt = ("Describe what is actually shown in this image in ONE concise factual sentence "
                  "(max 25 words). Focus on concrete content: who/what, any visible numbers, text, "
                  "charts, scores, or actions. No interpretation, no fluff.")
    for model in vision_models:
        try:
            payload = {
                "model": model,
                "messages": [{"role": "user", "content": [
                    {"type": "text", "text": sys_prompt},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ]}],
                "max_tokens": 80, "temperature": 0.4, "stream": False,
            }
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            r = _rq.post(f"{LLM_API_URL}/chat/completions", headers=headers, json=payload, timeout=12)
            if r.status_code == 200:
                obj, _ = _JD().raw_decode(r.text)
                if obj.get('choices') and obj['choices'][0].get('message'):
                    desc = (obj['choices'][0]['message'].get('content') or '').strip()
                    # Reject models that refuse / can't see images
                    low = desc.lower()
                    if desc and len(desc) > 12 and "can't view" not in low and "cannot view" not in low and "i'm sorry" not in low:
                        print(f"  🖼️ Image analyzed [{model.split('/')[-1]}]: {desc[:80]}")
                        return desc[:200]
        except Exception as e:
            print(f"  vision [{model}] failed: {e}")
            continue
    return ""

def generate_contextual_quote(text, lang="en", author="", image_url=""):
    """Generate contextual reply/quote using local LLM - CHATTY/OPINION style.
    If the tweet has an image, analyze it FIRST (vision) and fold the visual
    content into the prompt so the quote reacts to what's actually shown."""
    text_preview = text[:200].replace('\n', ' ').strip()

    # Vision pre-step: see the image before writing the comment.
    image_desc = _analyze_image(image_url, lang) if image_url else ""

    lang_prompts = {
        "en": f"You're a real person replying on X — not a bot, not a brand. Reply with 1-2 short natural sentences (max 200 chars). Say something real: a clear take, a reason, push back, or a genuine question that invites a reply — not just agreeing or hyping. Sound like normal conversation ('Exactly.', 'Fair point.', 'Makes sense.', 'That's wild.', 'Didn't expect that.' fit when natural). Match the tweet's topic register (AI/tech differs from sports/entertainment). NEVER just praise ('Nice', 'Very useful and informative') — reads as AI. Avoid stiff formal phrasing and forced slang; plain natural English beats fake idioms. No filler ('this hits', 'needed this', 'the story here', 'people don't realize'). No emoji unless it adds meaning. No hashtags. Output ONLY the reply.\n\nTweet by @{author}: {text_preview}",
        "ja": f"あなたはXで返信する実在の人物（ボット・企業ではない）。2〜4文（最大280字）で、単なる反応ではなく新しい視点を加える。明確な立場＋理由、具体例、または鋭い問い。「確かに。でも〇〇という側面もある」「それは意外。実際〇〇では逆の結果が出ている」「数字だけ見るとそうだが、文脈が違う」のような、洞察のある返信。共感だけ・称賛だけは禁止。論理的で鋭く、でも自然な会話トーン。その言語・文化に自然な言い回しで。絵文字は意味がある時のみ。ハッシュタグ禁止。返信テキストのみ出力。\\n例: '夢の会社に落ちた' -> 'その拒絶が半年の後悔を防いだ。でも本当の教訓は、選考基準があなたの価値ではなく相性だということ。次は相性を見極めろ。'\\n\\n@{author}の投稿: {text_preview}",
        "ko": f"당신은 X에서 답하는 실제 사람(봇·브랜드 아님). 자연스럽고 짧은 한 문장(120자 이내)으로 답할 것. 명확한 입장·이유·반론·또는 답을 유도하는 진짜 질문(그냥 동의·칭찬 금지). 평범한 대화처럼('맞아', '일리 있네', '그건 의외네' 등 자연스러우면 OK). 주제에 맞출 것. 공허한 칭찬('좋아요', '공감') 금지=봇처럼 보임. 딱딱한 격식체·억지 슬랭 모두 피하고, 그 언어·문화에 자연스러운 표현으로(외국풍 흉내 금지). 이모지는 의미 있을 때만. 해시태그 금지. 답변 텍스트만 출력.\n예: '드림 회사에서 거절당했다' -> '그 회사에 거절당한 게 6개월치 후회를 막았을 수도 있어'\n\n@{author}님의 트윗: {text_preview}",
        "zh": f"你是X上真实回复的人（不是机器人/品牌）。用自然简短的一句话（120字以内）回复。说清楚立场、理由、反驳、或提一个能引发回复的真问题——别只是赞同或炒热。听起来像正常对话（'确实'、'有道理'、'没想到'等自然时可用）。贴合话题。空洞赞美（'很好'、'很有用'）禁止=像机器人。避免僵硬正式措辞和硬凑俚语，用符合该语言文化的自然表达（别模仿外国腔）。有意义才用表情，不加标签。只输出回复本身。\n例: '被梦想公司拒了' -> '那家公司拒了你，可能帮你省了六个月的后悔'\n\n@{author}的推文: {text_preview}",
        "es": f"Eres una persona real respondiendo en X — no un bot. Responde con 1 frase corta y natural (máx 120 caracteres). Da una postura clara, una razón, o una pregunta genuina que invite a responder — no solo validar ni halagar. Suena como conversación normal, no formal ni con jerga forzada. Usa expresiones naturales de tu idioma y cultura (no imites un estilo extranjero). Sin frases vacías. Sin hashtags. Solo el texto de la respuesta.\nEjemplo: 'me rechazaron del trabajo soñado' -> 'ese rechazo probablemente te ahorró seis meses de arrepentimiento'\n\nTweet de @{author}: {text_preview}",
        "fr": f"Tu es une vraie personne qui répond sur X — pas un bot. Réponds avec 1 phrase courte et naturelle (max 120 caractères). Donne une position claire, une raison, ou une vraie question qui invite à répondre — pas juste valider ou féliciter. Parle comme une conversation normale, sans ton formel ni argot forcé. Utilise des tournures naturelles de ta langue et culture (n'imite pas un style étranger). Pas de phrases vides. Pas de hashtags. Juste le texte de la réponse.\nExemple: 'refusé à mon job de rêve' -> 'ce refus t'a probablement évité six mois de regrets'\n\nTweet de @{author}: {text_preview}",
        "de": f"Du bist eine echte Person, die auf X antwortet — kein Bot. Antworte mit 1 kurzen, natürlichen Satz (max 120 Zeichen). Nimm eine klare Position ein, gib einen Grund, oder stell eine echte Frage, die zum Antworten einlädt — nicht nur zustimmen oder loben. Klinge wie ein normales Gespräch, nicht steif-formell und ohne erzwungenen Slang. Nutze natürliche Wendungen deiner Sprache und Kultur (ahme keinen fremden Stil nach). Keine leeren Floskeln. Keine Hashtags. Nur der Antworttext.\nBeispiel: 'gerade von meinem Traumjob abgelehnt' -> 'diese Absage hat dir wahrscheinlich sechs Monate Reue erspart'\n\nTweet von @{author}: {text_preview}",
        "pt": f"Você é uma pessoa real respondendo no X — não um bot. Responda com 1 frase curta e natural (máx 120 caracteres). Dê uma posição clara, um motivo, ou uma pergunta genuína que convide a responder — não apenas concordar ou elogiar. Soe como conversa normal, sem tom formal nem gíria forçada. Use expressões naturais da sua língua e cultura (não imite estilo estrangeiro). Sem frases vazias. Sem hashtags. Apenas o texto da resposta.\nExemplo: 'fui rejeitado do emprego dos sonhos' -> 'essa rejeição provavelmente te poupou seis meses de arrependimento'\n\nTweet de @{author}: {text_preview}",
        "ar": f"أنت شخص حقيقي يرد على X — لست بوتاً. رد بجملة واحدة قصيرة وطبيعية (أقصى 120 حرفاً). أعطِ موقفاً واضحاً أو سبباً أو سؤالاً حقيقياً يدعو للرد — لا مجرد موافقة أو مديح. تحدث كمحادثة عادية، بلا صياغة رسمية جامدة ولا عامية مفتعلة. استخدم تعابير طبيعية للغتك وثقافتك (لا تقلد أسلوباً أجنبياً). بدون عبارات فارغة. بدون هاشتاق. فقط نص الرد.\nمثال: 'رفضوني من شغل أحلامي' -> 'هذا الرفض على الأرجح أنقذك من ستة أشهر من الندم'\n\nتغريدة @{author}: {text_preview}",
    }
    
    
    import requests, re as _re
    api_key = _get_llm_key()
    if not api_key:
        print("⚠️ No API key available")
        return None
    
    # Try each model in fallback chain
    # Fold the vision result into the user message so the text model reacts to
    # what the image SHOWS, not just the caption. The image description may be
    # English, but the final quote must stay in the tweet's target language.
    lang_names = {"en":"English", "ja":"Japanese", "ko":"Korean", "zh":"Simplified Chinese", "ar":"Arabic", "es":"Spanish", "fr":"French", "de":"German", "pt":"Portuguese"}
    target_lang_name = lang_names.get(lang, "English")
    _img_block = f"\n\nVisual context (do NOT copy its language): {image_desc}" if image_desc else ""
    user_msg = (f"Reply to this tweet with 1-2 punchy sentences (max 160 chars). "
                f"No filler. No hashtags. Output ONLY in {target_lang_name}. "
                f"Do not mix languages; do not add translation.\n\nTweet:\n{text_preview}{_img_block}")
    for model in LLM_MODELS:
        try:
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": lang_prompts.get(lang, lang_prompts["en"])},
                    {"role": "user", "content": user_msg}
                ],
                "max_tokens": 200,
                "temperature": 0.95,
                "stream": False
            }
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            
            r = requests.post(f"{LLM_API_URL}/chat/completions", headers=headers, json=payload, timeout=12)
            
            if r.status_code == 200:
                obj = r.json()
                if obj.get('choices') and obj['choices'][0].get('message'):
                    content = obj['choices'][0]['message'].get('content', '').strip()
                    content = _re.sub(r'<think>.*?</think>', '', content, flags=_re.DOTALL).strip()
                    content = content.strip().strip('"').strip("'").strip()
                    # Reject degenerate output: a quote caption must be substantive
                    # ("tegas dan berisi"). Count meaningful chars (drop URLs, @,
                    # whitespace, lone emoji). Short junk like "W" / "AI" — which is
                    # also the residue of a CJK unicode-drop — must NOT be posted.
                    content = sanitize_reply(content)
                    meaningful = _re.sub(r'https?://\S+|@\w+|[\s\W_]+', '', content)
                    if content and len(meaningful) >= 8 and _language_guard(content, lang):
                        return content[:220]
                    print(f"  ⏭️ Rejected bad-language/degenerate quote ({lang}): {content!r}")
        except Exception as e:
            print(f"LLM [{model}] failed: {e}, trying next...")
            continue
    
    print("All LLM models failed for quote generation")
    return ""

CLICHES = [
    "this hits different", "we are so back", "this is huge", "game changer",
    "let that sink in", "the future is now", "we are living in the future",
    "this is the way", "no notes", "absolute cinema", "peak", "this is gold",
    "this deserves more attention", "needed this today", "take this as a sign",
]

def _strip_emojis(s, keep=1):
    """Keep at most `keep` emoji; drop the rest."""
    emoji_re = re.compile(
        "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\u2190-\u21FF\u2B00-\u2BFF]"
    )
    found = 0
    out = []
    for ch in s:
        if emoji_re.match(ch):
            found += 1
            if found <= keep:
                out.append(ch)
        else:
            out.append(ch)
    return "".join(out)

def _script_counts(s):
    return {
        "ja_kana": len(re.findall(r'[\u3040-\u30ff]', s)),
        "ko": len(re.findall(r'[\uac00-\ud7af]', s)),
        "han": len(re.findall(r'[\u4e00-\u9fff\u3400-\u4dbf]', s)),
        "arabic": len(re.findall(r'[\u0600-\u06ff]', s)),
        "latin_words": len(re.findall(r'\b[A-Za-z]{3,}\b', re.sub(r'https?://\S+', '', s))),
    }


def _language_guard(s, lang):
    """Reject obvious mixed-language output. URLs/names are tolerated, but full
    English clauses in JP/CN/KR/AR or CJK in English get rejected."""
    c = _script_counts(s)
    if lang == "en":
        return (c["ja_kana"] + c["ko"] + c["han"] + c["arabic"]) <= 2
    if lang == "ja":
        return c["ja_kana"] >= 2 and c["ko"] == 0 and c["arabic"] == 0 and c["latin_words"] <= 1
    if lang == "ko":
        return c["ko"] >= 3 and c["ja_kana"] == 0 and c["arabic"] == 0 and c["latin_words"] <= 1
    if lang == "zh":
        return c["han"] >= 4 and c["ja_kana"] == 0 and c["ko"] == 0 and c["arabic"] == 0 and c["latin_words"] <= 1
    if lang == "ar":
        return c["arabic"] >= 5 and c["ja_kana"] == 0 and c["ko"] == 0 and c["latin_words"] <= 1
    return (c["ja_kana"] + c["ko"] + c["han"] + c["arabic"]) <= 2


def sanitize_reply(text):
    """Clean LLM output to sound more human: drop clichés, cap emoji, trim."""
    if not text:
        return text
    t = text.strip().strip('"').strip("'").strip()
    # Drop wrapping quotes/labels the model sometimes adds
    t = re.sub(r'^(reply|quote|tweet)\s*[:\-]\s*', '', t, flags=re.IGNORECASE)
    # Cap emoji at 1 (often 0 reads more human)
    t = _strip_emojis(t, keep=1)
    # Collapse whitespace
    t = re.sub(r'\s+', ' ', t).strip()
    # Reject if it's basically a cliché
    low = t.lower()
    if any(c in low for c in CLICHES) and len(t) < 40:
        return ""
    # Reject assistant-identity / refusal leaks (LLM answering as itself, not as a tweet)
    LEAK_MARKERS = [
        "i'm claude", "i am claude", "claude code", "language model", "as an ai",
        "i can't post", "i cannot post", "i can't reply", "i cannot reply",
        "i don't have access", "i do not have access", "anthropic", "openai",
        "as a text-based", "i'm an ai", "i am an ai", "i'm just a", "happy to help",
        "i'm not able to", "i am not able to", "social media platform",
    ]
    if any(m in low for m in LEAK_MARKERS):
        return ""
    return t
def detect_category(text):
    """Detect tweet category for reply style"""
    text_lower = text.lower()
    
    if any(x in text_lower for x in ['news', 'breaking', 'report', 'announcement', '公式', ' news', 'noticia']):
        return "news"
    elif any(x in text_lower for x in ['sport', 'game', 'goal', 'win', 'score', 'player', 'team', 'match', '試合', '경기', 'partido']):
        return "sports"
    elif any(x in text_lower for x in ['ai', 'tech', 'app', 'software', 'startup', 'code', 'data', ' tech', '科技']):
        return "tech"
    elif any(x in text_lower for x in ['lol', 'haha', 'funny', 'joke', 'laugh', 'comedy', 'meme', '笑', '웃', 'jaja', 'kkk']):
        return "funny"
    elif any(x in text_lower for x in ['?', 'why', 'how', 'what', 'when', 'think', '为什么', '어떻게', 'por qué']):
        return "question"
    else:
        return "general"

def _print_draft_card(pending):
    """Print a Telegram-friendly draft card to stdout (cron delivers it to thread 2)."""
    action = pending.get("action", "?").upper()
    src = (pending.get("source_text") or "").strip().replace("\n", " ")
    if len(src) > 200:
        src = src[:200] + "…"
    draft = pending.get("draft_text", "")
    author = pending.get("author", "").split("\n")[0].strip()
    url = pending.get("url", "")
    # Normalize to clean tweet permalink: strip /photo/N, /analytics, query/fragment
    import re as _re
    m = _re.search(r"(https?://(?:x|twitter)\.com/[^/]+/status/\d+)", url)
    if m:
        url = m.group(1)
    lang = pending.get("lang", "?")
    lines = [
        "📝 *DRAFT @your-handle* — menunggu approval",
        "",
        f"🎯 Aksi: *{action}*  │  🌐 {lang}",
        f"👤 Sumber: {author}",
        f"🔗 {url}",
        "",
        f"💬 Tweet asli:",
        f"> {src}",
        "",
        f"✍️ Draft balasan:",
        f"> {draft}",
        "",
        "Balas *oke* untuk posting, atau *skip* untuk batalkan.",
    ]
    print("\n".join(lines))


def get_state():
    """Load state to avoid reprocessing same tweets"""
    state_file = "/tmp/x_quote_hunter_state.json"
    if Path(state_file).exists():
        with open(state_file) as f:
            return json.load(f)
    return {"processed_urls": [], "drafts": []}

def save_state(state):
    """Save state"""
    state_file = "/tmp/x_quote_hunter_state.json"
    with open(state_file, 'w') as f:
        json.dump(state, f)

def main():
    log("Starting X Quote Hunter -> Auto Quote + Reply (@your-handle) [CloakBrowser]")
    
    state = get_state()
    processed = set(state.get("processed_urls", []))
    
    global quote_count, reply_count
    quote_count = 0
    reply_count = 0
    skipped_count = 0
    errors = []
    
    # Get timeline tweets (function creates own browser)
    log("Fetching For You timeline...")
    tweets = get_timeline_tweets(count=12, browser_type=BROWSER_TYPE)
    log(f"Fetched {len(tweets)} tweets from timeline")

    # JP SEARCH: actively search for Japanese viral tweets (recent, high engagement)
    import random as _r
    jp_queries = [
        "lang:ja min_faves:200 -is:retweet",
        "lang:ja min_faves:500 -is:retweet filter:safe",
        "lang:ja min_faves:1000 -is:retweet",
        "lang:ja #トレンド -is:retweet min_faves:300",
        "lang:ja #話題 -is:retweet min_faves:200",
        "lang:ja #人気 -is:retweet min_faves:200",
        "lang:ja #ニュース -is:retweet min_faves:300",
    ]
    jp_queries += [
        "lang:en -is:retweet min_faves:500",
        "lang:en -is:retweet min_faves:1000",
        "lang:en AI -is:retweet min_faves:200",
        "lang:en tech -is:retweet min_faves:300",
        "lang:en (viral OR insane OR breaking) -is:retweet min_faves:500",
    ]
    query = _r.choice(jp_queries)
    log(f"🔍 JP search: {query}")
    try:
        search_results = search_tweets(query, count=10, browser_type=BROWSER_TYPE)
        # Filter: only Japanese-language tweets
        jp_search = []
        for t in search_results:
            txt = t.get('text', '')
            if txt and not is_crypto(txt) and not is_indonesian(txt):
                lang = detect_language(txt)
                if lang in ('ja', 'en'):
                    jp_search.append(t)
        tweets.extend(jp_search)
        log(f"Added {len(jp_search)} JP search results (out of {len(search_results)} raw)")
    except Exception as e:
        log(f"JP search error: {e}")

    # RANDOM: shuffle all candidates so we don't always pick the first/oldest
    random.shuffle(tweets)
    log(f"🎲 Shuffled {len(tweets)} candidates (random pick)")

    for tweet in tweets:
        if (quote_count + reply_count) >= MAX_INTERACTIONS_PER_RUN:
            break

        text = tweet.get('text', '')
        url = tweet.get('url', '')
        author = tweet.get('author', '')
        image_url = tweet.get('imageUrl', '') or tweet.get('image_url', '')

        if not text or not url or url in processed:
                continue

        # Skip centang kuning (verified organization / brand account)
        if tweet.get('goldVerified'):
                skipped_count += 1
                log(f"  🟡 Skip centang kuning (org): {text[:50]}...")
                continue

        # Normalize URL: strip /analytics, /photo/N, query params, etc.
        # These suffixes break post_tweet() navigation
        url = re.sub(r'(\.com/\w+/status/\d+)(?:/analytics|/photo/\d+).*', r'\1', url)

        # Filters
        if is_crypto(text):
                skipped_count += 1
                log(f"  ⏭️ Skipped crypto: {text[:50]}...")
                continue
        if is_indonesian(text):
                skipped_count += 1
                log(f"  ⏭️ Skipped Indonesian: {text[:50]}...")
                continue

        # JP+EN dual targeting: accept ja & en, skip other languages
        lang = detect_language(text)
        # Also accept if text has meaningful CJK/kana chars even if detector returns 'en'
        jp_chars = len(re.findall(r'[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff\u3400-\u4dbf]', text))
        if jp_chars >= 5:
                lang = 'ja'
        if lang not in ('ja', 'en'):
                skipped_count += 1
                log(f"  ⏭️ Skipped non-JP/EN (lang={lang}, jp_chars={jp_chars}): {text[:50]}...")
                continue

        # View threshold check
        if ENABLE_VIEW_SCRAPE:
                views = get_tweet_views_detail(url, browser_type=BROWSER_TYPE)
                if views < MIN_VIEWS_THRESHOLD:
                    skipped_count += 1
                    log(f"  ⏭️ Skipped low views ({views:,}) < {MIN_VIEWS_THRESHOLD:,}: {text[:50]}...")
                    continue
                log(f"  ✅ Passed content filters ({views:,} views) - {text[:50]}...")
        else:
                log(f"  ✅ Passed content filters - {text[:50]}...")

        # Detect language
        lang = detect_language(text)

        # Generate contextual quote text using LLM (QUOTE-ONLY MODE)
        # Pass image_url so the LLM analyzes the tweet's image FIRST, then
        # writes a comment that reacts to the actual visual content.
        interaction_text = generate_contextual_quote(text, lang, author.split('@')[0] if '@' in author else author.split('\n')[0], image_url=image_url)

        # Skip if LLM failed (None = no fallback template)
        if not interaction_text:
                log(f"  ⏭️ Skipping — LLM failed to generate quote")
                continue

        # QUOTE-ONLY MODE - always quote, never reply
        action = "quote"

        # Respect quote limit
        if quote_count >= MAX_QUOTE_TWEETS_PER_RUN:
                break

        # --- DRAFT MODE: save candidate for approval, do NOT post ---
        if DRAFT_MODE:
                pending = {
                    "action": action,
                    "url": url,
                    "author": author,
                    "lang": lang,
                    "source_text": text[:280],
                    "draft_text": interaction_text,
                    "created_at": time.time(),
                    "job_id": "1eb1c96516fa",
                }
                with open(PENDING_FILE, "w") as f:
                    json.dump(pending, f)
                log(f"📝 DRAFT saved ({action}): {interaction_text}")
                processed.add(url)
                state["processed_urls"] = list(processed)[-100:]
                save_state(state)
                _print_draft_card(pending)
                return

        try:
                success = False
                if action == "quote":
                    log(f"Posting quote tweet ({lang}): @{author}: {text[:60]}...")
                    log(f"📝 QUOTE TEXT: {interaction_text[:200]}")
                    success, tweet_url = post_tweet(interaction_text, quote_url=url, browser_type=BROWSER_TYPE)
                    if success:
                        quote_count += 1
                        log(f"✅ Posted quote #{quote_count} -> {tweet_url}")
                else:
                    log(f"Posting reply ({lang}): @{author}: {text[:60]}...")
                    success, tweet_url = post_tweet(interaction_text, reply_to_url=url, browser_type=BROWSER_TYPE)
                    if success:
                        reply_count += 1
                        log(f"✅ Posted reply #{reply_count} -> {tweet_url}")

                if success:
                    time.sleep(2)  # Rate limit protection
                else:
                    errors.append(f"Failed to {action}: {url} — {tweet_url}")
                    log(f"  ❌ {action} failed: {tweet_url}")

        except Exception as e:
                log(f"Error posting {action}: {e}")
                errors.append(f"Error {action}: {e}")

        processed.add(url)

        # Small delay between interactions
        time.sleep(random.uniform(1, 2))

    # Report results
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    from box_helper import box
    box("🎯 QUOTE HUNTER", {
        "🕐 Time    ": timestamp,
        "📥 Fetched ": str(len(tweets)),
        "🔁 Quotes  ": str(quote_count),
        "↩️  Replies ": str(reply_count),
        "⏭️  Skip    ": str(skipped_count),
        "❌ Errors  ": str(len(errors)),
    })
    
    if errors:
        for err in errors[:3]:
            print(f"  ❌ {err[:80]}")
    
    log(f"Done! Posted {quote_count} quotes, {reply_count} replies")
    # Fresh per-run summary line for the wrapper to parse (NOT stale state file).
    print(f"SUMMARY: {{\"quotes\": {quote_count}, \"replies\": {reply_count}}}", flush=True)
    
    # Save state with counters
    state["processed_urls"] = list(processed)[-100:]
    state["quotes"] = quote_count
    state["replies"] = reply_count
    state["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_state(state)
    
    log("Done!")

if __name__ == "__main__":
    import signal
    _deadline = int(os.getenv("X_RUN_DEADLINE", "0"))
    if _deadline > 0:
        def _on_deadline(signum, frame):
            # Raising through Playwright's C driver is unreliable, and closing the
            # browser here can block until SIGKILL. Emit a fresh, ACCURATE summary
            # from the live counters, then force a clean exit. Exit code reflects
            # whether anything actually landed so the wrapper can't falsely report
            # "Posted" when the deadline hit mid-attempt with 0 posts.
            log(f"⏰ Deadline {_deadline}s reached — graceful clean exit")
            print(f"SUMMARY: {{\"quotes\": {quote_count}, \"replies\": {reply_count}}}", flush=True)
            os._exit(0 if (quote_count + reply_count) > 0 else 2)
        signal.signal(signal.SIGALRM, _on_deadline)
        signal.alarm(_deadline)
    try:
        main()
    finally:
        try:
            signal.alarm(0)
        except Exception:
            pass
        try:
            from x_stealth_browser import stop_playwright
            stop_playwright()
        except Exception:
            pass