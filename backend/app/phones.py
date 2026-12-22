import re

# Indian mobile numbers are 10 digits starting with 6, 7, 8 or 9.


def _indian(d: str) -> str | None:
    return "+91" + d if len(d) == 10 and d[0] in "6789" else None


def normalize_phone(raw) -> str | None:
    """Return one standard format (+91XXXXXXXXXX, or +<country><number>), or None if not a usable number."""
    if raw is None:
        return None
    if isinstance(raw, float):
        if not raw.is_integer():
            return None
        raw = int(raw)
    s = str(raw).strip()
    if not s:
        return None
    plus = s.startswith("+") or s.startswith("00")
    d = re.sub(r"\D", "", s)
    if s.startswith("00"):
        d = d[2:]
    if not d:
        return None
    if plus:
        if d.startswith("91"):
            return _indian(d[2:])
        return "+" + d if 8 <= len(d) <= 15 else None
    if len(d) == 10:
        return _indian(d)
    if len(d) == 11 and d.startswith("0"):
        return _indian(d[1:])
    if len(d) == 12 and d.startswith("91"):
        return _indian(d[2:])
    if len(d) == 13 and d.startswith("091"):
        return _indian(d[3:])
    return None


def mask_phone(p: str) -> str:
    """+919876543210 -> 98xxx xx210"""
    d = re.sub(r"\D", "", p)[-10:]
    if len(d) < 10:
        return "xxxxx"
    return f"{d[:2]}xxx xx{d[-3:]}"
