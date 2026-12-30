# DEX-CEX Perp Arbitrage Bot

A Telegram bot for finding opportunities between perpetual futures on a DEX (Hyperliquid) and on CEX exchanges
(Bybit, BingX, MEXC): a price spread, a funding difference, or both. Signals only: the bot never trades and needs no API keys.

## Installation

1. Open the project folder

```
$ cd perp-arb-bot
```

2. Installing dependencies (Python 3.11+)

```
$ pip install -r requirements.txt
```

3. Rename the `.env.example` file to `.env`, enter your token from [BotFather](https://t.me/BotFather),
specify the size of one leg (VOLUME) in USDT and the minimum profit (MIN_PROFIT) in USDT.
All other settings are optional (see below).

4. Starting

```
$ python main.py
```

5. Open your bot in Telegram and send `/start`. Messages will arrive in this chat (`/stop` stops the bot).
Without a token the bot prints the messages to the console.

## How it works

The same coin is listed as a perpetual on a DEX and on a CEX. The bot shorts the contract that is more expensive and
longs the cheaper one, so the price risk is hedged. Every `POLL_INTERVAL_SEC` seconds it:

1. Loads all USDT perpetuals of every venue (one or two public requests per venue) and normalizes them:
   prices per one token (`1000PEPE`, `kPEPE` are divided by 1000), funding per hour.
2. Pairs every DEX contract with the same coin on every CEX. Pairs with low volume, low DEX open interest
   or a price gap above `MAX_SPREAD_PCT` (probably another token with the same ticker) are dropped.
3. For both directions calculates the net profit of a position of `VOLUME` USDT per leg held for `HOLD_HOURS`:
   - price edge: short bid against long ask, minus the cost of crossing both order books when closing
     (it is assumed that both prices converge);
   - funding: the short leg receives the funding rate and the long leg pays it (when the rate is positive).
     The difference of the hourly rates is multiplied by `HOLD_HOURS` and treated as constant;
   - four taker fees (open and close, both legs).
4. Keeps the best pair for every coin. If net profit is at least `MIN_PROFIT`, sends one message
   (repeated every `REPEAT_SEC` seconds if set) and starts a paper trade.
5. Follows every paper trade: it is valued on each pass as if it were closed right now (short bought back at the
   ask, long sold at the bid, funding accrued so far, minus all fees) and closed when
   - the price spread converged (below `CLOSE_EDGE_PCT`), or
   - the stop-loss is hit (result below `-STOP_LOSS_PCT`), or
   - `HOLD_HOURS` passed (time limit; the only exit of a pure funding trade).
   A closing message shows the result and the statistics (Win / Draw / Lose, average time, total, week and 24h
   result, for the coin and for all coins). Closed trades are saved to `signals_log.csv`, the statistics are restored
   from it after a restart. A coin that stops being a signal does not close its trade; after a close the same coin
   is traded again only after its signal disappears once.

Nothing is traded: the paper trade follows the prices of the alert, so real results depend on your fills.

The message type tells where the profit comes from: `price spread`, `funding difference` or `price spread + funding`.

Things to keep in mind:
- Funding is paid at fixed moments (Hyperliquid every hour, CEX usually every 8 hours, some coins more often).
  If you close just before a payment you do not get it. The message shows the time of the next payment.
- Funding rates change and can flip the sign. The funding part is an estimate, not a guarantee.
- Hyperliquid does not publish the order book in this request, so the impact prices are used as bid and ask.
  Check the real depth before trading a coin.
- The bot cannot prove that the DEX and CEX tickers are the same asset: check the contracts yourself.
- Both legs are leveraged futures: keep a safe distance to liquidation on each of them.

## Settings

| Variable | Default | Description |
|----------|---------|-------------|
| `TELEGRAM_BOT_TOKEN` | – | Token from BotFather |
| `TELEGRAM_CHAT_ID` | – | Optional. Your chat id (not the bot id). If empty, the bot writes to the chat that sent `/start` |
| `DEX_VENUES` | `hyperliquid` | DEX perpetuals to scan |
| `CEX_VENUES` | `bybit,bingx,mexc` | CEX perpetuals to scan |
| `VOLUME` | `1000` | Size of each leg in USDT used for the calculation |
| `MIN_PROFIT` | `2` | Minimum net profit in USDT |
| `HOLD_HOURS` | `8` | Assumed holding time: funding is counted for it, also the time limit of a paper trade |
| `STOP_LOSS_PCT` | `1` | Stop-loss of a paper trade: result below minus this, % of one leg |
| `CLOSE_EDGE_PCT` | `0.1` | The price spread counts as converged below this, % |
| `MAX_SPREAD_PCT` | `15` | A bigger gap between venues is treated as a wrong match |
| `MIN_DEX_VOLUME_USD` / `MIN_CEX_VOLUME_USD` | `50000` | Minimum 24h volume |
| `MIN_DEX_OI_USD` | `50000` | Minimum open interest of the DEX contract |
| `FEE_<VENUE>_PCT` | see `.env.example` | Taker fee per fill, %, for your account tier |
| `REPEAT_SEC` | `0` | 0 = one message per opportunity, otherwise repeat every N seconds |
| `JOURNAL_PATH` | `signals_log.csv` | CSV journal of closed paper trades, the source of the statistics (empty = disabled) |
| `POLL_INTERVAL_SEC` | `15` | Pause between passes |
| `BLACK_LIST` | – | Coins to skip, comma separated |
| `WATCH` | – | Coins that are always logged with the reason of the decision |

## Tests

```
$ python -m unittest discover -s tests
```
