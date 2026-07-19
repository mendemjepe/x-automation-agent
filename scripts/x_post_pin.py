#!/usr/bin/env python3
"""Post a tweet to @your-handle then pin it to profile."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from x_config import cfg
import sys, time
from x_stealth_browser import post_tweet
from x_reply_hunter import init_search_browser, close_search_browser

PINNED_TEXT = ("AI, crypto, macro, culture — the walls between them are gone. "
               "The next decade belongs to people who can read all four at once. "
               "That's what I track here, daily. No hype, no filler — just signal "
               "where they collide.")

def extract_status_id(url):
    import re
    m = re.search(r'/status/(\d+)', url or '')
    return m.group(1) if m else None

def pin_tweet(status_url):
    """Open the tweet, click caret menu, click Pin to profile, confirm."""
    b, c = init_search_browser()
    p = c.new_page()
    try:
        p.goto(status_url, timeout=30000, wait_until="domcontentloaded")
        p.wait_for_timeout(5000)
        # caret (more) menu on the main article
        caret = p.query_selector('article [data-testid="caret"]')
        if not caret:
            print("NO_CARET url:", p.url)
            p.screenshot(path="/tmp/pin_diag.png")
            return False
        caret.click()
        p.wait_for_timeout(2000)
        # menu items — find "Pin to your profile" / "Sematkan di profil Anda"
        clicked = p.evaluate("""() => {
            const items = document.querySelectorAll('[role="menuitem"]');
            for (const it of items) {
                const t = (it.innerText||'').toLowerCase();
                if (t.includes('pin') || t.includes('sematkan') || t.includes('semat')) {
                    it.click();
                    return it.innerText;
                }
            }
            return null;
        }""")
        print("menu item clicked:", repr(clicked))
        if not clicked:
            items = p.evaluate("""() => Array.from(document.querySelectorAll('[role="menuitem"]')).map(i=>i.innerText)""")
            print("menu items:", items)
            p.screenshot(path="/tmp/pin_diag.png")
            return False
        p.wait_for_timeout(2000)
        # confirm dialog
        confirmed = p.evaluate("""() => {
            const btn = document.querySelector('[data-testid="confirmationSheetConfirm"]');
            if (btn) { btn.click(); return true; }
            return false;
        }""")
        print("confirm clicked:", confirmed)
        p.wait_for_timeout(3000)
        return True
    finally:
        p.close()
        close_search_browser()

def get_latest_tweet_url():
    """Open profile, return the newest non-pinned tweet's status URL."""
    b, c = init_search_browser()
    p = c.new_page()
    try:
        p.goto(f"https://x.com/{cfg.handle}", timeout=30000, wait_until="domcontentloaded")
        p.wait_for_timeout(6000)
        url = p.evaluate(r"""
() => {
  const arts = document.querySelectorAll('article');
  for (const a of arts) {
    const t = a.innerText || '';
    // skip the currently-pinned tweet; we want the freshly posted one
    if (t.includes('Disematkan') || t.includes('Pinned') || t.includes('Tersemat')) continue;
    const link = a.querySelector('a[href*="/status/"]');
    if (link) {
      let h = link.getAttribute('href');
      if (!h.startsWith('http')) h = 'https://x.com' + h;
      return h;
    }
  }
  return '';
}
""")
        return url
    finally:
        p.close()
        close_search_browser()

def main():
    print("Posting pinned tweet...")
    ok, result = post_tweet(PINNED_TEXT, headless=True)
    print("post result:", ok, result)
    if not ok:
        print("POST_FAILED")
        return
    sid = extract_status_id(result)
    if not sid:
        # post_tweet returns /home; fetch the latest tweet from profile instead
        print("No status id in result, fetching latest tweet from profile...")
        time.sleep(5)
        latest = get_latest_tweet_url()
        print("latest tweet:", latest)
        sid = extract_status_id(latest)
    if not sid:
        print("NO_STATUS_ID — cannot pin")
        return
    url = f"https://x.com/{cfg.handle}/status/{sid}"
    print("posted:", url)
    time.sleep(4)
    pinned = pin_tweet(url)
    print("PIN_DONE:", pinned, "| URL:", url)

if __name__ == "__main__":
    main()
