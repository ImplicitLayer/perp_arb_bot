import asyncio
import csv
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.config import Settings
from core.journal import Journal
from core.scanner import Scanner
from core.strategy import check, evaluate_direction
from models import Quote
from utils.format import opportunity_message
from utils.helpers import split_multiplier
from venues import BingX, Bybit, Hyperliquid, Mexc, VenueError
from venues.hyperliquid import normalize


def quote(venue="bybit", base="FOO", bid=1.0, ask=1.001, volume=1_000_000.0, funding=None, hours=8.0, oi=None, **kw):
    return Quote(venue=venue, symbol=kw.pop("symbol", base + "USDT"), base=base, bid=bid, ask=ask, volume24=volume,
                 funding_rate=funding, funding_hours=hours, open_interest_usd=oi, **kw)


def settings(**kw):
    base = dict(volume_usdt=1000, min_profit_usdt=2.0, hold_hours=8, journal_path="")
    base.update(kw)
    return Settings(**base)


class FakeGet:
    def __init__(self, *payloads):
        self.payloads, self.calls = list(payloads), []

    async def __call__(self, path, params=None):
        self.calls.append((path, params))
        return self.payloads.pop(0) if len(self.payloads) > 1 else self.payloads[0]


class HelperTests(unittest.TestCase):
    def test_multipliers(self):
        self.assertEqual(split_multiplier("1000PEPE"), ("PEPE", 1000))
        self.assertEqual(split_multiplier("1MBABYDOGE"), ("BABYDOGE", 1_000_000))
        self.assertEqual(split_multiplier("1INCH"), ("1INCH", 1))
        self.assertEqual(normalize("kPEPE"), ("PEPE", 1000))
        self.assertEqual(normalize("kBONK"), ("BONK", 1000))
        self.assertEqual(normalize("BTC"), ("BTC", 1))


class VenueParsingTests(unittest.IsolatedAsyncioTestCase):
    async def test_hyperliquid(self):
        hl = Hyperliquid()
        hl._post = FakeGet([
            {"universe": [{"name": "FOO"}, {"name": "kPEPE"}, {"name": "OLD", "isDelisted": True}, {"name": "xyz:AAPL"},
                          {"name": "NOBOOK"}]},
            [
                {"funding": "0.0000125", "openInterest": "1000", "markPx": "2.0", "midPx": "2.0",
                 "impactPxs": ["1.99", "2.01"], "dayNtlVlm": "5000000"},
                {"funding": "0.00001", "openInterest": "10", "markPx": "0.01", "midPx": "0.01",
                 "impactPxs": None, "dayNtlVlm": "100"},
                {"funding": "0", "markPx": "1", "midPx": "1", "dayNtlVlm": "1"},
                {"funding": "0", "markPx": "1", "midPx": "1", "dayNtlVlm": "1"},
                {"funding": "0", "markPx": "0", "midPx": None, "dayNtlVlm": "1"},
            ],
        ])
        quotes = await hl.get_quotes()
        self.assertEqual([q.symbol for q in quotes], ["FOO", "kPEPE"])
        foo, pepe = quotes
        self.assertEqual((foo.bid, foo.ask, foo.funding_hours, foo.volume24), (1.99, 2.01, 1.0, 5_000_000))
        self.assertAlmostEqual(foo.open_interest_usd, 2000.0)
        self.assertAlmostEqual(foo.funding_hourly, 0.0000125)
        self.assertEqual(pepe.base, "PEPE")
        self.assertAlmostEqual(pepe.bid, 0.01 / 1000)  # no impact prices: the mid price, per one token
        self.assertEqual(hl._post.calls[0], ("/info", {"type": "metaAndAssetCtxs"}))

    async def test_hyperliquid_error(self):
        hl = Hyperliquid()
        hl._post = FakeGet({"error": "bad"})
        with self.assertRaises(VenueError):
            await hl.get_quotes()

    async def test_bybit(self):
        ex = Bybit()
        ex._get = FakeGet({"retCode": 0, "result": {"list": [
            {"symbol": "FOOUSDT", "bid1Price": "1.09", "ask1Price": "1.11", "lastPrice": "1.1", "turnover24h": "5000000",
             "fundingRate": "0.0001", "nextFundingTime": "1700000000000", "fundingIntervalHour": "4",
             "openInterestValue": "250000"},
            {"symbol": "1000PEPEUSDT", "bid1Price": "10", "ask1Price": "11", "lastPrice": "10", "turnover24h": "9",
             "fundingRate": ""},
            {"symbol": "BTC-26DEC25", "bid1Price": "1", "ask1Price": "1"},
            {"symbol": "FOOUSDC", "bid1Price": "1", "ask1Price": "1"},
            {"symbol": "DEADUSDT", "bid1Price": "0", "ask1Price": "0"},
        ]}})
        quotes = await ex.get_quotes()
        self.assertEqual([q.symbol for q in quotes], ["FOOUSDT", "1000PEPEUSDT"])
        foo, pepe = quotes
        self.assertEqual((foo.bid, foo.funding_rate, foo.funding_hours, foo.next_funding_ms), (1.09, 0.0001, 4.0, 1700000000000))
        self.assertAlmostEqual(foo.funding_hourly, 0.000025)
        self.assertEqual(foo.open_interest_usd, 250000.0)
        self.assertEqual((pepe.base, pepe.bid, pepe.funding_rate), ("PEPE", 0.01, None))
        self.assertEqual(ex._get.calls[0][1], {"category": "linear"})

    async def test_bingx_with_and_without_funding(self):
        ticker = {"code": 0, "data": [
            {"symbol": "FOO-USDT", "lastPrice": "1.1", "bidPrice": "1.09", "askPrice": "1.11", "quoteVolume": "5000000"},
            {"symbol": "1000BAR-USDT", "lastPrice": "2", "quoteVolume": "1"},
            {"symbol": "BAZ-USDC", "lastPrice": "2"},
        ]}
        ex = BingX()
        ex._get = FakeGet(ticker)
        ex._funding = lambda: asyncio.sleep(0, {"FOO-USDT": {"lastFundingRate": "0.0002", "nextFundingTime": 1700000000000}})
        foo, bar = await ex.get_quotes()
        self.assertEqual((foo.base, foo.bid, foo.funding_rate, foo.funding_hours), ("FOO", 1.09, 0.0002, 8.0))
        self.assertEqual((bar.base, bar.bid, bar.funding_rate), ("BAR", 0.002, None))
        # the premium index request fails: prices still work, funding is just missing
        ex2 = BingX()
        ex2._get = FakeGet(ticker, {"code": 100400, "msg": "bad"})
        quotes = await ex2.get_quotes()
        self.assertEqual(len(quotes), 2)
        self.assertIsNone(quotes[0].funding_rate)
        with self.assertRaises(VenueError):
            bad = BingX()
            bad._get = FakeGet({"code": 100400, "msg": "bad"})
            await bad.get_quotes()

    async def test_mexc(self):
        ex = Mexc()
        ex._get = FakeGet({"success": True, "data": [
            {"symbol": "FOO_USDT", "lastPrice": 1.1, "bid1": 1.09, "ask1": 1.11, "amount24": 5000000, "fundingRate": 0.0003},
            {"symbol": "BAR_USDT", "lastPrice": 2, "amount24": 1},
            {"symbol": "BAZ_USDC", "lastPrice": 2},
            {"symbol": "DEAD_USDT", "lastPrice": 0},
        ]})
        foo, bar = await ex.get_quotes()
        self.assertEqual((foo.symbol, foo.bid, foo.volume24, foo.funding_rate), ("FOO_USDT", 1.09, 5_000_000, 0.0003))
        self.assertEqual((bar.bid, bar.funding_rate), (2.0, None))
        ex._get = FakeGet({"success": False, "code": 500})
        with self.assertRaises(VenueError):
            await ex.get_quotes()


class StrategyTests(unittest.TestCase):
    def test_price_edge_direction_and_costs(self):
        cex = quote("bybit", bid=1.03, ask=1.031)
        dex = quote("hyperliquid", bid=1.0, ask=1.001, oi=500_000)
        opp, why = check(dex, cex, settings())
        self.assertEqual(why, "")
        self.assertEqual((opp.short.venue, opp.long.venue), ("bybit", "hyperliquid"))
        self.assertAlmostEqual(opp.edge_pct, (1.03 / 1.001 - 1) * 100, places=6)
        self.assertAlmostEqual(opp.fees_pct, 2 * (0.055 + 0.045), places=9)
        self.assertEqual(opp.kind, "price")
        self.assertFalse(opp.funding_known)
        self.assertAlmostEqual(opp.net_pct, opp.edge_pct - opp.exit_cost_pct - opp.fees_pct, places=9)
        self.assertAlmostEqual(opp.net_usdt, opp.net_pct * 10, places=9)

    def test_dex_more_expensive_flips_the_legs(self):
        cex = quote("bybit", bid=1.0, ask=1.001)
        dex = quote("hyperliquid", bid=1.03, ask=1.031, oi=500_000)
        opp, _ = check(dex, cex, settings())
        self.assertEqual((opp.short.venue, opp.long.venue), ("hyperliquid", "bybit"))

    def test_funding_sign_and_normalization(self):
        # the short leg receives 0.08% per 8h = 0.01%/h, the long leg pays 0.001%/h on an hourly venue
        short = quote("bybit", funding=0.0008, hours=8)
        long = quote("hyperliquid", funding=0.00001, hours=1)
        opp = evaluate_direction(short, long, settings())
        self.assertTrue(opp.funding_known)
        self.assertAlmostEqual(opp.funding_pct, (0.0001 - 0.00001) * 8 * 100, places=9)
        self.assertEqual(opp.kind, "funding")  # the price part is negative (fees), funding is positive
        # a negative rate on the short leg is a cost
        neg = evaluate_direction(quote("bybit", funding=-0.0008), long, settings())
        self.assertLess(neg.funding_pct, 0)
        self.assertEqual(neg.kind, "price")

    def test_funding_can_make_a_signal_alone(self):
        s = settings(min_profit_usdt=1.0)
        short = quote("bybit", bid=1.0, ask=1.0, funding=0.004, hours=8)  # 0.5%/h... very high on purpose
        long = quote("hyperliquid", bid=1.0, ask=1.0, funding=0.0, hours=1, oi=1e6)
        opp, why = check(long, short, s)
        self.assertEqual(why, "")
        self.assertEqual(opp.kind, "funding")
        self.assertGreater(opp.net_usdt, 1.0)

    def test_filters(self):
        s = settings()
        good_dex = quote("hyperliquid", bid=1.0, ask=1.001, oi=500_000)
        good_cex = quote("bybit", bid=1.03, ask=1.031)
        self.assertEqual(check(quote("hyperliquid", volume=10, oi=500_000), good_cex, s)[1], "volume")
        self.assertEqual(check(good_dex, quote("bybit", volume=10), s)[1], "volume")
        self.assertEqual(check(quote("hyperliquid", bid=1.0, ask=1.001, oi=10), good_cex, s)[1], "DEX open interest")
        self.assertEqual(check(good_dex, quote("bybit", bid=2.0, ask=2.001), s)[1], "spread above maximum")
        self.assertEqual(check(good_dex, quote("bybit", bid=1.0005, ask=1.0015), s)[1], "profit below minimum")

    def test_message(self):
        cex = quote("bybit", bid=1.03, ask=1.031, funding=0.0001, symbol="FOOUSDT", oi=1_000_000)
        dex = quote("hyperliquid", bid=1.0, ask=1.001, funding=0.00001, hours=1, symbol="FOO", oi=500_000)
        opp, _ = check(dex, cex, settings())
        text = opportunity_message(opp)
        self.assertIn("short Bybit / long Hyperliquid", text)
        self.assertIn("https://app.hyperliquid.xyz/trade/FOO", text)
        self.assertIn("https://www.bybit.com/trade/usdt/FOOUSDT", text)
        self.assertIn("Funding over 8h", text)
        self.assertIn("Net profit", text)
        nofund = opportunity_message(check(quote("hyperliquid", bid=1.0, ask=1.001, oi=5e5), quote("bybit", bid=1.03, ask=1.031), settings())[0])
        self.assertIn("no data", nofund)


class FakeVenue:
    def __init__(self, quotes=None, error=None):
        self.quotes, self.error = quotes or [], error

    async def get_quotes(self):
        if self.error:
            raise VenueError(self.error)
        return self.quotes

    async def close(self):
        pass


class ScannerTests(unittest.IsolatedAsyncioTestCase):
    def make(self, venues, **kw):
        sent = []

        async def notify(text):
            sent.append(text)

        s = settings(dex_venues=["hyperliquid"], cex_venues=[v for v in venues if v != "hyperliquid"], **kw)
        return Scanner(s, venues, notify), sent

    def venues(self):
        return {
            "hyperliquid": FakeVenue([quote("hyperliquid", bid=1.0, ask=1.001, symbol="FOO", oi=5e5)]),
            "bybit": FakeVenue([quote("bybit", bid=1.03, ask=1.031)]),
        }

    async def test_one_message_per_opportunity(self):
        sc, sent = self.make(self.venues())
        self.assertEqual(await sc.tick(), 1)
        for _ in range(3):
            await sc.tick()
        self.assertEqual(len(sent), 1)

    async def test_open_and_close_messages_then_again(self):
        v = self.venues()
        sc, sent = self.make(v)
        await sc.tick()
        self.assertEqual(len(sent), 1)
        v["bybit"].quotes = [quote("bybit", bid=1.0, ask=1.001)]  # converged: the paper trade is closed
        await sc.tick()
        self.assertEqual(len(sent), 2)
        self.assertIn("closed after", sent[1])
        self.assertIn("spread converged", sent[1])
        v["bybit"].quotes = [quote("bybit", bid=1.03, ask=1.031)]
        await sc.tick()
        self.assertEqual(len(sent), 3)  # a new opportunity is announced again

    async def test_signal_flicker_does_not_close_or_resend(self):
        v = self.venues()
        sc, sent = self.make(v)
        await sc.tick()
        v["bybit"].quotes = [quote("bybit", bid=1.0305, ask=1.0315, volume=1)]  # filtered out for a pass, no signal
        await sc.tick()
        v["bybit"].quotes = [quote("bybit", bid=1.03, ask=1.031)]
        await sc.tick()
        self.assertEqual(len(sent), 1)  # the trade stayed open, nothing new to say

    async def test_repeat_sec(self):
        sc, sent = self.make(self.venues(), repeat_sec=1e-9)
        await sc.tick()
        await sc.tick()
        self.assertEqual(len(sent), 2)

    async def test_best_cex_per_coin_and_failed_venue(self):
        v = self.venues()
        v["bingx"] = FakeVenue([quote("bingx", bid=1.05, ask=1.051, symbol="FOO-USDT")])
        v["mexc"] = FakeVenue(error="down")
        sc, sent = self.make(v)
        self.assertEqual(await sc.tick(), 1)
        self.assertIn("short BingX / long Hyperliquid", sent[0])  # more profitable than Bybit

    async def test_all_venues_down_raises(self):
        sc, _ = self.make({"hyperliquid": FakeVenue(error="down"), "bybit": FakeVenue(error="down")})
        with self.assertRaises(VenueError):
            await sc.tick()

    async def test_black_list_and_no_match(self):
        sc, sent = self.make(self.venues(), black_list={"FOO"})
        self.assertEqual(await sc.tick(), 0)
        v = self.venues()
        v["bybit"].quotes = [quote("bybit", base="BAR", bid=1.03, ask=1.031)]
        sc, _ = self.make(v)
        self.assertEqual(await sc.tick(), 0)


def hl(bid=1.0, ask=1.001, **kw):
    return quote("hyperliquid", bid=bid, ask=ask, symbol="FOO", oi=5e5, **kw)


def by(bid, ask=None, **kw):
    return quote("bybit", bid=bid, ask=bid + 0.001 if ask is None else ask, **kw)


def index(*qs):
    return {(q.venue, q.symbol): q for q in qs}


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.s = settings()
        self.open_quotes = (by(1.03, 1.031), hl())

    def opp(self, *qs, **kw):
        qs = qs or self.open_quotes
        d, c = (qs[1], qs[0])
        return check(d, c, kw.get("s", self.s))[0]

    def journal(self, path=""):
        return Journal(path, self.s)

    def test_converged_win(self):
        path = os.path.join(tempfile.mkdtemp(), "log.csv")
        j = self.journal(path)
        o = self.opp()
        self.assertEqual(j.update([o], index(*self.open_quotes), now=0), [])
        self.assertEqual(j.last_opened, {"FOO:bybit>hyperliquid"})
        self.assertEqual(j.update([o], index(*self.open_quotes), now=60), [])  # still open, no second trade
        self.assertEqual(j.last_opened, set())
        closed = j.update([], index(by(1.0, 1.001), hl()), now=720)
        self.assertEqual(len(closed), 1)
        c = closed[0]
        self.assertEqual(c.reason, "converged")
        self.assertAlmostEqual(c.minutes, 12.0)
        short_pnl, long_pnl = (1.03 - 1.001) / 1.03 * 100, (1.0 - 1.001) / 1.001 * 100
        self.assertAlmostEqual(c.pnl_pct, short_pnl + long_pnl - o.fees_pct, places=6)
        self.assertAlmostEqual(c.pnl_usdt, c.pnl_pct / 100 * 1000, places=6)
        st = j.stats("FOO")
        self.assertEqual((st.closed, st.wins, st.losses), (1, 1, 0))
        with open(path, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual((rows[0]["reason"], rows[0]["base"], rows[0]["minutes"]), ("converged", "FOO", "12.0"))
        # statistics survive a restart
        again = self.journal(path).stats("FOO")
        self.assertEqual((again.closed, again.wins), (1, 1))
        self.assertAlmostEqual(again.total_pct, st.total_pct, places=2)

    def test_stop_loss(self):
        j = self.journal()
        o = self.opp()
        j.update([o], index(*self.open_quotes), now=0)
        closed = j.update([o], index(by(1.10, 1.101), hl()), now=60)  # the short leg runs away
        self.assertEqual(closed[0].reason, "stop-loss")
        self.assertLess(closed[0].pnl_pct, -1.0)
        self.assertEqual(j.stats("FOO").losses, 1)
        # the signal still holds: no new trade is opened until it disappears once
        self.assertEqual(j.update([o], index(*self.open_quotes), now=120), [])
        self.assertEqual(j.last_opened, set())
        j.update([], index(by(1.0, 1.001), hl()), now=180)
        j.update([o], index(*self.open_quotes), now=240)
        self.assertEqual(j.last_opened, {"FOO:bybit>hyperliquid"})

    def test_wide_books_do_not_trigger_the_stop_loss_by_themselves(self):
        # a thin market: 2% between bid and ask on both venues; nothing moves, so nothing may be stopped
        wide = (by(1.10, 1.122), hl(bid=1.0, ask=1.02))
        o = check(wide[1], wide[0], self.s)[0]
        self.assertIsNotNone(o)
        j = self.journal()
        j.update([o], index(*wide), now=0)
        for i in range(1, 6):
            self.assertEqual(j.update([o], index(*wide), now=i * 60), [])
        t = j._open["FOO"]
        self.assertLess(t.pnl_pct, -1.0)  # closing now would cost more than the stop-loss...
        self.assertAlmostEqual(t.pnl_pct, t.entry_mark_pct)  # ...but that cost is not a loss since the entry
        # a real adverse move still stops it
        moved = (by(1.20, 1.224), wide[1])
        self.assertEqual(j.update([o], index(*moved), now=400)[0].reason, "stop-loss")

    def test_time_limit(self):
        j = self.journal()
        o = self.opp()
        j.update([o], index(*self.open_quotes), now=0)
        self.assertEqual(j.update([], index(*self.open_quotes), now=7 * 3600), [])
        closed = j.update([], index(*self.open_quotes), now=8 * 3600 + 1)
        self.assertEqual(closed[0].reason, "time limit")

    def test_funding_trade_does_not_close_on_price_and_accrues_funding(self):
        s = settings(min_profit_usdt=1.0)
        short = quote("bybit", bid=1.0, ask=1.0, funding=0.004, hours=8)  # 0.05%/h
        long = hl(bid=1.0, ask=1.0, funding=0.0, hours=1)
        o = check(long, short, s)[0]
        self.assertEqual(o.kind, "funding")
        j = Journal("", s)
        j.update([o], index(short, long), now=0)
        self.assertEqual(j.update([o], index(short, long), now=3600), [])  # price edge is zero: not "converged"
        t = j._open["FOO"]
        self.assertAlmostEqual(t.funding_pct, 0.05, places=6)  # one hour of the difference
        closed = j.update([o], index(short, long), now=8 * 3600 + 1)
        self.assertEqual(closed[0].reason, "time limit")
        self.assertGreater(closed[0].pnl_pct, 0)

    def test_missing_quote_keeps_the_trade(self):
        j = self.journal()
        o = self.opp()
        j.update([o], index(*self.open_quotes), now=0)
        self.assertEqual(j.update([], index(hl()), now=60), [])  # Bybit did not answer
        self.assertEqual(j.open_bases(), {"FOO"})

    def test_stats_counts_draws_and_totals(self):
        j = self.journal()
        j._records = [(__import__("datetime").datetime.now(), "FOO", 4.0, p, p * 10) for p in (1.0, 0.02, -0.5)]
        st = j.stats("FOO")
        self.assertEqual((st.wins, st.draws, st.losses), (1, 1, 1))
        self.assertAlmostEqual(st.total_pct, 0.52)
        self.assertAlmostEqual(st.total_usdt, 5.2)
        self.assertIsNone(j.stats("BAR"))
        self.assertEqual(j.stats().closed, 3)

    def test_close_message(self):
        from utils.format import close_message
        j = self.journal()
        o = self.opp()
        j.update([o], index(*self.open_quotes), now=0)
        c = j.update([], index(by(1.0, 1.001), hl()), now=720)[0]
        text = close_message(c, j.stats("FOO"), j.stats())
        self.assertIn("✅ FOO: short Bybit / long Hyperliquid closed after 12 min (spread converged)", text)
        self.assertIn("Win/Draw/Lose 1/0/0", text)
        self.assertIn("All coins", text)
        self.assertIn("nothing was traded", text)


class ConfigTests(unittest.TestCase):
    def test_validation(self):
        Settings().validate()
        for bad in (Settings(cex_venues=["hyperliquid"]), Settings(dex_venues=["bybit"]), Settings(cex_venues=["okx"]),
                    Settings(cex_venues=[])):
            with self.assertRaises(ValueError):
                bad.validate()


if __name__ == "__main__":
    unittest.main()
