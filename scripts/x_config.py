"""
x_config.py — central configuration loader for the X automation toolkit.

Resolution order for every setting (first hit wins):
  1. Environment variable  (e.g. X_HANDLE=myhandle)
  2. config.json in the repo root (copy config.example.json -> config.json)
  3. Built-in safe default

Nothing secret lives here. Cookies, tokens and passwords are read from files
whose *paths* are configured — never hard-code a credential in a script.

Usage:
    from x_config import cfg
    handle      = cfg.handle           # "myhandle"  (no leading @)
    cookie_file = cfg.cookie_file      # path to the exported X cookies json
    llm_base    = cfg.llm_base_url     # OpenAI-compatible endpoint
    llm_key     = cfg.llm_key          # read from LLM_API_KEY / file, may be ""
"""
from __future__ import annotations
import json
import os
from pathlib import Path

# repo root = parent of this scripts/ dir
_ROOT = Path(__file__).resolve().parent.parent
_CONFIG_JSON = _ROOT / "config.json"

# load config.json once (optional)
_FILE_CFG: dict = {}
if _CONFIG_JSON.exists():
    try:
        _FILE_CFG = json.loads(_CONFIG_JSON.read_text())
    except Exception as e:  # pragma: no cover
        print(f"[x_config] WARN: failed to parse {_CONFIG_JSON}: {e}")


def _get(key_env: str, key_json: str, default):
    """env var -> config.json -> default."""
    v = os.environ.get(key_env)
    if v is not None and v != "":
        return v
    if key_json in _FILE_CFG and _FILE_CFG[key_json] not in (None, ""):
        return _FILE_CFG[key_json]
    return default


def _expand(p: str) -> str:
    return os.path.expanduser(os.path.expandvars(p)) if p else p


class _Cfg:
    # ── Account identity ──────────────────────────────────────────────
    @property
    def handle(self) -> str:
        """X handle WITHOUT the leading @ (e.g. 'myhandle')."""
        return str(_get("X_HANDLE", "handle", "yourhandle")).lstrip("@")

    @property
    def handle_at(self) -> str:
        """X handle WITH leading @."""
        return "@" + self.handle

    # ── Cookies / auth (paths only — never the values) ────────────────
    @property
    def cookie_file(self) -> str:
        """Runtime cookie file the browser loads/saves (JSON export from the
        browser 'EditThisCookie'/Playwright storage_state)."""
        return _expand(_get("X_COOKIE_FILE", "cookie_file", "./cookies/x_cookies.json"))

    @property
    def cookie_persistent(self) -> str:
        """Optional master copy of cookies restored from if the runtime file
        is missing. Defaults to the same file."""
        return _expand(_get("X_COOKIE_PERSISTENT", "cookie_persistent", self.cookie_file))

    # ── LLM (OpenAI-compatible; e.g. a local router / OpenRouter) ──────
    @property
    def llm_base_url(self) -> str:
        return str(_get("LLM_BASE_URL", "llm_base_url", "http://127.0.0.1:20128/v1"))

    @property
    def llm_key(self) -> str:
        """Read directly from LLM_API_KEY, or from a file path in
        LLM_API_KEY_FILE. Returns '' if neither set (some routers are keyless)."""
        v = os.environ.get("LLM_API_KEY")
        if v:
            return v
        kf = os.environ.get("LLM_API_KEY_FILE") or _FILE_CFG.get("llm_key_file")
        if kf:
            p = Path(_expand(kf))
            if p.exists():
                return p.read_text().strip()
        return str(_FILE_CFG.get("llm_key", ""))

    @property
    def llm_chain(self):
        """Ordered fallback list of model names (str) tried in turn."""
        v = os.environ.get("LLM_CHAIN")
        if v:
            return [m.strip() for m in v.split(",") if m.strip()]
        return _FILE_CFG.get("llm_chain", ["gpt-4o-mini"])

    # ── Telegram notifications (optional) ─────────────────────────────
    @property
    def tg_bot_token(self) -> str:
        return str(_get("TG_BOT_TOKEN", "tg_bot_token", ""))

    @property
    def tg_chat_id(self) -> str:
        return str(_get("TG_CHAT_ID", "tg_chat_id", ""))

    # ── Proxy (optional; for scraping via residential exit) ───────────
    @property
    def proxy_url(self) -> str:
        return str(_get("X_PROXY_URL", "proxy_url", ""))

    # ── Browser ───────────────────────────────────────────────────────
    @property
    def headless(self) -> bool:
        v = str(_get("X_HEADLESS", "headless", "true")).lower()
        return v in ("1", "true", "yes", "on")

    def as_dict(self) -> dict:
        return {
            "handle": self.handle,
            "cookie_file": self.cookie_file,
            "cookie_persistent": self.cookie_persistent,
            "llm_base_url": self.llm_base_url,
            "llm_chain": self.llm_chain,
            "tg_configured": bool(self.tg_bot_token and self.tg_chat_id),
            "proxy_url": self.proxy_url or "(none)",
            "headless": self.headless,
        }


cfg = _Cfg()

if __name__ == "__main__":
    import pprint
    print("Resolved config (secrets omitted):")
    pprint.pprint(cfg.as_dict())
