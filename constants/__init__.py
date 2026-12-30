VENUE_NAME = {"hyperliquid": "Hyperliquid", "bybit": "Bybit", "bingx": "BingX", "mexc": "MEXC"}
VENUE_LINK = {
    "hyperliquid": "https://app.hyperliquid.xyz/trade/{symbol}",
    "bybit": "https://www.bybit.com/trade/usdt/{symbol}",
    "bingx": "https://bingx.com/en/perpetual/{symbol}",
    "mexc": "https://futures.mexc.com/exchange/{symbol}",
}
# Taker fee per fill, %. Check your own fee tier and override with FEE_<VENUE>_PCT in .env
DEFAULT_FEES_PCT = {"hyperliquid": 0.045, "bybit": 0.055, "bingx": 0.05, "mexc": 0.02}
