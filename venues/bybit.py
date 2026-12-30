"""Bybit V5, linear USDT perpetuals: GET /v5/market/tickers?category=linear (public, includes funding and OI)."""

from __future__ import annotations

from models import Quote
from utils.helpers import split_multiplier, to_float
from venues.base import Venue, VenueError


class Bybit(Venue):
    name = "bybit"

    def __init__(self, base_url: str = "https://api.bybit.com") -> None:
        super().__init__(base_url)

    async def get_quotes(self) -> list[Quote]:
        payload = await self._get("/v5/market/tickers", {"category": "linear"})
        if not isinstance(payload, dict) or payload.get("retCode") != 0:
            raise VenueError(f"bybit: {str(payload)[:200]}")
        result: list[Quote] = []
        for d in (payload.get("result") or {}).get("list") or []:
            symbol = str(d.get("symbol", ""))
            if not symbol.endswith("USDT") or "-" in symbol:  # USDT perpetuals only, no dated contracts
                continue
            base, mult = split_multiplier(symbol[: -len("USDT")])
            last = to_float(d.get("lastPrice"))
            bid = to_float(d.get("bid1Price")) or last
            ask = to_float(d.get("ask1Price")) or last
            if bid <= 0 or ask <= 0 or bid > ask:
                continue
            rate = d.get("fundingRate")
            nxt = to_float(d.get("nextFundingTime"))
            result.append(
                Quote(
                    venue=self.name,
                    symbol=symbol,
                    base=base,
                    bid=bid / mult,
                    ask=ask / mult,
                    volume24=to_float(d.get("turnover24h")),
                    funding_rate=to_float(rate) if rate not in (None, "") else None,
                    funding_hours=to_float(d.get("fundingIntervalHour")) or 8.0,
                    next_funding_ms=int(nxt) if nxt else None,
                    open_interest_usd=to_float(d.get("openInterestValue")) or None,
                )
            )
        return result
