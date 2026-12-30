from __future__ import annotations

import time

from constants import VENUE_LINK, VENUE_NAME
from models import Opportunity, Quote, Stats
from utils.helpers import fmt_price, fmt_usd

_KIND = {"price": "price spread", "funding": "funding difference", "mixed": "price spread + funding"}


def _signed(v: float, digits: int = 2) -> str:
    return f"{v:+.{digits}f}%"


def _stats_line(label: str, st: Stats) -> str:
    return (
        f"{label}: Win/Draw/Lose {st.wins}/{st.draws}/{st.losses} · avg {st.avg_minutes:.0f} min · "
        f"total {_signed(st.total_pct, 1)} ({st.total_usdt:+.2f}$) · week {_signed(st.week_pct, 1)} · "
        f"24h {_signed(st.day_pct, 1)}"
    )


def _history(st: Stats | None, base: str) -> list[str]:
    if st is None:
        return [f"📈 {base}: no closed paper trades yet"]
    return [_stats_line(f"📈 {base}", st)]


def _eta(next_ms: int | None, now: float | None = None) -> str:
    if not next_ms:
        return "n/a"
    sec = max(0, next_ms / 1000 - (time.time() if now is None else now))
    return f"{int(sec // 3600)}h {int(sec % 3600 // 60):02d}m"


def _funding_line(q: Quote) -> str:
    name = VENUE_NAME.get(q.venue, q.venue)
    if q.funding_rate is None:
        return f"{name}: n/a"
    return f"{name} {_signed(q.funding_hourly * 100, 4)}/h ({_signed(q.funding_rate * 100, 4)} per {q.funding_hours:g}h)"


def _leg(label: str, q: Quote, price: float, price_name: str) -> list[str]:
    name = VENUE_NAME.get(q.venue, q.venue)
    link = VENUE_LINK.get(q.venue, "").format(symbol=q.symbol)
    oi = f" · OI {fmt_usd(q.open_interest_usd)}" if q.open_interest_usd else ""
    return [
        f"{label} {name}: {q.symbol}",
        f"{price_name} {fmt_price(price)} · volume 24h {fmt_usd(q.volume24)}{oi}",
        link,
    ]


def opportunity_message(o: Opportunity, history: Stats | None = None) -> str:
    s, l = o.short, o.long
    lines = [
        f"🔁 {o.base}: short {VENUE_NAME.get(s.venue, s.venue)} / long {VENUE_NAME.get(l.venue, l.venue)}",
        f"Type: {_KIND[o.kind]}",
        "",
        *_leg("📕 Short", s, s.bid, "Bid"),
        "",
        *_leg("📗 Long", l, l.ask, "Ask"),
        "",
        f"Price edge: {_signed(o.edge_pct)} (short bid vs long ask)",
    ]
    if o.funding_known:
        lines += [
            "Funding (short receives, long pays when positive):",
            "  " + _funding_line(s),
            "  " + _funding_line(l),
            f"Funding over {o.hold_hours:g}h: {_signed(o.funding_pct, 3)}",
            f"Next payment: {VENUE_NAME.get(s.venue, s.venue)} in {_eta(s.next_funding_ms)} · "
            f"{VENUE_NAME.get(l.venue, l.venue)} in {_eta(l.next_funding_ms)}",
        ]
    else:
        lines.append("Funding: no data on one of the venues, not counted")
    c = o.costs
    lines += ["", *_history(history, o.base)]
    lines += [
        "",
        f"Costs: fees {c['fees']:.2f}$ + closing the books {c['exit_book']:.2f}$",
        f"💰 Net profit: {o.net_usdt:.2f}$ ({_signed(o.net_pct, 3)} of {o.notional:g}$ per leg, hold {o.hold_hours:g}h)",
        "Both legs are futures: price risk is hedged, but watch the liquidation distance of each leg.",
    ]
    return "\n".join(lines)


_REASON = {"converged": "spread converged", "stop-loss": "stop-loss", "time limit": "time limit"}


def close_message(c, coin: Stats | None, total: Stats | None) -> str:
    """c: ClosedTrade. The bot opens nothing: the numbers come from a simulation at the prices of the alert."""
    tr, o = c.trade, c.trade.opp
    s, l = VENUE_NAME.get(o.short.venue, o.short.venue), VENUE_NAME.get(o.long.venue, o.long.venue)
    head = "✅" if c.pnl_pct > 0.05 else ("❌" if c.pnl_pct < -0.05 else "⚪")
    lines = [
        f"{head} {o.base}: short {s} / long {l} closed after {c.minutes:.0f} min ({_REASON.get(c.reason, c.reason)})",
        f"Price spread: {_signed(o.edge_pct)} at the alert → {_signed(tr.edge_now_pct)} now",
        f"Price result {_signed(tr.price_pnl_pct, 3)} · funding {_signed(tr.funding_pct, 3)} · fees -{o.fees_pct:.2f}%",
        f"Result: {c.pnl_usdt:+.2f}$ ({_signed(c.pnl_pct, 3)} of {o.notional:g}$ per leg)",
        "Simulation: nothing was traded, the position was followed at the prices of the alert.",
        "",
    ]
    if coin:
        lines.append(_stats_line(f"📈 {o.base}", coin))
    if total:
        lines.append(_stats_line("📊 All coins", total))
    return "\n".join(lines)
