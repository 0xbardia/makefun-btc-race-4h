"""BTC scalp-race bot for make.fun btc-race-4h-20261201-1000.

Three sleeves, all long-only, $1,000 start, 1-minute cbBTC bars:

  * Trend core ($300): buys when the 60-bar return is +40 bps or more, rides
    the leg behind a 90 bps trailing stop, exits when the 60-bar return turns
    below -60 bps. Catches the drift that a pure scalper misses.
  * Dip ladder ($110 slices, at most 5): buys a slice when the close sits
    25 bps or more below its 20-bar high while the 120-bar return is not
    negative (the 2-hour trend is not against us). Each slice sells at
    +45 bps or -60 bps from its own fill price.
  * Pace keeper ($110 slices): the race needs at least 20 trades in 240
    bars, and dip signals cluster. If fewer than 3 trades happened in the
    last 36 bars, buy a pace slice (crash guard: skip when the 30-bar return
    is below -120 bps). A pace slice sells at +20 bps, -25 bps, or after
    12 bars, whichever comes first, so it never blocks the keeper for long.

Everything is integer math on the bar closes (price_scale 5, returns in
basis points, truncated toward zero), no clock, no randomness, no network,
no files outside the repo, so two runs on the same data answer byte for
byte the same. Lot entry prices come from the fills the harness reports,
never from the decision bar's close.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# Amounts in quote units (USDC, 6 decimals: 1 USDC = 1,000,000).
SLICE_USDC = 110_000_000   # $110 per dip / pace slice (stays above the $100
                           # min-notional even after a -60 bps stop)
CORE_USDC = 300_000_000    # $300 trend core
MIN_NOTIONAL = 100_000_000  # $100: smallest sell value at the latest close

MAX_SLIPPAGE_BPS = 150  # fill may move at most 150 bps from the latest close

# Strategy parameters (basis points unless named otherwise).
CORE_WIN = 60          # trend window for the core entry / exit
CORE_ENTRY_BPS = 40    # 60-bar return that opens the core
CORE_EXIT_BPS = -60    # 60-bar return that closes the core
CORE_TRAIL_BPS = 90    # trailing stop below the core lot's peak close
DIP_WIN = 20           # window for the dip reference high
DIP_BPS = 25           # how far below the 20-bar high a dip buy triggers
DIP_TARGET_BPS = 45    # dip slice take-profit
DIP_STOP_BPS = 60      # dip slice stop-loss
TREND_WIN = 120        # trend filter window for dip buys
TREND_MIN_BPS = 0      # dip buys need a non-negative 120-bar return
MAX_DIP_LOTS = 5       # at most 5 dip slices open at once
PACE_TARGET_BPS = 20   # pace slice take-profit
PACE_STOP_BPS = 25     # pace slice stop-loss
PACE_HOLD_BARS = 12    # pace slice time exit
PACE_WINDOW = 36       # pace keeper looks back this many bars
PACE_MIN_TRADES = 3    # ... and buys when fewer trades than this happened
PACE_WARMUP_BARS = 60  # pace keeper needs 60 bars of history first: firing
                       # from bar 30 churns money in flat opens, while 60
                       # still leaves 180 bars to guarantee the trade count
CRASH_WIN = 30         # crash guard window
CRASH_MIN_BPS = -120   # no new buys when the 30-bar return is below this


def return_bps(now, then):
    """Return of `now` over `then`, in basis points (truncated toward zero)."""
    if then == 0:
        return 0
    return (now - then) * 10000 // then


class Lot:
    """One open slice: its kind, quantity, fill price, peak, and exit rules."""

    __slots__ = ("kind", "qty", "entry", "peak", "opened", "target", "stop",
                 "max_hold", "selling")

    def __init__(self, kind, qty, entry, opened, target, stop, max_hold):
        self.kind = kind
        self.qty = qty
        self.entry = entry
        self.peak = entry
        self.opened = opened
        self.target = target
        self.stop = stop
        self.max_hold = max_hold
        self.selling = None  # client_id of a sell order in flight, if any


class Bot:
    def __init__(self):
        self.closes = []       # one close per CBBTC bar, in arrival order
        self.last_bar_t = -1   # close time of the latest bar folded in
        self.bar_index = -1    # index of the latest bar (0-based)
        self.lots = []         # open Lots, in buy order
        self.pending = {}      # client_id -> lot spec awaiting its buy fill
        self.trade_bars = []   # bar index of every order sent (buy or sell)

    # -- helpers ---------------------------------------------------------
    def lot_value(self, state, lot):
        return state.value(SYMBOL, lot.qty)

    def send_buy(self, state, amount, kind, target, stop, max_hold):
        cid = state.client_id()
        self.pending[cid] = (kind, target, stop, max_hold)
        self.trade_bars.append(self.bar_index)
        return {"side": "buy", "symbol": SYMBOL, "client_id": cid,
                "notional_quote_units": amount,
                "max_slippage_bps": MAX_SLIPPAGE_BPS}

    def send_sell(self, state, lot):
        cid = state.client_id()
        lot.selling = cid
        self.trade_bars.append(self.bar_index)
        return {"side": "sell", "symbol": SYMBOL, "client_id": cid,
                "qty": lot.qty, "max_slippage_bps": MAX_SLIPPAGE_BPS}

    # -- fills -----------------------------------------------------------
    def apply_fills(self, batch):
        for fill in batch.get("fills", []):
            if fill.get("symbol") != SYMBOL:
                continue
            cid = fill.get("client_id")
            status = fill.get("status")
            if fill.get("side") == "buy" and cid in self.pending:
                kind, target, stop, max_hold = self.pending.pop(cid)
                if status == "filled":
                    price = int(fill["price"])
                    self.lots.append(Lot(kind, int(fill["qty"]), price,
                                         self.bar_index, target, stop, max_hold))
                # a rejected buy simply never becomes a lot
            elif fill.get("side") == "sell":
                for lot in self.lots:
                    if lot.selling == cid:
                        if status == "filled":
                            self.lots.remove(lot)
                        else:
                            # rejected (e.g. max slippage): free the lot
                            # so it can be sold again on a later bar
                            lot.selling = None
                        break

    # -- strategy --------------------------------------------------------
    def on_batch(self, state, batch):
        bar = state.latest.get(SYMBOL)
        close = state.close(SYMBOL)
        if close is None:
            return []
        if bar is not None and bar["t"] != self.last_bar_t:
            self.last_bar_t = bar["t"]
            self.closes.append(close)
            self.bar_index += 1

        self.apply_fills(batch)

        if state.warming_up:
            return []

        # Each sleeve is gated by its own history requirement, never by a
        # blanket warm-up: the race window is only 240 bars and starts cold,
        # so the pace keeper must be able to fire from bar 30 (crash guard)
        # and the core from bar 60, long before the dip ladder's 120-bar
        # trend filter is ready. A blanket gate would waste half the race.
        closes = self.closes
        i = self.bar_index
        c = close
        orders = []
        committed = 0  # buy notional already promised in this reply

        # --- exits (every open lot, in buy order) ---
        for lot in list(self.lots):
            if lot.selling is not None:
                continue  # a sell is already in flight for this lot
            if c > lot.peak:
                lot.peak = c
            sell = False
            if lot.kind == "core":
                if return_bps(c, lot.peak) <= -CORE_TRAIL_BPS:
                    sell = True
                elif i >= CORE_WIN and return_bps(c, closes[i - CORE_WIN]) < CORE_EXIT_BPS:
                    sell = True
            else:
                chg = return_bps(c, lot.entry)
                if chg >= lot.target or chg <= -lot.stop:
                    sell = True
                elif lot.max_hold and (i - lot.opened) >= lot.max_hold:
                    sell = True
            if sell and self.lot_value(state, lot) >= MIN_NOTIONAL:
                orders.append(self.send_sell(state, lot))

        crash = i >= CRASH_WIN and return_bps(c, closes[i - CRASH_WIN]) < CRASH_MIN_BPS

        # --- core entry ---
        has_core = any(lot.kind == "core" for lot in self.lots)
        if (i >= CORE_WIN and not has_core and not crash
                and state.cash - committed >= CORE_USDC):
            if return_bps(c, closes[i - CORE_WIN]) >= CORE_ENTRY_BPS:
                orders.append(self.send_buy(state, CORE_USDC, "core", 0, 0, 0))
                committed += CORE_USDC

        # --- dip entry ---
        n_dip = sum(1 for lot in self.lots if lot.kind == "dip")
        if (i >= max(TREND_WIN, DIP_WIN) and n_dip < MAX_DIP_LOTS and not crash
                and state.cash - committed >= SLICE_USDC):
            if return_bps(c, closes[i - TREND_WIN]) >= TREND_MIN_BPS:
                hi = max(closes[i - DIP_WIN + 1:i + 1])
                if return_bps(c, hi) <= -DIP_BPS:
                    orders.append(self.send_buy(state, SLICE_USDC, "dip",
                                                DIP_TARGET_BPS, DIP_STOP_BPS, 0))
                    committed += SLICE_USDC
                    return orders

        # --- rolling pace keeper: keep the trade count up in quiet spells ---
        if i >= PACE_WARMUP_BARS and not crash and state.cash - committed >= SLICE_USDC:
            recent = sum(1 for b in self.trade_bars if b > i - PACE_WINDOW)
            if recent < PACE_MIN_TRADES:
                orders.append(self.send_buy(state, SLICE_USDC, "pace",
                                            PACE_TARGET_BPS, PACE_STOP_BPS,
                                            PACE_HOLD_BARS))

        return orders


BOT = Bot()


def on_batch(state, batch):
    return BOT.on_batch(state, batch)


makefun_bars.run(on_batch)
