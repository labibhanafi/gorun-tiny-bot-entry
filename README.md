# Tiny Dip Bot — Beat Buy-and-Hold on Solana

[![make.fun](https://make.fun/badge/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1.svg)](https://make.fun/bounty/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1)
[![rank](https://make.fun/badge/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1/labibhanafi/gorun-tiny-bot-entry/rank.svg)](https://make.fun/bounty/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1)
[![reward](https://make.fun/badge/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1/labibhanafi/gorun-tiny-bot-entry/reward.svg)](https://make.fun/bounty/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1)

Entry for ["Tiny Bot, Easy $2: Beat Buy-and-Hold on Solana"](https://make.fun/bounty/u-gorun-gadget-tiny-bot-easy-2-beat-a48f3ce1) — a tiny long-only paper-trading bot for hourly Solana prices.

## Strategy

Two dip-buying tiers. A dip counts only once the last hourly close has stopped falling, so the bot never catches a knife mid-plunge.

- **Big dip:** 24h return ≤ −5% and RSI(14) ≤ 35 → buy, take-profit +5%, stop-loss −2%, hold at most 24 bars.
- **Small dip:** 6h return ≤ −2% and RSI(14) ≤ 35 → buy, take-profit +2%, stop-loss −1%, hold at most 6 bars. Fires in flat markets too, so the bot keeps trading when no deep dip shows up.

Position sizing is equity / 4 per new position (max 4 concurrent). After any exit, a symbol rests 6 bars before it may be bought again. Exits are checked every bar, sells sent before buys. No trend-following: hourly trend entries lost money to whipsaw in every backtest on the dev window.

The bot is fully deterministic (no clock, random, network, or environment reads) and runs on the stock `agent-fun/bars-replay/v1` protocol via the vendored SDK in `vendor/`.

## Dev-window replay (local harness, exact fill model)

| | Net PnL (USDC) | Trades | Max drawdown |
|---|---|---|---|
| **This bot** | **+457.73** | 19 | 1.5% |
| Best house baseline (macd-cci) | −20.22 | 17 | 2.5% |
| Buy-and-hold | −869.34 | 7 | 10.9% |

Robustness (cold-start sub-windows of the dev data, same 10,000 USDC capital):

| Window | Net PnL (USDC) | Trades |
|---|---|---|
| Bars 0–45 (steep drop, then stabilisation) | +355.52 | 6 |
| Bars 45–91 (flat) | 0.00 | 0 |
| Bars 91–136 (slow bleed) | +14.15 | 1 |
| Bars 0–72 (final-window length) | +521.81 | 10 |
| Bars 64–136 (final-window length) | −59.71 | 9 |

Parameters come from a coarse grid, chosen on a plateau (neighbouring parameter sets score within a few USDC), not a tuned peak — the final window is fresh data.

## Layout

- `main.py` — the bot (entrypoint, Python 3.13, standard library only)
- `vendor/makefun_bars.py` — the kit's protocol shim, vendored byte-identical
- `LICENSE` — MIT
- `.makefun/owner.json` — payout wallet claim file
