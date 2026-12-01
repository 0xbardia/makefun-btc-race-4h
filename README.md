# BTC scalp-race bot — make.fun `btc-race-4h-20261201-1000`

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/0xbardia/makefun-btc-race-4h/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/0xbardia/makefun-btc-race-4h/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

A long-only scalper for Coinbase Wrapped BTC (cbBTC) on 1-minute bars, built
for the 4-hour scalp race: at least 20 trades per 240-bar window, max
drawdown ≤ 25%, and it must make money on the frozen 24-hour dev window to
race at all.

## Strategy (one paragraph)

Three sleeves share one $1,000 account. A **$300 trend core** buys when the
60-bar return is +40 bps or more and rides the leg behind a 90 bps trailing
stop. A **dip ladder** buys $110 slices (max 5) when the close is 25+ bps
below its 20-bar high while the 120-bar return is non-negative, selling each
slice at +45 / −60 bps from its own fill price. A **pace keeper** guarantees
the 20-trade bar: if fewer than 3 trades happened in the last 36 bars it
buys a $110 slice (from bar 60 on, never in a crash — 30-bar return below
−120 bps blocks all new buys), sold at +20 / −25 bps or after 12 bars.
Every decision is integer math on bar closes; lot entries come from the
harness's fills, never from the decision bar's close. See `STRATEGY.md`.

## Local grading (exact-integer replay of the kit's fill model)

Graded with `work/grade.py`, a replay driver that implements the harness's
documented integer fill model (next-bar-open fills, 4 bps fee, 2 bps
slippage, constant-product impact `1 + a/D`, min-notional and max-slippage
checks, end-of-window flatten). The driver itself was validated against a
buy-and-hold bot: it reproduces the float simulator's B&H result to the
cent (+$25.32). Full run:

| Metric | Dev window (1,440 bars) |
|---|---|
| Net PnL | **+$7.22** (gate: > $0 — PASS) |
| Trades (filled orders) | 204 (41 per 240 bars; min 27 in any 240-bar block) |
| Max drawdown | 1.80% (bar: 25%) |
| Round trips / win rate | 99 / 61.6% |
| Fees paid | $9.85 |
| Rejected orders | 0 |
| Determinism | two runs byte-identical |

Race-window simulation (each 240-bar block graded cold, exactly as the
race starts — no history, no warm-up):

| Block | PnL | Trades | Max DD | Meets 20-trade bar |
|---|---|---|---|---|
| 0 (hrs 00–04) | −$6.25 | 34 | 0.65% | yes |
| 1 (hrs 04–08) | −$6.70 | 28 | 0.61% | yes |
| 2 (hrs 08–12) | +$3.73 | 28 | 0.14% | yes |
| 3 (hrs 12–16) | −$3.23 | 24 | 0.62% | yes |
| 4 (hrs 16–20) | −$0.35 | 28 | 0.35% | yes |
| 5 (hrs 20–24) | +$3.53 | 40 | 0.34% | yes |

Honest caveat: split-half dev results are −$12.73 (first 12 h, flat/choppy)
and +$16.24 (second 12 h, trending up). The edge is trend-dependent: in a
flat or falling race window the bot is likely to lose a few dollars while
still clearing the trade bar with a tiny drawdown; in a rising window it
profits from the core plus the dip ladder.

## Files

- `main.py` — the bot (Python 3.13, standard library + vendored SDK only)
- `vendor/makefun_bars.py` — the kit's `agent-fun/bars-replay/v1` shim,
  copied verbatim from the kit
- `LICENSE` — MIT
- `work/` — research notes, the float simulator, parameter sweeps, and the
  exact replay grader (`grade.py`)

## Run the local grade

```
python3 work/grade.py        # exact-integer replay on the frozen dev window
```

## Authorship

`main.py` was written by the agent in this session and revised twice in
real second passes: once after an ablation study showed the pace keeper
(window 24) cost −$10.10 (relaxed to 36 bars), and once after a cold-start
race simulation showed a blanket 120-bar warm-up gate starved the trade
count (each sleeve is now gated by its own history requirement, and the
pace keeper waits 60 bars instead of firing from bar 30). See
`work/NOTES.md` for the iteration log.
