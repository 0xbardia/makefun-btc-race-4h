# Strategy: trend core + dip ladder + pace keeper

## The problem

The race window is 240 one-minute bars. The entry must (a) make money on
the frozen 24-hour dev window, (b) make **at least 20 trades** in the race
window, each buy ≥ $100, and (c) keep max drawdown ≤ 25%. The 24-hour bot
from the earlier race made 4 trades in 24 h — that fails this race outright.

Two facts from the dev data drive the design:

- **1-minute returns are noisy** (std ≈ 7.5 bps) with only weak lag-1
  momentum (+0.11 autocorrelation). A momentum-burst scalper tested here
  lost money in every variant: the 1-bar fill lag plus ~15 bps round-trip
  cost on a $110 trade eats the edge.
- **Dip-buying works, but only in an uptrend.** Buying 25+ bps below the
  20-bar high with a non-negative 120-bar return earned +$16.30 realized
  over 60 sells (71% win rate). The same ladder with a 60-bar filter or no
  filter bled in the flat first half of the dev window.

## The three sleeves

All long-only, $1,000 start, one open position (lots tracked individually
by the bot, sold per lot). Amounts in USDC; returns in basis points.

**Trend core — $300.** Buys when the 60-bar return is ≥ +40 bps, rides
behind a 90 bps trailing stop (anchored on the fill price), exits when the
60-bar return falls below −60 bps. Ablation on the exact replay: removing
the core costs −$10.77 of dev PnL — it is the drift-capture engine.
A 45-bar entry or a 70 bps trail whipsawed badly in testing and was
rejected; 60 bars / 90 bps is the sweet spot.

**Dip ladder — $110 slices, max 5.** Buys when the close is ≥ 25 bps below
its 20-bar high **and** the 120-bar return is ≥ 0. Each slice sells at
+45 bps or −60 bps from its own fill price. The 120-bar filter is
load-bearing: shortening it to 90 bars dropped dev PnL from +$7.22 to
+$0.90 and cost −$12.80 in the first cold block. Slices are $110, not
$100, so a stop-loss sell still clears the $100 min-notional after the
price falls (a $100 lot at −60 bps is worth $99.40 and would be rejected).

**Pace keeper — $110 slices.** Dip signals cluster: in smooth trends a
pure dip ladder makes as few as 8–9 trades per 240 bars. The keeper buys
when fewer than 3 trades happened in the last 36 bars, only from bar 60
on, and never when the 30-bar return is below −120 bps (crash guard).
A pace slice sells at +20 bps, −25 bps, or after 12 bars — the time exit
bounds how long it can block the keeper. It costs roughly −$0.07 per sell
on average: cheap insurance for the trade bar. Ablation: removing it
raises dev PnL to +$16.16 but drops the worst cold block to 10 trades —
a failed entry. A 24-bar window was tried and rejected (dev PnL +$2.70,
too much churn); 36 bars is the balance.

**Cash budget.** Core $300 + 5 dip slices ($550) leaves ≥ $150 free, so the
pace keeper can always fire. Buys in one reply are counted against cash
already committed in that reply (an `insufficient_cash` rejection found
during ablation).

## What it does not do

- No shorts, no leverage, no martingale (slices are flat $110, never
  scaled up after a loss).
- No momentum chasing, no single-down-minute buying (both tested, both
  lost).
- No phase-dependent behavior: the same code runs on dev and race windows;
  the bot cannot tell them apart and does not try.
- No clock, no randomness, no network, no files outside the repo. Integer
  math only, so two runs on the same data are byte-identical (verified).

## Known weakness

The edge is trend-dependent. Split-half dev: −$12.73 in the flat first
half, +$16.24 in the trending second half. In a flat or falling race
window the bot expects to lose a few dollars while meeting the trade bar
with ~1–2% drawdown; in a rising window it expects +$3–4. That asymmetry
is accepted: failing the trade bar ranks below every entry that meets it,
so the count guarantee comes first.
