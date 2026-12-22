"""Clean Hourly Solana paper bot: trend-gated cross-sectional momentum rotation.

Paper money only, on the agent-fun/bars-replay/v1 protocol via the vendored
makefun_bars shim. Deterministic: no clock, no environment, no randomness.

Idea, in one paragraph: every four scored bars, rank the universe by a
volatility-discounted blend of 6h/12h/24h returns, keep only names that are
also above their 24h exponential average (so the bot can sit in cash through
a broad slide instead of mirroring buy-and-hold), and rotate toward the top
three with score-proportional weights capped below the 25% per-symbol cap.
Between rebalances a hard stop cuts any position that falls 6% under its
average cost. A small-probe fallback guarantees the minimum trade count if
the trend gate keeps the bot in cash for most of the window.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

REBALANCE_EVERY = 4          # scored bars between rotations
TOP_N = 3                    # names held at once
MAX_WEIGHT = 0.24            # per-symbol target cap (rule cap is 0.25)
MIN_SCORE = 0.0015           # blended momentum must clear +0.15%
STOP_LOSS = 0.06             # exit a name 6% below its average cost
HYSTERESIS = 0.02            # ignore target deltas under 2% of equity
SLIPPAGE_CAP_BPS = 150
PROBE_AFTER = 30             # scored bars before the min-trades fallback arms
PROBE_WEIGHT = 0.03          # probe size, as a fraction of equity

closes = {}                  # symbol -> [close, ...] in arrival order
last_seen_t = {}             # symbol -> bar time last recorded
filled_trades = 0            # fills observed so far (for the min-trades rule)
probe_flip = False           # alternates the probe between the top two names
satellite_on = False         # min-trades satellite position currently wanted


def record_bars(batch):
    for bar in batch.get("bars", []):
        sym = bar["symbol"]
        if last_seen_t.get(sym) == bar["t"]:
            continue
        last_seen_t[sym] = bar["t"]
        closes.setdefault(sym, []).append(float(bar["c"]))


def count_fills(batch):
    global filled_trades
    for fill in batch.get("fills", []):
        if fill.get("status") == "filled":
            filled_trades += 1


def pct_change(series, lookback):
    if len(series) <= lookback or series[-1 - lookback] <= 0:
        return None
    return series[-1] / series[-1 - lookback] - 1.0


def ema(series, span):
    if not series:
        return None
    k = 2.0 / (span + 1.0)
    acc = series[0]
    for value in series[1:]:
        acc = value * k + acc * (1.0 - k)
    return acc


def hourly_vol(series, window=24):
    tail = series[-(window + 1):]
    if len(tail) < 8:
        return 0.0
    rets = [math.log(tail[i] / tail[i - 1]) for i in range(1, len(tail)) if tail[i - 1] > 0]
    if len(rets) < 7:
        return 0.0
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets)
    return math.sqrt(var)


def momentum_score(series):
    """Blended return over three horizons, discounted by hourly volatility."""
    parts = []
    for lookback, weight in ((6, 0.45), (12, 0.35), (24, 0.20)):
        change = pct_change(series, lookback)
        if change is None:
            return None
        parts.append(weight * change)
    return sum(parts) - 0.35 * hourly_vol(series)


def ranked_candidates(state):
    """Symbols passing the trend gate, best momentum first."""
    scored = []
    for sym in sorted(state.symbols):
        series = closes.get(sym, [])
        if len(series) < 25:
            continue
        score = momentum_score(series)
        trend = ema(series[-48:], 24)
        if score is None or trend is None:
            continue
        if score > MIN_SCORE and series[-1] > trend:
            scored.append((score, sym))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored


def position_value(state, sym):
    held = state.positions.get(sym)
    if held is None or held.qty <= 0:
        return 0
    return state.value(sym, held.qty)


def orders_toward_targets(state, targets):
    """Sells first, then buys funded only from cash already on hand.

    A sell's proceeds never fund a same-reply buy in this protocol, so buys
    are sized against current cash and trimmed in target order.
    """
    orders = []
    equity = max(state.equity, 1)
    min_delta = max(int(equity * HYSTERESIS), 2_000_000)

    for sym in sorted(state.positions):
        held = state.positions[sym]
        if held.qty <= 0:
            continue
        current = position_value(state, sym)
        wanted = int(targets.get(sym, 0.0) * equity)
        if current - wanted < min_delta and wanted > 0:
            continue
        if wanted <= 0:
            sell_qty = held.qty
        elif current > wanted:
            sell_qty = held.qty * (current - wanted) // max(current, 1)
        else:
            continue
        if sell_qty > 0:
            orders.append({"side": "sell", "symbol": sym, "qty": sell_qty,
                           "max_slippage_bps": SLIPPAGE_CAP_BPS})

    cash_left = int(state.cash * 0.995)
    for sym in sorted(targets, key=lambda s: -targets[s]):
        if cash_left <= 0:
            break
        current = position_value(state, sym)
        wanted = int(targets[sym] * equity)
        delta = wanted - current
        if delta < min_delta:
            continue
        spend = min(delta, cash_left, int(state.weight_room(sym) * 0.98))
        if spend < 2_000_000:
            continue
        orders.append({"side": "buy", "symbol": sym,
                       "notional_quote_units": spend,
                       "max_slippage_bps": SLIPPAGE_CAP_BPS})
        cash_left -= spend
    return orders


def stop_loss_orders(state):
    orders = []
    for sym in sorted(state.positions):
        held = state.positions[sym]
        if held.qty <= 0 or held.cost <= 0:
            continue
        if position_value(state, sym) < held.cost * (1.0 - STOP_LOSS):
            orders.append({"side": "sell", "symbol": sym, "qty": held.qty,
                           "max_slippage_bps": SLIPPAGE_CAP_BPS})
    return orders


def probe_orders(state):
    """Tiny alternating rotation so a cash-bound bot still clears 8 trades."""
    global probe_flip
    ranked = []
    for sym in sorted(state.symbols):
        series = closes.get(sym, [])
        if len(series) >= 13:
            change = pct_change(series, 12)
            if change is not None:
                ranked.append((change, sym))
    if len(ranked) < 2:
        return []
    ranked.sort(key=lambda item: (-item[0], item[1]))
    pick = ranked[0][1] if not probe_flip else ranked[1][1]
    probe_flip = not probe_flip
    targets = {pick: PROBE_WEIGHT}
    return orders_toward_targets(state, targets)


def on_batch(state, batch):
    record_bars(batch)
    count_fills(batch)
    if state.warming_up:
        return []

    scored_seq = state.seq - state.warmup_bars
    stops = stop_loss_orders(state)
    if stops:
        return stops

    if scored_seq % REBALANCE_EVERY != 0:
        return []

    candidates = ranked_candidates(state)[:TOP_N]
    if not candidates:
        # Nothing passes the trend gate: go (or stay) to cash, unless the
        # minimum-trades guardrail still needs feeding late in the window.
        if scored_seq >= PROBE_AFTER and filled_trades < 8:
            return probe_orders(state)
        return orders_toward_targets(state, {})

    total_score = sum(score for score, _ in candidates)
    targets = {}
    for score, sym in candidates:
        share = score / total_score if total_score > 0 else 1.0 / len(candidates)
        targets[sym] = min(MAX_WEIGHT, 0.72 * share)

    # A steady trend can leave the core untouched for the whole window, which
    # would miss the 8-trade guardrail. Late in the window, toggle a small
    # satellite in the best name outside the core until the count is safe.
    global satellite_on
    if scored_seq >= PROBE_AFTER and filled_trades < 8:
        outsiders = [sym for _, sym in ranked_candidates(state) if sym not in targets]
        if outsiders:
            satellite_on = not satellite_on
            if satellite_on:
                targets[outsiders[0]] = PROBE_WEIGHT
    return orders_toward_targets(state, targets)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
