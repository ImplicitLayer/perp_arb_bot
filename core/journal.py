"""Paper trading: every signal opens a virtual position that the bot follows until it is closed.

Nothing is traded. A position is opened at the prices of the alert (short at the bid, long at the ask) and
valued on every pass as if it were closed right now (short bought back at the ask, long sold at the bid), plus
the funding accrued so far, minus the fees of all four fills. It is closed when:
 - the price spread converged (the short bid is no longer above the long ask by CLOSE_EDGE_PCT);
 - the result fell below -STOP_LOSS_PCT (stop-loss);
 - HOLD_HOURS passed (time limit; the only exit of a pure funding trade, which has no price spread to close).
Closed trades go to a CSV file and form the statistics (restored from the file after a restart).
"""

from __future__ import annotations

import csv
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from core.config import Settings
from models import Opportunity, Quote, Stats

log = logging.getLogger(__name__)

DRAW_PCT = 0.05  # a result within +-0.05% counts as a draw
COLUMNS = ["opened", "minutes", "base", "short", "long", "kind", "reason", "entry_edge_pct", "exit_edge_pct",
           "price_pnl_pct", "funding_pct", "fees_pct", "pnl_pct", "pnl_usdt", "peak_pnl_pct"]


@dataclass
class Trade:
    opp: Opportunity
    opened_at: float
    opened_dt: datetime
    entry_short_bid: float
    entry_long_ask: float
    last_at: float
    funding_pct: float = 0.0  # accrued so far, % of one leg
    entry_mark_pct: float = 0.0  # the result "if closed right after opening": minus both spreads and the fees
    pnl_pct: float = 0.0  # if closed now
    peak_pnl_pct: float = -1e9
    edge_now_pct: float = 0.0
    price_pnl_pct: float = 0.0


@dataclass
class ClosedTrade:
    trade: Trade
    reason: str  # converged | stop-loss | time limit
    minutes: float

    @property
    def pnl_pct(self) -> float:
        return self.trade.pnl_pct

    @property
    def pnl_usdt(self) -> float:
        return self.trade.pnl_pct / 100.0 * self.trade.opp.notional


class Journal:
    def __init__(self, path: str, settings: Settings) -> None:
        self.path, self.s = path, settings
        self._open: dict[str, Trade] = {}  # base -> trade (one position per coin)
        self._blocked: set[str] = set()  # closed while the signal still held: no new trade until it disappears
        self.last_opened: set[str] = set()  # keys of the trades opened during the last pass
        # (closed at, base, minutes, result %, result USDT)
        self._records: list[tuple[datetime, str, float, float, float]] = []
        self._load()

    def _load(self) -> None:
        if not self.path or not Path(self.path).exists():
            return
        try:
            with open(self.path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    try:
                        opened = datetime.strptime(row["opened"], "%Y-%m-%d %H:%M:%S")
                        minutes, pnl = float(row["minutes"]), float(row["pnl_pct"])
                        usdt = float(row["pnl_usdt"])
                    except (KeyError, ValueError, TypeError):
                        continue
                    self._records.append((opened + timedelta(minutes=minutes), row["base"], minutes, pnl, usdt))
        except OSError as exc:
            log.warning("Cannot read the journal %s: %s", self.path, exc)

    def open_bases(self) -> set[str]:
        return set(self._open)

    def stats(self, base: str | None = None, now: datetime | None = None) -> Stats | None:
        recs = [r for r in self._records if base is None or r[1] == base]
        if not recs:
            return None
        now = now or datetime.now()
        pnls = [r[3] for r in recs]
        return Stats(
            closed=len(recs),
            wins=sum(p > DRAW_PCT for p in pnls),
            draws=sum(-DRAW_PCT <= p <= DRAW_PCT for p in pnls),
            losses=sum(p < -DRAW_PCT for p in pnls),
            avg_minutes=sum(r[2] for r in recs) / len(recs),
            total_pct=sum(pnls),
            week_pct=sum(r[3] for r in recs if now - r[0] <= timedelta(days=7)),
            day_pct=sum(r[3] for r in recs if now - r[0] <= timedelta(days=1)),
            total_usdt=sum(r[4] for r in recs),
        )

    def _value(self, t: Trade, qs: Quote, ql: Quote, now: float) -> None:
        """Marks the trade to the current quotes."""
        o = t.opp
        dt_h = max(0.0, (now - t.last_at) / 3600.0)
        t.last_at = now
        fs, fl = qs.funding_hourly, ql.funding_hourly
        if fs is not None and fl is not None:
            t.funding_pct += (fs - fl) * dt_h * 100.0
        short_pnl = (t.entry_short_bid - qs.ask) / t.entry_short_bid * 100.0
        long_pnl = (ql.bid - t.entry_long_ask) / t.entry_long_ask * 100.0
        t.price_pnl_pct = short_pnl + long_pnl
        t.pnl_pct = t.price_pnl_pct + t.funding_pct - o.fees_pct
        t.peak_pnl_pct = max(t.peak_pnl_pct, t.pnl_pct)
        t.edge_now_pct = (qs.bid / ql.ask - 1.0) * 100.0

    def update(self, opportunities: list[Opportunity], quotes: dict[tuple[str, str], Quote],
               now: float | None = None) -> list[ClosedTrade]:
        """Follows the open trades, closes the ones that hit an exit rule and opens trades for new signals."""
        now = time.monotonic() if now is None else now
        self.last_opened = set()
        closed: list[ClosedTrade] = []
        for base in list(self._open):
            t = self._open[base]
            qs = quotes.get((t.opp.short.venue, t.opp.short.symbol))
            ql = quotes.get((t.opp.long.venue, t.opp.long.symbol))
            if qs is None or ql is None:  # a venue did not answer: keep the trade, look again next pass
                if now - t.opened_at >= self.s.hold_hours * 3600:
                    self._close(base, "time limit", now, closed)
                continue
            self._value(t, qs, ql, now)
            reason = None
            # the stop-loss looks at the adverse move since the entry: the cost of crossing the books, which is paid
            # in any case, is already inside entry_mark_pct (otherwise a coin with a wide book is stopped at once)
            if t.pnl_pct - t.entry_mark_pct <= -self.s.stop_loss_pct:
                reason = "stop-loss"
            elif t.opp.kind != "funding" and t.edge_now_pct <= self.s.close_edge_pct:
                reason = "converged"
            elif now - t.opened_at >= self.s.hold_hours * 3600:
                reason = "time limit"
            if reason:
                self._close(base, reason, now, closed)
        signalling = {o.base for o in opportunities}
        self._blocked &= signalling
        for opp in opportunities:
            if opp.base in self._open or opp.base in self._blocked:
                continue
            key = opp.key
            s, l = opp.short, opp.long
            mark = (s.bid - s.ask) / s.bid * 100.0 + (l.bid - l.ask) / l.ask * 100.0 - opp.fees_pct
            self._open[opp.base] = Trade(
                opp=opp, opened_at=now, opened_dt=datetime.now(), entry_short_bid=s.bid,
                entry_long_ask=l.ask, last_at=now, entry_mark_pct=mark, pnl_pct=mark, edge_now_pct=opp.edge_pct,
            )
            self.last_opened.add(key)
        return closed

    def _close(self, base: str, reason: str, now: float, out: list[ClosedTrade]) -> None:
        t = self._open.pop(base)
        self._blocked.add(base)
        c = ClosedTrade(t, reason, (now - t.opened_at) / 60.0)
        self._records.append((datetime.now(), base, c.minutes, c.pnl_pct, c.pnl_usdt))
        self._write(c)
        out.append(c)

    def _write(self, c: ClosedTrade) -> None:
        if not self.path:
            return
        t, o, new_file = c.trade, c.trade.opp, not Path(self.path).exists()
        try:
            with open(self.path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new_file:
                    w.writerow(COLUMNS)
                w.writerow([t.opened_dt.strftime("%Y-%m-%d %H:%M:%S"), f"{c.minutes:.1f}", o.base, o.short.venue,
                            o.long.venue, o.kind, c.reason, f"{o.edge_pct:.3f}", f"{t.edge_now_pct:.3f}",
                            f"{t.price_pnl_pct:.3f}", f"{t.funding_pct:.4f}", f"{o.fees_pct:.3f}",
                            f"{c.pnl_pct:.3f}", f"{c.pnl_usdt:.4f}", f"{t.peak_pnl_pct:.3f}"])
        except OSError as exc:
            log.warning("Journal %s is not writable: %s", self.path, exc)
