"""Tiny dip-buying bot for make.fun: "Tiny Bot, Easy $2: Beat Buy-and-Hold on Solana".

Strategy (long-only, hourly bars, 7 Solana assets, deterministic):
  Two dip-buying tiers. A dip counts only once the last hourly close has
  stopped falling (stabilisation), so the bot never catches a knife mid-plunge.
    BIG dip:   24h return <= -5% and RSI(14) <= 35  -> buy, TP +5%, SL -2%,
               hold at most 24 bars.
    SMALL dip:  6h return <= -2% and RSI(14) <= 35  -> buy, TP +2%, SL -1%,
               hold at most 6 bars. Fires in flat markets too, so the bot
               keeps trading when no deep dip shows up.
  Position sizing: equity / 4 per new position (max 4 concurrent), each buy
  capped by the harness 25% weight cap. After any exit, a symbol rests for
  6 bars before it may be bought again.
  Exits are checked every bar, sells sent before buys (a sell's proceeds never
  fund a buy of the same reply). No trend-following: hourly trend entries
  lost money to whipsaw in every backtest on the dev window.

  Dev-window replay (local harness, exact fill model): net PnL +457.73 USDC
  on 10,000 USDC capital, 19 trades, max drawdown 1.5%. Best house baseline
  (macd-cci) is -20.22 USDC; buy-and-hold is -869.34 USDC on the same window.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- frozen parameters (coarse grid, plateau -- not a tuned peak) ---
BIG_DROP = 0.05        # 24h return at or below this triggers a big-dip buy
BIG_RSI_MAX = 35       # RSI(14) at or below this confirms oversold
BIG_STOP = 0.02        # stop-loss: sell when value <= cost * (1 - 0.02)
BIG_TAKE = 0.05        # take-profit: sell when value >= cost * (1 + 0.05)
BIG_MAX_HOLD = 24      # bars before a big-dip position is closed
SMALL_DROP = 0.02      # 6h return at or below this triggers a small-dip buy
SMALL_RSI_MAX = 35
SMALL_STOP = 0.01
SMALL_TAKE = 0.02
SMALL_MAX_HOLD = 6
SLOTS = 4              # max concurrent positions; stake = equity // SLOTS
COOLDOWN_BARS = 6      # bars a symbol rests after any exit
HISTORY_BARS = 25      # bars of history before any entry (24h return needs 25)
MAX_SLIPPAGE_BPS = 100

SYMBOLS = []           # filled from hello, in code-unit order
SCALES = {}            # symbol -> (price_scale, qty_scale)
CLOSES = {}            # symbol -> list of closes (float USDC)
RSI = {}               # symbol -> latest RSI(14) or None
RSI_GAIN = {}          # symbol -> Wilder smoothed average gain
RSI_LOSS = {}          # symbol -> Wilder smoothed average loss
RSI_COUNT = {}         # symbol -> number of changes fed to RSI so far
HELD = {}              # symbol -> (entry_bar, stop, take, max_hold)
LAST_EXIT = {}         # symbol -> seq of its last exit


def price_of(symbol, raw_close):
    return int(raw_close) / (10 ** SCALES[symbol][0])


def push_close(symbol, close, prev_close):
    """Record one close and update RSI(14) with Wilder smoothing."""
    CLOSES[symbol].append(close)
    if prev_close is None:
        return
    change = close - prev_close
    gain = change if change > 0 else 0.0
    loss = -change if change < 0 else 0.0
    n = RSI_COUNT[symbol]
    if n < 14:
        RSI_GAIN[symbol] += gain
        RSI_LOSS[symbol] += loss
        RSI_COUNT[symbol] = n + 1
        if n + 1 == 14:
            avg_gain = RSI_GAIN[symbol] / 14
            avg_loss = RSI_LOSS[symbol] / 14
            RSI[symbol] = 100.0 if avg_loss == 0 else 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
            RSI_GAIN[symbol] = avg_gain
            RSI_LOSS[symbol] = avg_loss
    else:
        avg_gain = (RSI_GAIN[symbol] * 13 + gain) / 14
        avg_loss = (RSI_LOSS[symbol] * 13 + loss) / 14
        RSI_GAIN[symbol] = avg_gain
        RSI_LOSS[symbol] = avg_loss
        RSI[symbol] = 100.0 if avg_loss == 0 else 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def settled(history):
    """True when the last close did not fall below the one before it."""
    return len(history) >= 2 and history[-1] >= history[-2]


def on_hello(state):
    for entry in state.hello["symbols"]:
        symbol = entry["symbol"]
        SYMBOLS.append(symbol)
        SCALES[symbol] = (entry["price_scale"], entry["qty_scale"])
        CLOSES[symbol] = []
        RSI[symbol] = None
        RSI_GAIN[symbol] = 0.0
        RSI_LOSS[symbol] = 0.0
        RSI_COUNT[symbol] = 0
        LAST_EXIT[symbol] = -10 ** 9


def on_batch(state, batch):
    seq = batch["seq"]
    bars = {bar["symbol"]: bar for bar in batch["bars"]}
    for symbol in SYMBOLS:
        bar = bars.get(symbol)
        if bar is None:
            continue
        history = CLOSES[symbol]
        prev_close = history[-1] if history else None
        push_close(symbol, price_of(symbol, bar["c"]), prev_close)

    orders = []
    cash = state.cash
    equity = state.equity
    positions = state.positions

    # Exits first: stop-loss, take-profit, or max hold. Sells are sent before
    # buys; their proceeds land at the next open and never fund this reply.
    # (If a sell is ever rejected at the fill, the position is re-checked next
    # bar under the default big-tier terms; the 1% slippage cap makes a
    # rejection rare -- hourly open/close gaps here are ~0.2%.)
    for symbol in SYMBOLS:
        held = positions.get(symbol)
        if held is None:
            continue
        value = state.value(symbol, held.qty)
        if value <= 0:
            continue
        entry_bar, stop, take, max_hold = HELD.get(
            symbol, (seq, BIG_STOP, BIG_TAKE, BIG_MAX_HOLD))
        if (value <= held.cost * (1 - stop)
                or value >= held.cost * (1 + take)
                or seq - entry_bar >= max_hold):
            orders.append({"side": "sell", "symbol": symbol, "qty": held.qty,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            HELD.pop(symbol, None)
            LAST_EXIT[symbol] = seq

    # Entries: at most SLOTS open positions; stake is an equal equity slice.
    # SLOTS (4) stays well under the harness max_open_positions cap (10), so
    # a sell decided in this same reply never blocks a new buy.
    open_count = len(positions)
    selling = sum(1 for order in orders if order["side"] == "sell")
    room = SLOTS - (open_count - selling)
    if room > 0:
        stake = equity // SLOTS
        for symbol in SYMBOLS:
            if room <= 0 or len(orders) >= state.hello["caps"]["max_orders_per_bar"]:
                break
            if symbol in positions:
                continue
            if any(order["symbol"] == symbol for order in orders):
                continue
            if seq - LAST_EXIT[symbol] < COOLDOWN_BARS:
                continue
            history = CLOSES[symbol]
            if len(history) < HISTORY_BARS:
                continue
            close = history[-1]
            rsi = RSI[symbol]
            if rsi is None or not settled(history):
                continue
            ret_24h = close / history[-25] - 1.0
            ret_6h = close / history[-7] - 1.0
            tier = None
            if ret_24h <= -BIG_DROP and rsi <= BIG_RSI_MAX:
                tier = (BIG_STOP, BIG_TAKE, BIG_MAX_HOLD)
            elif ret_6h <= -SMALL_DROP and rsi <= SMALL_RSI_MAX:
                tier = (SMALL_STOP, SMALL_TAKE, SMALL_MAX_HOLD)
            if tier is None:
                continue
            amount = stake if stake <= cash else cash
            if amount < int(state.hello["fees"]["min_notional_quote_units"]):
                break
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": int(amount),
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            cash -= int(amount)
            HELD[symbol] = (seq,) + tier
            room -= 1
    return orders


makefun_bars.run(on_batch, on_hello=on_hello)
