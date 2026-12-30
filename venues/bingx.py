"""BingX swap v2: quote/ticker (prices, volume) + quote/premiumIndex (funding). Both public, all contracts."""

from __future__ import annotations

import logging

from models import Quote
from utils.helpers import split_multiplier, to_float
from venues.base import Venue, VenueError

log = logging.getLogger(__name__)


class BingX(Venue):
    name = "bingx"

    def __init__(self, base_url: str = "https://open-api.bingx.com") -> None:
        super().__init__(base_url)

    async def _funding(self) -> dict[str, dict]:
        """symbol -> premium index entry. Funding is optional: without it the venue still gives prices."""
        try:
            payload = await self._get("/openApi/swap/v2/quote/premiumIndex")
        except VenueError as exc:
            log.warning("%s", exc)
            return {}
        if not isinstance(payload, dict) or str(payload.get("code", "0")) != "0":
            log.warning("bingx funding unavailable: %s", str(payload)[:200])
            return {}
        data = payload.get("data") or []
        data = [data] if isinstance(data, dict) else data
        return {str(d.get("symbol")): d for d in data}

    async def get_quotes(self) -> list[Quote]:
        payload = await self._get("/openApi/swap/v2/quote/ticker")
        if not isinstance(payload, dict) or str(payload.get("code", "0")) != "0":
            raise VenueError(f"bingx: {str(payload)[:200]}")
        funding = await self._funding()
        result: list[Quote] = []
        for d in payload.get("data") or []:
            symbol = str(d.get("symbol", ""))
            if not symbol.endswith("-USDT"):
                continue
            base, mult = split_multiplier(symbol.split("-")[0])
            last = to_float(d.get("lastPrice"))
            bid = to_float(d.get("bidPrice")) or last
            ask = to_float(d.get("askPrice")) or last
            if bid <= 0 or ask <= 0 or bid > ask:
                continue
            f = funding.get(symbol) or {}
            rate = f.get("lastFundingRate")
            nxt = to_float(f.get("nextFundingTime"))
            result.append(
                Quote(
                    venue=self.name,
                    symbol=symbol,
                    base=base,
                    bid=bid / mult,
                    ask=ask / mult,
                    volume24=to_float(d.get("quoteVolume")),
                    funding_rate=to_float(rate) if rate not in (None, "") else None,
                    funding_hours=to_float(f.get("fundingIntervalHours")) or 8.0,
                    next_funding_ms=int(nxt) if nxt else None,
                )
            )
        return result
