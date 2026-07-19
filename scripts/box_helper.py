"""box_helper.py — shared header box helper with Telegram preformatted block
Usage:
    from box_helper import box
    box("TITLE", {"Field": "Value", "Field2": "Value2"})
"""

_W = 48

def box(title: str, fields: dict = None, *, w: int = _W) -> None:
    sep = "━" * w
    parts = ["```", title, sep]
    for k, v in (fields or {}).items():
        parts.append(f"{k:<10} : {v}")
    parts.append(sep)
    parts.append("```")
    print("\n".join(parts), flush=True)
