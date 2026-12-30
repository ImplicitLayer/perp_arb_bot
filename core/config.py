from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from constants import DEFAULT_FEES_PCT
from venues import DEX_VENUES, VENUES


def load_env_file(path: str | Path = ".env") -> None:
    p = Path(path)
    if not p.exists():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _s(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _f(name: str, default: float) -> float:
    raw = _s(name)
    return float(raw) if raw else default


def _list(name: str, default: str = "") -> list[str]:
    return [x.strip() for x in _s(name, default).split(",") if x.strip()]


@dataclass
class Settings:
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""  # empty = write to whoever sent /start
    dex_venues: list[str] = field(default_factory=lambda: ["hyperliquid"])
    cex_venues: list[str] = field(default_factory=lambda: ["bybit", "bingx", "mexc"])

    volume_usdt: float = 1000.0  # notional of EACH leg used for the calculation, USDT
    min_profit_usdt: float = 2.0  # minimum net profit, USDT
    hold_hours: float = 8.0  # assumed holding time for the funding estimate; also the time limit of a paper trade
    max_spread_pct: float = 15.0  # a bigger price gap is almost certainly a different token with the same ticker
    stop_loss_pct: float = 1.0  # close when the result "if closed now" is below -this, % of one leg
    close_edge_pct: float = 0.1  # the price spread counts as converged when it falls below this, %

    min_dex_volume_usd: float = 50_000.0
    min_cex_volume_usd: float = 50_000.0
    min_dex_oi_usd: float = 50_000.0
    fees_pct: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_FEES_PCT))

    repeat_sec: float = 0.0  # 0 = one message per opportunity; otherwise repeat no more often than every N seconds
    journal_path: str = "signals_log.csv"
    black_list: set[str] = field(default_factory=set)
    watch: set[str] = field(default_factory=set)  # always logged with the reason of the decision
    poll_interval_sec: float = 15.0

    @property
    def venues(self) -> list[str]:
        return self.dex_venues + self.cex_venues

    def fee(self, venue: str) -> float:
        return self.fees_pct.get(venue, 0.05)

    @classmethod
    def from_env(cls) -> "Settings":
        load_env_file()
        s = cls(
            telegram_bot_token=_s("TELEGRAM_BOT_TOKEN"),
            telegram_chat_id=_s("TELEGRAM_CHAT_ID"),
            dex_venues=[x.lower() for x in _list("DEX_VENUES", "hyperliquid")],
            cex_venues=[x.lower() for x in _list("CEX_VENUES", "bybit,bingx,mexc")],
            volume_usdt=_f("VOLUME", 1000.0),
            min_profit_usdt=_f("MIN_PROFIT", 2.0),
            hold_hours=_f("HOLD_HOURS", 8.0),
            max_spread_pct=_f("MAX_SPREAD_PCT", 15.0),
            stop_loss_pct=_f("STOP_LOSS_PCT", 1.0),
            close_edge_pct=_f("CLOSE_EDGE_PCT", 0.1),
            min_dex_volume_usd=_f("MIN_DEX_VOLUME_USD", 50_000.0),
            min_cex_volume_usd=_f("MIN_CEX_VOLUME_USD", 50_000.0),
            min_dex_oi_usd=_f("MIN_DEX_OI_USD", 50_000.0),
            fees_pct={v: _f(f"FEE_{v.upper()}_PCT", d) for v, d in DEFAULT_FEES_PCT.items()},
            repeat_sec=_f("REPEAT_SEC", 0.0),
            journal_path=_s("JOURNAL_PATH", "signals_log.csv"),
            black_list={x.upper() for x in _list("BLACK_LIST")},
            watch={x.upper() for x in _list("WATCH")},
            poll_interval_sec=_f("POLL_INTERVAL_SEC", 15.0),
        )
        s.validate()
        return s

    def validate(self) -> None:
        if not self.dex_venues or not self.cex_venues:
            raise ValueError("DEX_VENUES and CEX_VENUES must not be empty")
        bad_dex = [v for v in self.dex_venues if v not in DEX_VENUES]
        bad_cex = [v for v in self.cex_venues if v not in VENUES or v in DEX_VENUES]
        if bad_dex or bad_cex:
            raise ValueError(
                f"DEX_VENUES: allowed {DEX_VENUES}, got {self.dex_venues}; "
                f"CEX_VENUES: allowed {[v for v in VENUES if v not in DEX_VENUES]}, got {self.cex_venues}"
            )
