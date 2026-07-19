#!/usr/bin/env python3
"""@your-handle Cookie Health Check — uses the SAME validated path as the bots."""
import sys
import os
from datetime import datetime

# --- Active hours gate: 06-23 WIB ---
os.environ['TZ'] = 'Asia/Jakarta'
now_h = datetime.now().hour
if now_h < 6 or now_h >= 23:
    sys.exit(0)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from box_helper import box
from x_stealth_browser import check_cookie_health, set_default_browser_type
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from x_config import cfg

set_default_browser_type('firefox')
ok, msg = check_cookie_health()
now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

if ok:
    box("🍪 COOKIE HEALTH CHECK — OK", {
        "👤 Account" : cfg.handle_at,
        "✅ Status"  : f"{msg}",
        "🕐 Time"    : now,
    })
    sys.exit(0)
else:
    box("🍪 COOKIE HEALTH CHECK — FAIL", {
        "👤 Account" : cfg.handle_at,
        "❌ Status"  : f"{msg}",
        "🔧 Action"  : "Re-login needed",
        "📁 File"    : cfg.cookie_file,
        "🕐 Time"    : now,
    })
    sys.exit(1)