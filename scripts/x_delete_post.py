#!/usr/bin/env python3
"""
Delete @your-handle post(s) via Playwright UI (caret -> Delete -> confirm).
For plain retweets, UI shows "Undo repost" instead -> handles both.
Usage: x_delete_post.py <status_id> [<status_id> ...]

Robustness (fixed 2026-07-10):
  - dismiss promo "Boost postingan" sheet + <div data-testid=mask> overlay
    (they intercept pointer events -> caret click retried until timeout)
  - pick the article whose permalink MATCHES the status id (status pages
    render ancestor tweets above; first article may be an ancestor)
  - explicitly wait for the caret menu to render before reading items
"""
import json, sys, time
from playwright.sync_api import sync_playwright
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from x_config import cfg

COOKIE_FILE = cfg.cookie_file

def load_cookies():
    with open(COOKIE_FILE) as f:
        data = json.load(f)
    if isinstance(data, dict) and 'cookies' in data:
        return data['cookies']
    return data

def _dismiss_overlays(page):
    """Escape the Boost/promo sheet + remove mask nodes so clicks land."""
    for _ in range(3):
        try:
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
        except Exception:
            break
    try:
        page.evaluate("""() => {
            document.querySelectorAll('[data-testid="mask"]').forEach(m => m.remove());
            document.querySelectorAll('[data-testid="sheetDialog"],[role="dialog"]').forEach(s => {
                const c = s.querySelector('[data-testid="app-bar-close"],[aria-label*="Close"],[aria-label*="Tutup"]');
                if (c) c.click();
            });
        }""")
    except Exception:
        pass

def _find_matching_article(page, status_id):
    """Return the <article> handle whose permalink matches status_id."""
    arts = page.query_selector_all('article')
    for art in arts:
        try:
            html = art.inner_html()
        except Exception:
            continue
        if f"/status/{status_id}" in html:
            return art
    return arts[0] if arts else None

def delete_one(page, status_id):
    url = f"https://x.com/{cfg.handle}/status/{status_id}"
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(4000)

    body = page.inner_text("body")[:400]
    if any(k in body for k in ["tidak ada", "doesn’t exist", "tidak tersedia",
                                "This post is unavailable", "Postingan ini tidak"]):
        return f"{status_id}: NOT FOUND"

    _dismiss_overlays(page)

    art = _find_matching_article(page, status_id)
    if not art:
        return f"{status_id}: no article matched"

    # retweet? -> Undo repost path
    rt = art.query_selector('[data-testid="unretweet"]')
    if rt:
        try:
            rt.click(force=True)
        except Exception:
            rt.click()
        page.wait_for_timeout(1500)
        for sel in ['[data-testid="unretweetConfirm"]',
                    '[role="menuitem"]:has-text("Undo repost")',
                    '[role="menuitem"]:has-text("Batalkan posting ulang")']:
            el = page.query_selector(sel)
            if el:
                el.click()
                page.wait_for_timeout(2000)
                return f"{status_id}: UNRETWEETED"
        return f"{status_id}: unretweet menu not found"

    # own post -> caret (More) -> Delete/Hapus -> confirm
    caret = art.query_selector('[data-testid="caret"]')
    if not caret:
        return f"{status_id}: no caret (maybe not own post)"
    try:
        caret.scroll_into_view_if_needed()
        caret.click()
    except Exception:
        caret.click(force=True)

    try:
        page.wait_for_selector('[role="menuitem"]', timeout=6000)
    except Exception:
        return f"{status_id}: caret menu didn't open"
    page.wait_for_timeout(400)

    clicked = page.evaluate("""() => {
        for (const it of document.querySelectorAll('[role="menuitem"]')) {
            const t = (it.innerText || '').toLowerCase();
            if (t.includes('delete') || t.includes('hapus')) { it.click(); return t; }
        }
        return '';
    }""")
    if not clicked:
        return f"{status_id}: Delete menuitem not found"

    page.wait_for_timeout(1200)
    for c in ['[data-testid="confirmationSheetConfirm"]',
              '[role="button"]:has-text("Delete")',
              '[role="button"]:has-text("Hapus")']:
        cb = page.query_selector(c)
        if cb:
            cb.click()
            page.wait_for_timeout(2500)
            return f"{status_id}: DELETED"
    return f"{status_id}: confirm button not found"

def main():
    ids = sys.argv[1:]
    if not ids:
        print("usage: x_delete_post.py <status_id> ...")
        sys.exit(1)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-gpu"])
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 1600},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        )
        ctx.add_cookies(load_cookies())
        page = ctx.new_page()
        for sid in ids:
            try:
                print(delete_one(page, sid))
            except Exception as e:
                print(f"{sid}: ERROR {e}")
        browser.close()

if __name__ == "__main__":
    main()
