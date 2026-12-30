from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Quote:
    """One perpetual contract on one venue. Prices are per ONE token (a 1000PEPE contract is divided by 1000)."""

    venue: str  # hyperliquid | bybit | bingx | mexc
    symbol: str  # the venue's own name: kPEPE / 1000PEPEUSDT / 1000PEPE-USDT / PEPE_USDT
    base: str  # normalized token: PEPE
    bid: float
    ask: float
    volume24: float  # USD
    funding_rate: float | None = None  # per funding period, fraction (0.0001 = 0.01%)
    funding_hours: float = 8.0  # length of the funding period
    next_funding_ms: int | None = None
    open_interest_usd: float | None = None

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0

    @property
    def funding_hourly(self) -> float | None:
        """Funding normalized to one hour, fraction (positive = longs pay shorts)."""
        if self.funding_rate is None or self.funding_hours <= 0:
            return None
        return self.funding_rate / self.funding_hours


@dataclass
class Opportunity:
    """Short one venue and long the other: market-neutral, earns the price edge and the funding difference."""

    base: str
    short: Quote
    long: Quote
    notional: float
    hold_hours: float
    edge_pct: float  # (short bid / long ask - 1), %: what the entry captures
    exit_cost_pct: float  # crossing both books when closing
    fees_pct: float  # taker fees on the four fills (open + close, both legs)
    funding_pct: float  # funding difference over hold_hours, % of the notional (0 if unknown)
    funding_known: bool
    net_pct: float
    net_usdt: float
    kind: str  # price | funding | mixed
    costs: dict[str, float] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.base}:{self.short.venue}>{self.long.venue}"


@dataclass(frozen=True)
class Stats:
    """Results of the closed paper trades (the bot opens nothing: the numbers come from a simulation)."""

    closed: int
    wins: int
    draws: int
    losses: int
    avg_minutes: float
    total_pct: float
    week_pct: float
    day_pct: float
    total_usdt: float = 0.0
