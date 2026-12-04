from __future__ import annotations

import math
import numpy as np

from .models import (
    BacktestComparison,
    BacktestMetrics,
    BacktestRequest,
    Candle,
    EquityPoint,
    PoolSummary,
    SolanaTokenRisk,
    TradeLedgerEntry,
)


def compute_amm_price_impact_fraction(trade_size_usd: float, reserve_usd: float) -> float:
    """
    Constant-product AMM price impact for a single swap leg against a 50/50 pool
    with total liquidity `reserve_usd` (side depth = reserve_usd / 2).
    """
    if trade_size_usd <= 0:
        return 0.0
    if reserve_usd <= 0:
        return 0.50  # Cap at 50% impact for empty/dead pools
    side_depth = reserve_usd / 2.0
    return min(0.50, trade_size_usd / (side_depth + trade_size_usd))


def max_order_for_target_impact(reserve_usd: float, target_impact: float = 0.01) -> float:
    """Maximum single-leg USD order keeping AMM price impact <= target_impact (default 1%)."""
    if reserve_usd <= 0 or target_impact <= 0 or target_impact >= 1.0:
        return 0.0
    side_depth = reserve_usd / 2.0
    return round(side_depth * (target_impact / (1.0 - target_impact)), 2)


def _ema(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan, dtype=float)
    if len(values) < period:
        return out
    alpha = 2.0 / (period + 1.0)
    out[period - 1] = float(np.mean(values[:period]))
    for i in range(period, len(values)):
        out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1]
    return out


def _atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(close)
    out = np.full(n, np.nan, dtype=float)
    if n <= period:
        return out
    tr = np.zeros(n, dtype=float)
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
    out[period] = float(np.mean(tr[1 : period + 1]))
    for i in range(period + 1, n):
        out[i] = (out[i - 1] * (period - 1) + tr[i]) / period
    return out


def _rsi(close: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(close)
    out = np.full(n, np.nan, dtype=float)
    if n <= period:
        return out
    deltas = np.diff(close)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))
    out[period] = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))
    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        out[i] = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))
    return out


def _monte_carlo_95_dd(pnls: list[float], initial_capital: float, trials: int = 500, seed: int = 42) -> float:
    if not pnls or initial_capital <= 0:
        return 0.0
    rng = np.random.default_rng(seed)
    arr = np.array(pnls, dtype=float)
    dds = np.empty(trials, dtype=float)
    for k in range(trials):
        perm = rng.permutation(arr)
        curve = np.insert(initial_capital + np.cumsum(perm), 0, initial_capital)
        peaks = np.maximum.accumulate(curve)
        dd = np.where(peaks > 0, (peaks - curve) / peaks * 100.0, 0.0)
        dds[k] = float(np.max(dd))
    return round(float(np.percentile(dds, 95)), 2)


def _should_enter_long(
    strategy: str,
    idx: int,
    high: np.ndarray,
    low: np.ndarray,
    close: np.ndarray,
    ema_fast: np.ndarray,
    ema_slow: np.ndarray,
    rsi: np.ndarray,
) -> bool:
    if np.isnan(ema_slow[idx]) or np.isnan(rsi[idx]):
        return False

    if strategy == "ema_pullback":
        return bool(
            close[idx] > ema_slow[idx]
            and ema_fast[idx] > ema_slow[idx]
            and low[idx] <= ema_fast[idx] <= close[idx]
            and 42.0 <= rsi[idx] <= 72.0
        )

    if strategy == "volatility_breakout":
        if idx < 20:
            return False
        prior_high = float(np.max(high[idx - 16 : idx]))
        return bool(close[idx] > prior_high and close[idx] > ema_slow[idx])

    if strategy == "rsi_mean_reversion":
        if idx < 20:
            return False
        window = close[idx - 19 : idx + 1]
        mean = float(np.mean(window))
        std = float(np.std(window))
        lower_band = mean - 1.8 * std
        return bool(close[idx - 1] < lower_band and close[idx] >= lower_band and rsi[idx] <= 42.0)

    return False


def _simulate_mode(
    candles: list[Candle],
    req: BacktestRequest,
    reserve_usd: float,
    apply_friction: bool,
) -> tuple[BacktestMetrics, list[TradeLedgerEntry]]:
    n = len(candles)
    times = [c.time for c in candles]
    opens = np.array([c.open for c in candles], dtype=float)
    highs = np.array([c.high for c in candles], dtype=float)
    lows = np.array([c.low for c in candles], dtype=float)
    closes = np.array([c.close for c in candles], dtype=float)

    ema_fast = _ema(closes, 12)
    ema_slow = _ema(closes, 34)
    atr = _atr(highs, lows, closes, 14)
    rsi = _rsi(closes, 14)

    equity = float(req.initial_capital_usd)
    equity_curve: list[EquityPoint] = [EquityPoint(time=times[0], equity=round(equity, 2))]
    trades: list[TradeLedgerEntry] = []
    total_fees = 0.0
    total_slippage_usd = 0.0
    slippage_bps_list: list[float] = []

    fee_rate = (req.dex_fee_bps / 10_000.0) if apply_friction else 0.0
    priority_fee = req.priority_fee_usd if apply_friction else 0.0

    i = 36
    while i < n - 1:
        if np.isnan(atr[i]) or atr[i] <= 0:
            i += 1
            continue

        if not _should_enter_long(req.strategy, i, highs, lows, closes, ema_fast, ema_slow, rsi):
            i += 1
            continue

        notional = min(req.trade_size_usd, max(0.0, equity))
        if notional < 10.0:
            break

        # Zero look-ahead: signal on bar i fills at bar i+1 open
        raw_entry = float(opens[i + 1])
        entry_impact = compute_amm_price_impact_fraction(notional, reserve_usd) if apply_friction else 0.0
        fill_entry = raw_entry * (1.0 + entry_impact)
        # Anchor structural SL/TP levels to the unslipped market price for apples-to-apples friction comparison
        sl_price = max(raw_entry * 0.1, raw_entry - req.sl_atr_mult * float(atr[i]))
        tp_price = raw_entry + req.tp_atr_mult * float(atr[i])

        exit_idx = n - 1
        raw_exit = float(closes[-1])
        exit_reason = "END_OF_DATA"

        for j in range(i + 1, n):
            # Conservative intrabar rule: check Stop-Loss before Take-Profit
            if lows[j] <= sl_price:
                raw_exit = sl_price
                exit_idx = j
                exit_reason = "STOP_LOSS"
                break
            if highs[j] >= tp_price:
                raw_exit = tp_price
                exit_idx = j
                exit_reason = "TAKE_PROFIT"
                break

        qty = notional / fill_entry
        gross_exit_usd = qty * raw_exit
        exit_impact = compute_amm_price_impact_fraction(gross_exit_usd, reserve_usd) if apply_friction else 0.0
        fill_exit = raw_exit * (1.0 - exit_impact)

        roundtrip_fees = (notional * fee_rate) + (gross_exit_usd * fee_rate) + (2.0 * priority_fee)
        slippage_cost = (notional * entry_impact) + (gross_exit_usd * exit_impact)
        pnl = (qty * fill_exit - notional) - roundtrip_fees

        equity = max(0.0, equity + pnl)
        total_fees += roundtrip_fees
        total_slippage_usd += slippage_cost
        rt_slip_bps = (entry_impact + exit_impact) * 10_000.0
        slippage_bps_list.append(rt_slip_bps)

        equity_curve.append(EquityPoint(time=times[exit_idx], equity=round(equity, 2)))
        trades.append(
            TradeLedgerEntry(
                entry_time=times[i + 1],
                exit_time=times[exit_idx],
                side="LONG",
                entry_price=round(fill_entry, 8),
                exit_price=round(fill_exit, 8),
                slippage_bps=round(rt_slip_bps, 1),
                fees_usd=round(roundtrip_fees, 2),
                pnl_usd=round(pnl, 2),
                exit_reason=exit_reason,  # type: ignore[arg-type]
            )
        )
        i = exit_idx + 1

    if equity_curve[-1].time != times[-1]:
        equity_curve.append(EquityPoint(time=times[-1], equity=round(equity, 2)))

    pnls = [t.pnl_usd for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    total = len(trades)
    win_rate = (len(wins) / total * 100.0) if total else 0.0
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = (gross_win / gross_loss) if gross_loss > 0 else (99.99 if gross_win > 0 else 0.0)

    eq_arr = np.array([pt.equity for pt in equity_curve], dtype=float)
    peaks = np.maximum.accumulate(eq_arr)
    dd_arr = np.where(peaks > 0, (peaks - eq_arr) / peaks * 100.0, 0.0)
    max_dd = float(np.max(dd_arr)) if len(dd_arr) else 0.0

    if total > 1:
        ret_arr = np.array([p / req.trade_size_usd for p in pnls], dtype=float)
        std = float(np.std(ret_arr, ddof=1))
        sharpe = (float(np.mean(ret_arr)) / std * math.sqrt(total)) if std > 0 else 0.0
    else:
        sharpe = 0.0

    net_ret = ((equity - req.initial_capital_usd) / req.initial_capital_usd) * 100.0
    avg_slip = float(np.mean(slippage_bps_list)) if slippage_bps_list else 0.0

    metrics = BacktestMetrics(
        final_equity_usd=round(equity, 2),
        net_return_pct=round(net_ret, 2),
        total_trades=total,
        win_rate_pct=round(win_rate, 2),
        profit_factor=round(min(99.99, pf), 2),
        max_drawdown_pct=round(max_dd, 2),
        mc_95_drawdown_pct=_monte_carlo_95_dd(pnls, req.initial_capital_usd),
        sharpe_ratio=round(sharpe, 2),
        avg_roundtrip_slippage_bps=round(avg_slip, 1),
        total_fees_usd=round(total_fees, 2),
        total_slippage_usd=round(total_slippage_usd, 2),
        equity_curve=equity_curve,
    )
    return metrics, trades


def run_survival_backtest(
    pool: PoolSummary,
    candles: list[Candle],
    solana_risk: SolanaTokenRisk,
    req: BacktestRequest,
    sol_spot_usd: float | None = None,
    sol_24h_change_pct: float | None = None,
    data_source: str = "CoinGecko Onchain (GeckoTerminal) + Solana Mainnet RPC",
) -> BacktestComparison:
    if len(candles) < 45:
        raise ValueError(f"Insufficient historical candles ({len(candles)} found; need at least 45).")

    naive, _ = _simulate_mode(candles, req, pool.reserve_usd, apply_friction=False)
    realistic, trades = _simulate_mode(candles, req, pool.reserve_usd, apply_friction=True)

    slippage_drag_pct = round(naive.net_return_pct - realistic.net_return_pct, 2)
    max_safe = max_order_for_target_impact(pool.reserve_usd, target_impact=0.01)
    bh_pct = round(((candles[-1].close - candles[0].open) / candles[0].open) * 100.0, 2)

    reasons: list[str] = []
    if solana_risk.safety_score < 55:
        reasons.append(f"Low Solana onchain safety score ({solana_risk.safety_score}/100).")
    if req.trade_size_usd > max_safe and max_safe > 0:
        reasons.append(
            f"Order size (${req.trade_size_usd:,.0f}) exceeds 1% AMM impact ceiling (${max_safe:,.0f})."
        )
    if slippage_drag_pct >= 5.0:
        reasons.append(f"Liquidity friction erased {slippage_drag_pct:.2f}% of naive returns.")
    if realistic.total_trades < 5:
        reasons.append(f"Small sample size ({realistic.total_trades} trades) over tested window.")

    if solana_risk.safety_score < 55 or pool.reserve_usd < 25_000 or slippage_drag_pct >= 12.0:
        verdict = "HIGH_RUG_OR_SLIPPAGE_RISK"
    elif (max_safe > 0 and req.trade_size_usd > max_safe) or slippage_drag_pct >= 3.0 or realistic.net_return_pct <= 0:
        verdict = "LIQUIDITY_CONSTRAINED"
    else:
        verdict = "VIABLE"
        if not reasons:
            reasons.append("Pool depth, onchain token permissions, and friction-adjusted metrics pass baseline checks.")

    return BacktestComparison(
        pool=pool,
        solana_risk=solana_risk,
        candles=candles,
        naive=naive,
        realistic=realistic,
        slippage_drag_pct=slippage_drag_pct,
        max_safe_order_usd=max_safe,
        buy_and_hold_pool_pct=bh_pct,
        sol_spot_usd=sol_spot_usd,
        sol_24h_change_pct=sol_24h_change_pct,
        survival_verdict=verdict,  # type: ignore[arg-type]
        verdict_reasons=reasons,
        trades=trades[-40:],
        data_source=data_source,
    )
