"""Hyperliquid perps: POST /info {"type": "metaAndAssetCtxs"} -> [meta, assetCtxs] (public, all markets).

Funding is paid every hour. The response has no order book: the impact prices (impactPxs) are what a market
order of the impact size would get, so they are used as bid/ask; the mid price is the fallback.
"""

from __future__ import annotations

import re
import time

from models import Quote
from utils.helpers import to_float
from venues.base import Venue, VenueError

_K_RE = re.compile(r"^k([A-Z0-9]+)$")  # kPEPE = a contract on 1000 PEPE


def normalize(name: str) -> tuple[str, int]:
    m = _K_RE.match(name)
    return (m.group(1), 1000) if m else (name.upper(), 1)


def _next_hour_ms() -> int:
    now = time.time()
    return int((now - now % 3600 + 3600) * 1000)


class Hyperliquid(Venue):
    name = "hyperliquid"

    def __init__(self, base_url: str = "https://api.hyperliquid.xyz") -> None:
        super().__init__(base_url)

    async def get_quotes(self) -> list[Quote]:
        payload = await self._post("/info", {"type": "metaAndAssetCtxs"})
        if not (isinstance(payload, list) and len(payload) == 2 and isinstance(payload[0], dict)):
            raise VenueError(f"hyperliquid: {str(payload)[:200]}")
        universe, ctxs = payload[0].get("universe") or [], payload[1] or []
        result: list[Quote] = []
        for asset, ctx in zip(universe, ctxs):
            name = str(asset.get("name", ""))
            if not name or ":" in name or asset.get("isDelisted"):
                continue
            base, mult = normalize(name)
            mid = to_float(ctx.get("midPx")) or to_float(ctx.get("markPx"))
            impact = ctx.get("impactPxs") or []
            bid = to_float(impact[0]) if len(impact) > 0 else 0.0
            ask = to_float(impact[1]) if len(impact) > 1 else 0.0
            bid, ask = bid or mid, ask or mid
            if bid <= 0 or ask <= 0 or bid > ask:
                continue
            mark = to_float(ctx.get("markPx")) or mid
            result.append(
                Quote(
                    venue=self.name,
                    symbol=name,
                    base=base,
                    bid=bid / mult,
                    ask=ask / mult,
                    volume24=to_float(ctx.get("dayNtlVlm")),
                    funding_rate=to_float(ctx.get("funding")) if ctx.get("funding") is not None else None,
                    funding_hours=1.0,
                    next_funding_ms=_next_hour_ms(),
                    open_interest_usd=to_float(ctx.get("openInterest")) * mark,
                )
            )
        return result
