from __future__ import annotations

import asyncio
import sys
from pathlib import Path
import httpx
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from solsurvival.api import create_app
from solsurvival.backtester import (
    compute_amm_price_impact_fraction,
    max_order_for_target_impact,
    run_survival_backtest,
)
from solsurvival.models import BacktestRequest, Candle, PoolSummary, SolanaTokenRisk
from solsurvival.solana_rpc import is_valid_solana_address, score_solana_token_risk


def _make_candles(n: int = 200, seed: int = 19) -> list[Candle]:
    rng = np.random.default_rng(seed)
    price = 1.50
    out: list[Candle] = []
    t0 = 1_760_000_000
    for i in range(n):
        drift = 0.008 if (i // 35) % 2 == 0 else -0.004
        shock = float(rng.normal(0.0, 0.025))
        open_p = price
        close_p = max(0.05, open_p * (1.0 + drift + shock))
        wick = abs(float(rng.normal(0.015, 0.008)))
        high_p = max(open_p, close_p) * (1.0 + wick)
        low_p = max(0.01, min(open_p, close_p) * (1.0 - wick))
        out.append(Candle(time=t0 + i * 3600, open=open_p, high=high_p, low=low_p, close=close_p, volume=10000.0))
        price = close_p
    return out


def _make_pool(reserve_usd: float = 40_000.0) -> PoolSummary:
    return PoolSummary(
        pool_address="7qbRF6YsyGuLUVs6Y1q64bdVrfe4ZcUUz1JRdoVNUJnm",
        name="BONK / SOL",
        dex="raydium",
        base_symbol="BONK",
        quote_symbol="SOL",
        base_mint="DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
        price_usd=1.50,
        reserve_usd=reserve_usd,
        volume_24h_usd=185_000.0,
        price_change_24h_pct=4.2,
        liquidity_tier="LONG_TAIL",
    )


def test_amm_price_impact_and_safe_order_math():
    # Pool reserve = $100,000 -> side depth = $50,000.
    # A $5,000 order moves price by 5000 / 55000 = 9.0909%
    impact = compute_amm_price_impact_fraction(5_000.0, 100_000.0)
    assert pytest.approx(impact, rel=1e-4) == 5000.0 / 55000.0

    # Max order for 1% impact on $100,000 reserve (side depth $50,000): 50000 * (0.01/0.99) = $505.05
    safe = max_order_for_target_impact(100_000.0, 0.01)
    assert pytest.approx(safe, abs=0.05) == 505.05

    # Empty/dead pool returns 50% cap
    assert compute_amm_price_impact_fraction(100.0, 0.0) == 0.50


def test_solana_address_validation_and_risk_scoring():
    assert is_valid_solana_address("So11111111111111111111111111111111111111112")
    assert not is_valid_solana_address("0x1234567890abcdef")
    assert not is_valid_solana_address("short")

    safe_score, safe_flags = score_solana_token_risk(True, True, 20.0, 6.0, reserve_usd=500_000)
    assert safe_score == 100
    assert safe_flags == []

    risky_score, risky_flags = score_solana_token_risk(False, False, 82.0, 45.0, reserve_usd=12_000)
    assert risky_score == 0
    assert len(risky_flags) >= 4


@pytest.mark.parametrize("strategy", ["ema_pullback", "volatility_breakout", "rsi_mean_reversion"])
def test_realistic_backtest_never_beats_naive_when_trades_occur(strategy):
    candles = _make_candles(220, seed=21)
    pool = _make_pool(reserve_usd=40_000.0)
    risk = SolanaTokenRisk(
        mint_address=pool.base_mint,
        rpc_verified=True,
        mint_authority_revoked=True,
        freeze_authority_revoked=True,
        top10_holder_pct=28.0,
        largest_holder_pct=8.5,
        safety_score=92,
        risk_flags=[],
    )
    req = BacktestRequest(
        pool_address=pool.pool_address,
        strategy=strategy,
        trade_size_usd=2_000.0,
        initial_capital_usd=10_000.0,
    )
    res = run_survival_backtest(pool, candles, risk, req)
    assert res.naive.total_trades == res.realistic.total_trades
    if res.realistic.total_trades > 0:
        assert res.slippage_drag_pct > 0
        assert res.realistic.final_equity_usd < res.naive.final_equity_usd
        assert res.realistic.avg_roundtrip_slippage_bps > 0
    for tr in res.trades:
        assert tr.entry_time <= tr.exit_time


def test_fastapi_endpoints_with_mocked_clients():
    pool = _make_pool(reserve_usd=120_000.0)
    candles = _make_candles(160, seed=5)

    class FakeCG:
        async def get_sol_spot(self):
            return (180.25, 2.4)

        async def list_solana_pools(self, mode="trending", query=None, limit=16):
            return [pool]

        async def get_pool(self, addr):
            return pool

        async def get_pool_ohlcv(self, addr, timeframe="hour", aggregate=1, limit=240):
            return candles

        async def get_solana_token_prices(self, mints):
            return {pool.base_mint: 1.50}

    class FakeRPC:
        async def audit_token_mint(self, mint, reserve_usd=None):
            return SolanaTokenRisk(
                mint_address=mint,
                rpc_verified=True,
                mint_authority_revoked=True,
                freeze_authority_revoked=True,
                top10_holder_pct=31.0,
                largest_holder_pct=9.2,
                safety_score=92,
                risk_flags=[],
            )

    app = create_app(cg_client=FakeCG(), rpc_client=FakeRPC())

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_health = await client.get("/api/health")
            assert r_health.status_code == 200
            assert r_health.json()["sol_spot_usd"] == 180.25

            r_pools = await client.get("/api/pools?mode=trending")
            assert r_pools.status_code == 200
            assert len(r_pools.json()) == 1

            r_bt = await client.post("/api/backtest", json={"pool_address": pool.pool_address, "strategy": "ema_pullback"})
            assert r_bt.status_code == 200
            payload = r_bt.json()
            assert payload["pool"]["base_symbol"] == "BONK"
            assert payload["solana_risk"]["rpc_verified"] is True
            assert "naive" in payload and "realistic" in payload

    asyncio.run(_run())
