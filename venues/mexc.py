"""MEXC Futures: GET /api/v1/contract/ticker (public, all contracts, includes the funding rate)."""

from __future__ import annotations

from models import Quote
from utils.helpers import split_multiplier, to_float
from venues.base import Venue, VenueError


class Mexc(Venue):
    name = "mexc"

    def __init__(self, base_url: str = "https://contract.mexc.com") -> None:
        super().__init__(base_url)

    async def get_quotes(self) -> list[Quote]:
        payload = await self._get("/api/v1/contract/ticker")
        if not isinstance(payload, dict) or not payload.get("success"):
            raise VenueError(f"mexc: {str(payload)[:200]}")
        data = payload.get("data") or []
        data = [data] if isinstance(data, dict) else data
        result: list[Quote] = []
        for d in data:
            symbol = str(d.get("symbol", ""))
            if not symbol.endswith("_USDT"):
                continue
            base, mult = split_multiplier(symbol.split("_")[0])
            last = to_float(d.get("lastPrice"))
            bid = to_float(d.get("bid1")) or last
            ask = to_float(d.get("ask1")) or last
            if bid <= 0 or ask <= 0 or bid > ask:
                continue
            rate = d.get("fundingRate")
            result.append(
                Quote(
                    venue=self.name,
                    symbol=symbol,
                    base=base,
                    bid=bid / mult,
                    ask=ask / mult,
                    volume24=to_float(d.get("amount24")),
                    funding_rate=to_float(rate) if rate is not None else None,
                    funding_hours=8.0,  # the ticker does not carry the cycle; 8 h is the usual one
                )
            )
        return result
