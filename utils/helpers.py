from __future__ import annotations

import re

_MULT_RE = re.compile(r"^(1000000|100000|10000|1000|1M)(.+)$")
_MULT = {"1000000": 1_000_000, "100000": 100_000, "10000": 10_000, "1000": 1000, "1M": 1_000_000}


def split_multiplier(base: str) -> tuple[str, int]:
    """'1000PEPE' -> ('PEPE', 1000): such a contract costs 1000x the token price."""
    m = _MULT_RE.match(base.upper())
    if m:
        return m.group(2), _MULT[m.group(1)]
    return base.upper(), 1


def to_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def fmt_price(p: float) -> str:
    if p >= 100:
        return f"{p:,.2f}"
    if p >= 1:
        return f"{p:.4f}"
    return f"{p:.8f}".rstrip("0").rstrip(".") or "0"


def fmt_usd(v: float | None) -> str:
    if v is None:
        return "n/a"
    for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(v) >= limit:
            return f"${v / limit:.1f}{suffix}"
    return f"${v:.0f}"
