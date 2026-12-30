from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from collections.abc import Awaitable, Callable

from core.config import Settings
from core.journal import Journal
from core.strategy import best_option, check
from models import Opportunity, Quote
from utils.format import close_message, opportunity_message
from venues import DEX_VENUES, Venue, VenueError

log = logging.getLogger(__name__)


class Scanner:
    def __init__(self, settings: Settings, venues: dict[str, Venue], notify: Callable[[str], Awaitable[None]]) -> None:
        self.s, self.venues, self.notify = settings, venues, notify
        self.journal = Journal(settings.journal_path, settings)
        self._sent_at: dict[str, float] = {}

    async def _fetch(self) -> dict[str, list[Quote]]:
        names = list(self.venues)
        results = await asyncio.gather(*(self.venues[n].get_quotes() for n in names), return_exceptions=True)
        quotes: dict[str, list[Quote]] = {}
        for name, res in zip(names, results):
            if isinstance(res, Exception):
                log.warning("%s: quotes unavailable (%s)", name, res)
            else:
                quotes[name] = res
        if not quotes:
            raise VenueError("no venue returned quotes")
        return quotes

    def find(self, quotes: dict[str, list[Quote]]) -> tuple[list[Opportunity], Counter, list[tuple[float, str, str]]]:
        """Compares every DEX contract with the same coin on every CEX; keeps the best pair per coin."""
        dex_by_base: dict[str, list[Quote]] = {}
        for v in self.s.dex_venues:
            for q in quotes.get(v, []):
                if q.base not in self.s.black_list:
                    dex_by_base.setdefault(q.base, []).append(q)
        best: dict[str, Opportunity] = {}
        rejected: Counter = Counter()
        near: list[tuple[float, str, str]] = []  # (best net profit %, pair, reason): the closest misses
        for v in self.s.cex_venues:
            for c in quotes.get(v, []):
                for d in dex_by_base.get(c.base, []):
                    opp, reason = check(d, c, self.s)
                    if opp is None:
                        rejected[reason] += 1
                        if reason == "profit below minimum":
                            o = best_option(d, c, self.s)
                            near.append((o.net_pct, f"{c.base} short {o.short.venue}/long {o.long.venue}"
                                         f" (edge {o.edge_pct:+.2f}%, funding {o.funding_pct:+.3f}%)", reason))
                        if c.base in self.s.watch:
                            log.info("WATCH %s %s/%s -> %s", c.base, d.venue, c.venue, reason)
                        continue
                    if c.base in self.s.watch:
                        log.info("WATCH %s %s/%s -> SIGNAL, net %.2f$", c.base, d.venue, c.venue, opp.net_usdt)
                    if c.base not in best or opp.net_usdt > best[c.base].net_usdt:
                        best[c.base] = opp
        return sorted(best.values(), key=lambda o: o.net_usdt, reverse=True), rejected, near

    async def tick(self) -> int:
        """Returns the number of opportunities found."""
        quotes = await self._fetch()
        found, rejected, near = self.find(quotes)
        top = sorted(near, key=lambda x: x[0], reverse=True)[:3]
        log.info(
            "pairs %d, signals %d. Rejected: %s. Closest by net profit (need %.2f%%): %s",
            sum(rejected.values()) + len(found), len(found),
            ", ".join(f"{r} — {n}" for r, n in rejected.most_common()) or "—",
            self.s.min_profit_usdt / self.s.volume_usdt * 100.0,
            "; ".join(f"{name} net {net:+.2f}%" for net, name, _ in top) or "—",
        )
        index = {(q.venue, q.symbol): q for qs in quotes.values() for q in qs}
        closed = self.journal.update(found, index)
        now = time.monotonic()
        for opp in found:
            last = self._sent_at.get(opp.key)
            first = opp.key in self.journal.last_opened
            if first or (last is not None and self.s.repeat_sec > 0 and now - last >= self.s.repeat_sec):
                self._sent_at[opp.key] = now
                await self.notify(opportunity_message(opp, self.journal.stats(opp.base)))
        for c in closed:
            self._sent_at.pop(c.trade.opp.key, None)
            await self.notify(close_message(c, self.journal.stats(c.trade.opp.base), self.journal.stats()))
        return len(found)
