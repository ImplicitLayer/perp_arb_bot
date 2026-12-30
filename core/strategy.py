"""Spread and funding evaluation for a pair of perpetuals (no network, easy to test).

Short the contract that is more expensive, long the cheaper one. The position is market-neutral:
 - price edge: short bid vs long ask at entry; closing assumes both mid prices converge, so closing costs
   crossing both order books again;
 - funding: the short leg receives the funding rate (when positive) and the long leg pays it, so the
   difference of the hourly rates times the holding time is added (it is counted as constant);
 - fees: a taker fee on each of the four fills.
"""

from __future__ import annotations

from core.config import Settings
from models import Opportunity, Quote


def evaluate_direction(short: Quote, long: Quote, s: Settings) -> Opportunity:
    edge = (short.bid / long.ask - 1.0) * 100.0
    exit_cost = (
        (short.ask - short.mid) / short.mid + (long.mid - long.bid) / long.mid
    ) * 100.0
    fees = 2.0 * (s.fee(short.venue) + s.fee(long.venue))

    fs, fl = short.funding_hourly, long.funding_hourly
    known = fs is not None and fl is not None
    funding = (fs - fl) * s.hold_hours * 100.0 if known else 0.0

    price_part = edge - exit_cost - fees
    net = price_part + funding
    min_pct = s.min_profit_usdt / s.volume_usdt * 100.0
    if funding <= 0 or not known:
        kind = "price"
    elif price_part <= 0:
        kind = "funding"
    else:
        kind = "mixed" if funding >= min_pct * 0.25 else "price"
    n = s.volume_usdt
    return Opportunity(
        base=short.base, short=short, long=long, notional=n, hold_hours=s.hold_hours,
        edge_pct=edge, exit_cost_pct=exit_cost, fees_pct=fees, funding_pct=funding, funding_known=known,
        net_pct=net, net_usdt=net / 100.0 * n, kind=kind,
        costs={"fees": fees / 100.0 * n, "exit_book": exit_cost / 100.0 * n},
    )


def best_option(dex: Quote, cex: Quote, s: Settings) -> Opportunity:
    """The better of the two directions, whether or not it passes the profit minimum."""
    return max((evaluate_direction(cex, dex, s), evaluate_direction(dex, cex, s)), key=lambda o: o.net_usdt)


def check(dex: Quote, cex: Quote, s: Settings) -> tuple[Opportunity | None, str]:
    """Best direction for a DEX/CEX pair. Returns (opportunity, "") or (None, reason for rejection)."""
    if dex.volume24 < s.min_dex_volume_usd or cex.volume24 < s.min_cex_volume_usd:
        return None, "volume"
    if dex.open_interest_usd is not None and dex.open_interest_usd < s.min_dex_oi_usd:
        return None, "DEX open interest"
    gap = max(abs(dex.mid / cex.mid - 1.0) * 100.0, 0.0)
    if gap > s.max_spread_pct:
        return None, "spread above maximum"
    best = best_option(dex, cex, s)
    if best.net_usdt < s.min_profit_usdt:
        return None, "profit below minimum"
    return best, ""
