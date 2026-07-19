#!/usr/bin/env python3
"""
X Video Repost — Download video from any tweet, repost to @your-handle with caption.
Pipeline: yt-dlp download → ffmpeg compress (if needed) → Playwright upload+post
"""
import os, sys, time, random, json, re, subprocess, base64, sqlite3, io
from datetime import datetime
from pathlib import Path

try:
    from PIL import Image
except Exception:
    Image = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from box_helper import box

CRYPTO_PATTERNS = [
    r'\b(bitcoin|crypto|btc|eth|binance|trading|airdrops|defi|nft|web3)\b',
    r'\b(ripple|solana|cardano|polkadot|doge|shiba|pepe|meme coin)\b',
]
CRYPTO_REGEX = re.compile('|'.join(CRYPTO_PATTERNS), re.IGNORECASE)

def is_crypto(text):
    return bool(CRYPTO_REGEX.search(text))


def has_hangul(text: str) -> bool:
    """Temporary Video Repost filter: skip Korean/Hangul source tweets."""
    return bool(re.search(r'[\uac00-\ud7af]', text or ''))


# Premium/confident/dominant video targeting.
# Goal: pick videos that feel elegant, composed, charismatic, high-status,
# decisive, and visually/culturally strong — not random chaos/meme trash.
PREMIUM_POSITIVE_PATTERNS = [
    r'\b(elegant|elegance|classy|luxury|luxurious|premium|high[- ]?class|high status|old money)\b',
    r'\b(confident|confidence|dominant|dominance|commanding|presence|aura|charisma|poise)\b',
    r'\b(sharp|decisive|composed|calm|controlled|unbothered|fearless|bold|assertive)\b',
    r'\b(fashion|runway|model|suit|tailored|dress|heels|watch|perfume|beauty|host|hostess)\b',
    r'\b(supercar|car|porsche|ferrari|lamborghini|mercedes|bmw|rolls|city night|skyline)\b',
    r'\b(business|founder|ceo|leader|negotiation|interview|stage|spotlight|entrance)\b',
    r'\b(gym|discipline|training|fighter|boxing|martial|dance|performance|cinematic)\b',
    r'(明日花キララ|キララ|ホスト|キャバ|銀座|歌舞伎町|美人|美女|色気|余裕|支配|圧倒|気品|上品|綺麗|強い|賢い|返し|場を支配)',
    r'(여유|지배|우아|자신감|카리스마|압도|품격|아름다움|강하다)',
    r'(优雅|自信|支配|气场|高级|漂亮|强势|从容|魅力|压迫感)',
]
PREMIUM_NEGATIVE_PATTERNS = [
    r'\b(meme|shitpost|cringe|fail|prank|drama|beef|rage bait|ratio|giveaway)\b',
    r'\b(fight|street fight|blood|accident|injury|dead|death|nsfw|porn|onlyfans)\b',
    r'\b(buy now|discount|sale|promo|airdrop|pump|signal|casino|bet|gambling)\b',
]
PREMIUM_POSITIVE_REGEX = re.compile('|'.join(PREMIUM_POSITIVE_PATTERNS), re.IGNORECASE)
PREMIUM_NEGATIVE_REGEX = re.compile('|'.join(PREMIUM_NEGATIVE_PATTERNS), re.IGNORECASE)


def parse_view_count(view_text: str) -> int:
    """Parse compact X view strings: 12K, 1.2M, 3 jt, 4 rb, etc."""
    if not view_text:
        return 0
    t = view_text.lower().replace(',', '.').strip()
    m = re.search(r'(\d+(?:\.\d+)?)\s*(k|rb|ribu|m|jt|juta|million)?', t)
    if not m:
        return 0
    n = float(m.group(1))
    suf = m.group(2) or ''
    if suf in ('k', 'rb', 'ribu'):
        n *= 1_000
    elif suf in ('m', 'jt', 'juta', 'million'):
        n *= 1_000_000
    return int(n)


def premium_video_score(tweet: dict) -> int:
    """Score timeline video candidates for premium confident/dominant vibe."""
    text = (tweet.get('text') or '')[:800]
    views = parse_view_count(tweet.get('views') or '')
    score = 0

    # Engagement proxy: useful, but vibe matters more than raw views.
    if views >= 1_000_000: score += 18
    elif views >= 300_000: score += 13
    elif views >= 100_000: score += 9
    elif views >= 50_000: score += 6
    elif views >= 10_000: score += 3

    pos = PREMIUM_POSITIVE_REGEX.findall(text)
    neg = PREMIUM_NEGATIVE_REGEX.findall(text)
    score += min(40, len(pos) * 8)
    score -= min(50, len(neg) * 14)

    # Prefer short, captionable posts over noisy essays.
    clean_len = len(re.sub(r'https?://\S+|@\w+', '', text).strip())
    if 20 <= clean_len <= 220:
        score += 8
    elif clean_len > 450:
        score -= 8

    # Japan / nightlife / host-culture cues get extra weight for this phase.
    if re.search(r'[\u3040-\u30ff]', text):
        score += 12
    if re.search(r'(日本|東京|大阪|渋谷|新宿|host|ホスト|キャバ|歌舞伎町|明日花|キララ|銀座)', text, re.I):
        score += 14
    return score


def should_skip_low_quality_video(tweet: dict) -> bool:
    text = tweet.get('text') or ''
    return bool(PREMIUM_NEGATIVE_REGEX.search(text))

MEDIA_DIR = "/tmp/x_video_repost"
Path(MEDIA_DIR).mkdir(exist_ok=True)

MAX_VIDEO_SIZE_MB = 80  # X limit ~512MB but keep small for speed


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def download_video(tweet_url, cookies_file=None):
    """Download video from tweet using yt-dlp"""
    yt_dlp = "yt-dlp"
    out_template = f"{MEDIA_DIR}/vid_%(id)s.%(ext)s"

    cmd = [
        yt_dlp,
        "--no-playlist",
        "-f", f"best[filesize<{MAX_VIDEO_SIZE_MB}M]/best[height<=720]",
        "--merge-output-format", "mp4",
        "-o", out_template,
        tweet_url,
        "--no-warnings",
    ]

    # Add cookies if available (for age-restricted/private)
    if cookies_file and os.path.exists(cookies_file):
        cmd.extend(["--cookies", cookies_file])

    log(f"⬇️  Downloading: {tweet_url}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            log(f"⚠️  yt-dlp stderr: {result.stderr[:200]}")
            return None
    except subprocess.TimeoutExpired:
        log("❌ Download timeout (120s)")
        return None

    # Find the downloaded file
    for f in sorted(Path(MEDIA_DIR).glob("vid_*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True):
        if time.time() - f.stat().st_mtime < 180:  # Created in last 3 min
            size_mb = f.stat().st_size / 1024 / 1024
            if 0.01 < size_mb < MAX_VIDEO_SIZE_MB:
                log(f"✅ Downloaded: {f.name} ({size_mb:.1f}MB)")
                return str(f)
            else:
                f.unlink()
                log(f"❌ File too large/small: {size_mb:.1f}MB")

    log("❌ No video file found after download")
    return None


def compress_video(input_path, max_mb=75):
    """Compress video with ffmpeg if too large"""
    size_mb = Path(input_path).stat().st_size / 1024 / 1024
    if size_mb <= max_mb:
        return input_path

    log(f"📦 Compressing {size_mb:.1f}MB → target {max_mb}MB...")
    out_path = input_path.replace(".mp4", "_compressed.mp4")

    # Calculate target bitrate based on duration
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", input_path],
        capture_output=True, text=True
    )
    try:
        duration = float(probe.stdout.strip())
        target_bitrate = int((max_mb * 8 * 1024) / duration * 0.9)  # 90% of target
        target_bitrate = max(target_bitrate, 200000)  # minimum 200k
    except:
        target_bitrate = 1000000

    cmd = [
        "ffmpeg", "-y", "-i", input_path,
        "-c:v", "libx264", "-preset", "veryfast", "-b:v", str(target_bitrate),
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
        out_path, "-loglevel", "error"
    ]

    try:
        subprocess.run(cmd, timeout=180, check=True)
        if os.path.exists(out_path):
            new_size = Path(out_path).stat().st_size / 1024 / 1024
            log(f"✅ Compressed: {new_size:.1f}MB")
            os.unlink(input_path)
            return out_path
    except Exception as e:
        log(f"⚠️  Compression failed: {e}")

    return input_path


def get_original_text(tweet_url):
    """Scrape original tweet text for caption rewriting using yt-dlp metadata"""
    # Strip trailing path suffixes like /analytics, /photo/1 that break yt-dlp
    tweet_url = re.sub(r'/(analytics|photo|video)(/\d+)?/?$', '', tweet_url)
    # Use yt-dlp to get tweet text without opening a browser
    try:
        result = subprocess.run(
            ["yt-dlp", "--no-playlist", "--no-download", "-j", tweet_url],
            capture_output=True, text=True, timeout=30, encoding="utf-8"
        )
        if result.returncode == 0 and result.stdout.strip():
            import json as _json
            # yt-dlp -j may emit one JSON object per line; take the first valid object
            first_line = result.stdout.strip().splitlines()[0]
            info = _json.loads(first_line)
            desc = info.get("description", "")
            if desc:
                return desc.strip()[:500]
    except Exception as e:
        log(f"⚠️  yt-dlp metadata failed: {e}")
    return ""


def _get_router_key():
    conn = sqlite3.connect(os.path.expanduser("~/.9router/db/data.sqlite"))
    cursor = conn.cursor()
    cursor.execute("SELECT key FROM apiKeys WHERE isActive=1 LIMIT 1")
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None


def _parse_openai_response_text(raw):
    raw = (raw or "").strip()
    try:
        resp, _ = json.JSONDecoder().raw_decode(raw)
    except (json.JSONDecodeError, ValueError):
        match = re.search(r'\{.*\}', raw, re.DOTALL)
        if not match:
            raise ValueError(f"Cannot parse LLM response: {raw[:200]}")
        resp = json.loads(match.group())
    if "choices" in resp and resp["choices"]:
        choice = resp["choices"][0]
        msg = choice.get("message", {})
        content = str(msg.get("content", "")).strip()
        if not content:
            content = str(msg.get("reasoning_content", "")).strip()
        return content.strip()
    return ""


def extract_video_frames(video_path, max_frames=4):
    """Extract representative frames for vision analysis."""
    frame_dir = Path(MEDIA_DIR) / "frames" / Path(video_path).stem
    frame_dir.mkdir(parents=True, exist_ok=True)
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", video_path],
            capture_output=True, text=True, timeout=20
        )
        duration = max(1.0, float((probe.stdout or "0").strip() or "0"))
    except Exception:
        duration = 12.0
    if duration <= 4:
        points = [duration / 2]
    else:
        points = [duration * p for p in (0.18, 0.38, 0.62, 0.82)][:max_frames]
    frames = []
    for idx, sec in enumerate(points, 1):
        out = frame_dir / f"frame_{idx:02d}.jpg"
        cmd = [
            "ffmpeg", "-y", "-ss", f"{sec:.2f}", "-i", video_path,
            "-frames:v", "1", "-vf", "scale='min(960,iw)':-2",
            "-q:v", "3", str(out), "-loglevel", "error"
        ]
        try:
            subprocess.run(cmd, timeout=25, check=True)
            if out.exists() and out.stat().st_size > 5000:
                frames.append(str(out))
        except Exception as e:
            log(f"⚠️  Frame extract failed @{sec:.1f}s: {e}")
    log(f"🖼️  Extracted frames: {len(frames)}")
    return frames


def _image_data_url(image_path):
    if Image:
        img = Image.open(image_path).convert("RGB")
        img.thumbnail((960, 960), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=82)
        payload = base64.b64encode(buf.getvalue()).decode()
    else:
        payload = base64.b64encode(Path(image_path).read_bytes()).decode()
    return f"data:image/jpeg;base64,{payload}"


def analyze_video_content(video_path, source_text=""):
    """Analyze sampled video frames so caption targets the actual video content."""
    frames = extract_video_frames(video_path)
    if not frames:
        return ""
    try:
        api_key = _get_router_key()
        if not api_key:
            return ""
        content = []
        for frame in frames[:4]:
            content.append({"type": "image_url", "image_url": {"url": _image_data_url(frame)}})
        content.append({"type": "text", "text": f"""Analyze these frames as a short video sequence.
Return concise Indonesian notes only, 4-6 bullet fragments max:
- what is visibly happening
- people/objects/setting
- mood, social context, power dynamic
- what detail should the X caption target
Do not invent facts not visible. Source tweet text for context: {source_text[:500]}"""})
        import requests
        r = requests.post(
            "http://127.0.0.1:20128/v1/chat/completions",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            json={
                "model": (cfg.llm_chain[0] if cfg.llm_chain else "gpt-4o-mini"),
                "messages": [{"role": "user", "content": content}],
                "temperature": 0.25,
                "max_tokens": 220,
            },
            timeout=35,
        )
        r.encoding = "utf-8"
        analysis = _parse_openai_response_text(r.text)
        analysis = re.sub(r'\s+', ' ', analysis).strip()
        if analysis:
            log(f"👁️  Video analysis: {analysis[:220]}...")
        return analysis[:900]
    except Exception as e:
        log(f"⚠️  Video vision analysis failed: {e}")
        return ""


def cleanup_video_analysis_assets(video_path):
    frame_dir = Path(MEDIA_DIR) / "frames" / Path(video_path).stem
    try:
        if frame_dir.exists():
            for f in frame_dir.glob("*.jpg"):
                f.unlink(missing_ok=True)
            frame_dir.rmdir()
    except Exception:
        pass


def _caption_language_ok(content, target_lang):
    """Guard against mixed-language video captions."""
    clean = re.sub(r'https?://\S+', '', content or '')
    ja_kana = len(re.findall(r'[\u3040-\u30ff]', clean))
    ko = len(re.findall(r'[\uac00-\ud7af]', clean))
    han = len(re.findall(r'[\u4e00-\u9fff\u3400-\u4dbf]', clean))
    arabic = len(re.findall(r'[\u0600-\u06ff]', clean))
    latin_words = len(re.findall(r'\b[A-Za-z]{3,}\b', clean))
    if target_lang == "English":
        return (ja_kana + ko + han + arabic) <= 2
    if target_lang == "Japanese":
        return ja_kana >= 2 and ko == 0 and arabic == 0 and latin_words <= 1
    if target_lang == "Korean":
        return ko >= 3 and ja_kana == 0 and arabic == 0 and latin_words <= 1
    if target_lang == "Chinese (Simplified)":
        return han >= 4 and ja_kana == 0 and ko == 0 and arabic == 0 and latin_words <= 1
    return True


def condense_caption(original_text, source_url, video_analysis=""):
    """Write a premium/confident/dominant video caption from visual analysis first, source text second."""
    # Strip any t.co links from original text
    original_text = re.sub(r'https?://t\.co/\S+', '', original_text or '').strip()
    visual_context = (video_analysis or '').strip()
    if not original_text and not visual_context:
        return ""
    try:
        import requests
        api_key = _get_router_key()
        if not api_key:
            return original_text[:100]

        # --- Japanese caption mode ---
        # Source video can be any non-Hangul language; caption/context is always Japanese.
        LANG_POOL = [
            ("Japanese", "日本語", 1.00),
        ]
        names  = [l[0] for l in LANG_POOL]
        labels = {l[0]: l[1] for l in LANG_POOL}
        weights = [l[2] for l in LANG_POOL]
        target_lang = random.choices(names, weights=weights, k=1)[0]
        target_label = labels[target_lang]
        log(f"🌏 Caption target language: {target_lang} ({target_label})")

        prompt = f"""Write a short premium video caption WRITTEN IN {target_lang}.

Use VISUAL ANALYSIS as the primary truth. Use source tweet text only as supporting context.
The caption must target what the video is actually showing: gesture, expression, setting, mood, power dynamic, timing, status, or social context.

Target vibe:
- menawan, elegan, lugas, dominan, penuh kepercayaan diri
- read the power dynamic, not just describe the video
- sharp observation; sounds like someone who watched and understood the moment
- controlled and classy; no hype, no cringe, no meme tone
- no hashtags, no emoji, no quotes, no explanation

Output ONE line only in the target language. Never mix languages. No translation line.

Good example:
余裕は声量ではなく、間の取り方に出る。

VISUAL ANALYSIS:
{visual_context or '(none)'}

SOURCE TWEET TEXT:
{original_text or '(none)'}

Output ONLY the caption in {target_lang}."""

        r = requests.post(
            "http://127.0.0.1:20128/v1/chat/completions",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            json={
                "model": (cfg.llm_chain[0] if cfg.llm_chain else "gpt-4o-mini"),
                "messages": [
                    {"role": "system", "content": f"You write premium confident video captions in {target_lang} ({target_label}). Style: elegant, direct, dominant, substantive, controlled, high-status. Read the power dynamic and social context. No hype, no hashtags, no emoji, no explanation. Output ONE line only, entirely in {target_lang}. Never mix languages; never add translations."},
                    {"role": "user", "content": prompt}
                ],
                "temperature": 0.72,
                "max_tokens": 140,
            },
            timeout=15,
        )
        # the router sends UTF-8 but requests mis-guesses latin-1 → mojibake on
        # non-Latin text (e.g. Japanese 久保建英). Force UTF-8 before .text.
        r.encoding = "utf-8"
        raw = r.text.strip()
        try:
            # the router appends a stray "data: [DONE]" after the JSON object, so a
            # plain json.loads throws "Extra data". raw_decode reads the first
            # valid object and ignores trailing junk.
            resp, _ = json.JSONDecoder().raw_decode(raw)
        except (json.JSONDecodeError, ValueError):
            import re as _re
            match = _re.search(r'\{.*\}', raw, _re.DOTALL)
            if match:
                resp = json.loads(match.group())
            else:
                raise ValueError(f"Cannot parse LLM response: {raw[:200]}")

        content = ""
        if "choices" in resp and resp["choices"]:
            choice = resp["choices"][0]
            msg = choice.get("message", {})
            content = str(msg.get("content", "")).strip()
            if not content:
                content = str(msg.get("reasoning_content", "")).strip()
        content = content.strip('"').strip("'").strip()
        content = content.split("\n")[0].strip()
        # Guard: caption harus substantive. Kalau LLM balikin kosong / cuma
        # URL / 1-2 huruf (sisa unicode-drop CJK), JANGAN post itu — fallback
        # ke teks asli yang udah kebukti utuh.
        import re as _re2
        meaningful = _re2.sub(r'https?://\S+|@\w+|[\s\W_]+', '', content)
        if len(meaningful) < 8:
            log(f"⚠️  Caption degenerate ({content!r}), fallback ke teks asli")
            return original_text[:100]
        if not _caption_language_ok(content, target_lang):
            log(f"⚠️  Caption mixed-language ({target_lang}: {content!r}), posting video with no caption")
            return ""
        return content[:180]
    except Exception as e:
        log(f"⚠️  LLM caption failed: {e}")
        return original_text[:100]


def post_video(tweet_url, video_path, caption=""):
    """Post video to @your-handle via stealth browser engine"""
    from x_stealth_browser import post_tweet

    log(f"📤 Posting video to @your-handle...")
    
    # Use post_tweet with video_path — stealth browser handles everything
    success, result = post_tweet(caption, video_path=video_path, headless=True)
    
    if not success:
        log(f"❌ Post failed: {result}")
        return False, None
    
    # result is either URL or error message
    if result and '/status/' in str(result):
        log(f"✅ Posted: {result}")
        return True, result
    else:
        log(f"✅ Post submitted (URL unknown)")
        return True, None


def repost_video(source_url, caption=None):
    """Full pipeline: download video from tweet → auto-rewrite caption → repost → delete video"""
    start = time.time()
    results = {"downloaded": False, "posted": False, "video_path": None, "post_url": None, "caption": None}

    # Step 1: Download video
    video_path = download_video(source_url)
    if not video_path:
        log("❌ Cannot proceed without video")
        ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        box("🎬 VIDEO REPOST", {
            "🕐 Time": ts,
            "📊 Status": "❌ Download Failed",
            "🔗 Source": source_url,
        })
        return results

    results["downloaded"] = True
    results["video_path"] = video_path

    # Step 2: Compress if needed
    video_path = compress_video(video_path)

    # Step 3: Analyze downloaded video frames, then auto-write caption from visual context
    video_analysis = ""
    if caption is None:
        log("📝 Fetching original tweet text...")
        original_text = get_original_text(source_url)
        if original_text:
            log(f"📝 Original: {original_text[:80]}...")
        else:
            log("⚠️  No original text found")
            original_text = ""

        log("👁️  Analyzing video frames for real context...")
        video_analysis = analyze_video_content(video_path, original_text)
        if not video_analysis:
            log("⚠️  No video analysis available, falling back to source text only")

        caption = condense_caption(original_text, source_url, video_analysis)
        log(f"✏️  Condensed: {caption}")
    results["caption"] = caption

    # Step 4: Post to @your-handle
    success, post_url = post_video(source_url, video_path, caption)
    results["posted"] = success
    results["post_url"] = post_url

    # Step 5: Delete video file after posting (success or fail)
    try:
        if results["video_path"]:
            cleanup_video_analysis_assets(results["video_path"])
        if results["video_path"] and os.path.exists(results["video_path"]):
            os.unlink(results["video_path"])
            log(f"🗑️  Video deleted: {results['video_path']}")
        # Also clean compressed version if different
        compressed = results["video_path"].replace(".mp4", "_compressed.mp4")
        if os.path.exists(compressed):
            os.unlink(compressed)
    except Exception as e:
        log(f"⚠️  Delete failed: {e}")

    elapsed = time.time() - start
    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    status = "✅ Posted" if success else "❌ Post Failed"
    box("🎬 VIDEO REPOST", {
        "🕐 Time": ts,
        "📊 Status": status,
        "🔗 Source": source_url,
        "✏️  Caption": caption[:50] if caption else "(none)",
        "📤 Post": post_url or "N/A",
        "⏱️  Elapsed": f"{elapsed:.0f}s",
    })

    # Exit with error code if post failed (so wrapper reports correctly)
    if not success:
        sys.exit(1)

    return results


def filter_video_candidates(video_tweets, processed, label="timeline"):
    """Apply shared filters/scoring for home timeline and search fallback."""
    already_processed = [t for t in video_tweets if t["url"] in processed]
    new_tweets = [t for t in video_tweets if t["url"] not in processed]
    if already_processed:
        log(f"  ⏭️ Already processed filtered ({label}): {len(already_processed)}")
    filtered = []
    for t in new_tweets:
        text = t.get("text", "")
        if is_crypto(text):
            log(f"  ⏭️ Crypto filtered ({label}): {text[:50]}...")
            continue
        if has_hangul(text):
            log(f"  ⏭️ Hangul/Korean filtered ({label}): {text[:50]}...")
            continue
        if should_skip_low_quality_video(t):
            log(f"  ⏭️ Low-quality filtered ({label}): {text[:50]}...")
            continue
        t["premium_score"] = premium_video_score(t)
        t["source_label"] = label
        filtered.append(t)
    return sorted(filtered, key=lambda x: x.get("premium_score", 0), reverse=True)


def scan_search_video_fallback(processed):
    """Fallback when home timeline has no usable videos.
    Search gives a wider global non-Hangul video pool; captions remain Japanese."""
    from x_stealth_browser import load_cookies
    from playwright.sync_api import sync_playwright
    from urllib.parse import quote

    query = 'filter:native_video min_faves:5000 -filter:replies'
    url = f"https://x.com/search?q={quote(query)}&src=typed_query&f=top"
    log(f"🔎 Fallback search video: {query}")
    pw = None
    browser = None
    try:
        pw = sync_playwright().start()
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
        )
        load_cookies(context)
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(6000)
        for _ in range(10):
            page.mouse.wheel(0, 1000)
            page.wait_for_timeout(1200)
        video_tweets = page.evaluate("""
        () => {
            const articles = document.querySelectorAll('article');
            const results = [];
            articles.forEach(el => {
                const innerText = el.innerText || '';
                if (innerText.includes('Membalas') || innerText.includes('Kutipan')) return;
                const hasVideo = el.querySelector('[data-testid="videoPlayer"]') ||
                                 el.querySelector('video') ||
                                 el.querySelector('[aria-label*="Play"]') ||
                                 el.querySelector('[d*="M11.5"]');
                if (!hasVideo) return;
                const link = el.querySelector('a[href*="/status/"]');
                if (!link) return;
                let href = link.getAttribute('href');
                if (!href.startsWith('http')) href = 'https://x.com' + href;
                const viewLink = el.querySelector('a[href*="/analytics"]');
                const views = viewLink ? viewLink.innerText.trim() : '';
                const textEl = el.querySelector('[lang]') || el;
                const text = textEl.innerText || '';
                results.push({url: href, views: views, text: text.substring(0, 300)});
            });
            return results;
        }
        """)
        context.close(); browser.close(); pw.stop(); pw = None
        usable = filter_video_candidates(video_tweets, processed, label="search")
        log(f"📊 Search fallback found {len(video_tweets)} video tweets, {len(usable)} usable")
        return usable
    except Exception as e:
        log(f"❌ Search fallback failed: {e}")
        try:
            if pw:
                context.close(); browser.close(); pw.stop()
        except Exception:
            pass
        return []


VIDEO_SOURCE_ACCOUNTS = ["Fooootest", "F1", "Huawei", "ZeekrGlobal", "figma"]


def scan_source_accounts_fallback(processed):
    """Reliable fallback: scrape recent videos from known high-signal accounts.
    Home feed can be stale/empty; X search often renders 0 articles in headless,
    but profile pages consistently expose video articles."""
    from x_stealth_browser import load_cookies
    from playwright.sync_api import sync_playwright

    log(f"🔎 Fallback source accounts: {', '.join('@'+a for a in VIDEO_SOURCE_ACCOUNTS)}")
    pw = None
    browser = None
    all_videos = []
    try:
        pw = sync_playwright().start()
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
        )
        load_cookies(context)
        page = context.new_page()
        for account in VIDEO_SOURCE_ACCOUNTS:
            try:
                page.goto(f"https://x.com/{account}", wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(4500)
                for _ in range(4):
                    page.mouse.wheel(0, 1000)
                    page.wait_for_timeout(800)
                rows = page.evaluate("""
                () => {
                    const articles = document.querySelectorAll('article');
                    const results = [];
                    articles.forEach(el => {
                        const innerText = el.innerText || '';
                        if (innerText.includes('Membalas') || innerText.includes('Kutipan')) return;
                        const hasVideo = el.querySelector('[data-testid="videoPlayer"]') ||
                                         el.querySelector('video') ||
                                         el.querySelector('[aria-label*="Play"]') ||
                                         el.querySelector('[d*="M11.5"]');
                        if (!hasVideo) return;
                        const link = el.querySelector('a[href*="/status/"]');
                        if (!link) return;
                        let href = link.getAttribute('href');
                        if (!href.startsWith('http')) href = 'https://x.com' + href;
                        const viewLink = el.querySelector('a[href*="/analytics"]');
                        const views = viewLink ? viewLink.innerText.trim() : '';
                        const textEl = el.querySelector('[lang]') || el;
                        const text = textEl.innerText || '';
                        results.push({url: href, views: views, text: text.substring(0, 300)});
                    });
                    return results;
                }
                """)
                log(f"  @{account}: {len(rows)} videos")
                for r in rows:
                    r["fallback_account"] = account
                all_videos.extend(rows)
            except Exception as e:
                log(f"  ⚠️ @{account} scan failed: {e}")
                continue
        context.close(); browser.close(); pw.stop(); pw = None
        usable = filter_video_candidates(all_videos, processed, label="account")
        log(f"📊 Account fallback found {len(all_videos)} video tweets, {len(usable)} usable")
        return usable
    except Exception as e:
        log(f"❌ Account fallback failed: {e}")
        try:
            if pw:
                context.close(); browser.close(); pw.stop()
        except Exception:
            pass
        return []


def auto_video_repost():
    """Auto mode: scan timeline for tweets with video → fallback search → repost"""
    from x_stealth_browser import load_cookies, new_browser
    from playwright.sync_api import sync_playwright

    STATE_FILE = "/tmp/x_video_repost_state.json"
    try:
        with open(STATE_FILE) as f:
            state = json.load(f)
    except:
        state = {"processed": [], "last_run": None}

    processed = set(state.get("processed", []))

    log("🔍 Scanning timeline for video tweets...")

    pw = None
    browser = None
    try:
        pw = sync_playwright().start()
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
        )
        load_cookies(context)
        page = context.new_page()
        page.goto("https://x.com/home", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(4000)

        # Scroll deeper to load more video candidates. 3x was too shallow and
        # often returned only 0-1 videos, causing "Nothing landed" even when
        # the wider feed had usable videos.
        for _ in range(8):
            page.mouse.wheel(0, 800)
            page.wait_for_timeout(1500)

        # Find tweets with video indicators
        video_tweets = page.evaluate("""
        () => {
            const articles = document.querySelectorAll('article');
            const results = [];
            articles.forEach(el => {
                const innerText = el.innerText || '';
                // Skip replies/quotes
                if (innerText.includes('Membalas') || innerText.includes('Kutipan')) return;
                // Check for video indicator (play button, video thumbnail)
                const hasVideo = el.querySelector('[data-testid="videoPlayer"]') ||
                                 el.querySelector('video') ||
                                 el.querySelector('[aria-label*="Play"]') ||
                                 el.querySelector('[d*="M11.5"]'); // SVG play icon path
                if (!hasVideo) return;
                const link = el.querySelector('a[href*="/status/"]');
                if (!link) return;
                let href = link.getAttribute('href');
                if (!href.startsWith('http')) href = 'https://x.com' + href;
                // Get view count
                const viewLink = el.querySelector('a[href*="/analytics"]');
                const views = viewLink ? viewLink.innerText.trim() : '';
                // Get text content for filtering
                const textEl = el.querySelector('[lang]') || el;
                const text = textEl.innerText || '';
                results.push({url: href, views: views, text: text.substring(0, 300)});
            });
            return results;
        }
        """)

        context.close()
        browser.close()
        pw.stop()
        pw = None

    except Exception as e:
        log(f"❌ Timeline scan failed: {e}")
        try:
            if pw:
                context.close()
                browser.close()
                pw.stop()
        except:
            pass
        return None

    # Filter home timeline first. If empty/stale, fall back to X video search.
    new_tweets = filter_video_candidates(video_tweets, processed, label="timeline")
    log(f"📊 Timeline found {len(video_tweets)} video tweets, {len(new_tweets)} usable")
    if not new_tweets:
        log("🔁 Timeline empty/stale — trying account fallback")
        new_tweets = scan_source_accounts_fallback(processed)
    if not new_tweets:
        log("🔁 Account fallback empty — trying X search fallback")
        new_tweets = scan_search_video_fallback(processed)

    if not new_tweets:
        log("⏭️  No usable premium/confident video tweets after timeline+search, skipping")
        return None

    # Pick from top-scored candidates with weighted randomness so it is not too deterministic.
    top = new_tweets[:min(6, len(new_tweets))]
    weights = [max(1, t.get("premium_score", 0) + 10) for t in top]
    target = random.choices(top, weights=weights, k=1)[0]
    log("🏆 Top video candidates:")
    for i, cand in enumerate(top[:3], 1):
        log(f"  {i}. score={cand.get('premium_score',0)} views={cand.get('views','?')} text={cand.get('text','')[:70]}...")
    log(f"🎯 Selected: {target['url']} (views: {target['views']} score={target.get('premium_score',0)})")

    # Repost it
    result = repost_video(target["url"])

    # Save state
    processed.add(target["url"])
    state["processed"] = list(processed)[-100:]
    state["last_run"] = datetime.now().isoformat()
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)

    return result


if __name__ == "__main__":
    if "--auto" in sys.argv:
        # Time gate: 06:00-23:00 WIB
        import os as _os, time as _time
        _os.environ["TZ"] = "Asia/Jakarta"
        _time.tzset()
        hour = int(datetime.now().strftime("%H"))
        if hour < 6 or hour >= 23:
            sys.exit(0)
        result = auto_video_repost()
        if result is None:
            sys.exit(2)  # no usable video / skipped; not a success, not a hard failure
    elif len(sys.argv) >= 2 and sys.argv[1] != "--auto":
        source = sys.argv[1]
        caption = sys.argv[2] if len(sys.argv) > 2 else None
        repost_video(source, caption)
    else:
        print("Usage:")
        print("  python3 x_video_repost.py <tweet_url> [caption]  — repost specific tweet")
        print("  python3 x_video_repost.py --auto                 — auto-scan timeline & repost")
        sys.exit(1)
