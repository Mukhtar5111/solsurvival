from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import uvicorn
from solsurvival.backtester import run_survival_backtest
from solsurvival.coingecko_client import CoinGeckoClient
from solsurvival.config import get_settings
from solsurvival.models import BacktestRequest
from solsurvival.solana_rpc import SolanaRpcClient


async def _cmd_pools(mode: str, query: str | None, limit: int) -> None:
    cg = CoinGeckoClient()
    pools = await cg.list_solana_pools(mode=mode, query=query, limit=limit)
    print(f"{'Pool':<22} {'Tier':<10} {'Liquidity':>13} {'24h Vol':>13} {'Price USD':>12}  Address")
    print("-" * 108)
    for p in pools:
        print(
            f"{p.name[:21]:<22} {p.liquidity_tier:<10} "
            f"${p.reserve_usd:>12,.0f} ${p.volume_24h_usd:>12,.0f} "
            f"${p.price_usd:>11.6f}  {p.pool_address}"
        )


async def _cmd_backtest(args: argparse.Namespace) -> None:
    cg = CoinGeckoClient()
    rpc = SolanaRpcClient()
    req = BacktestRequest(
        pool_address=args.pool,
        strategy=args.strategy,
        timeframe=args.timeframe,
        aggregate=args.aggregate,
        trade_size_usd=args.trade_size,
        initial_capital_usd=args.capital,
    )
    pool = await cg.get_pool(req.pool_address)
    candles = await cg.get_pool_ohlcv(req.pool_address, req.timeframe, req.aggregate, req.candle_limit)
    risk = await rpc.audit_token_mint(pool.base_mint, reserve_usd=pool.reserve_usd)
    sol_usd, sol_chg = await cg.get_sol_spot()
    res = run_survival_backtest(pool, candles, risk, req, sol_spot_usd=sol_usd, sol_24h_change_pct=sol_chg)

    if args.json:
        print(json.dumps(res.model_dump(), indent=2))
        return

    print(f"\n=== SolSurvival Report: {res.pool.name} ({res.pool.dex}) ===")
    print(f"Liquidity: ${res.pool.reserve_usd:,.0f} ({res.pool.liquidity_tier}) | 1% Impact Ceiling: ${res.max_safe_order_usd:,.0f}")
    print(f"Solana Onchain Safety: {res.solana_risk.safety_score}/100 (Mint revoked={res.solana_risk.mint_authority_revoked}, Freeze revoked={res.solana_risk.freeze_authority_revoked}, Top10={res.solana_risk.top10_holder_pct}%)")
    print(f"Naive Return:     {res.naive.net_return_pct:+.2f}% | Max DD: {res.naive.max_drawdown_pct:.2f}% | Trades: {res.naive.total_trades}")
    print(f"Realistic Return: {res.realistic.net_return_pct:+.2f}% | Max DD: {res.realistic.max_drawdown_pct:.2f}% | MC95 DD: {res.realistic.mc_95_drawdown_pct:.2f}%")
    print(f"Hidden Friction Drag: -{res.slippage_drag_pct:.2f}% (Avg RT Slippage: {res.realistic.avg_roundtrip_slippage_bps:.1f} bps | Fees: ${res.realistic.total_fees_usd:.2f})")
    print(f"Verdict: {res.survival_verdict}")
    for r in res.verdict_reasons:
        print(f"  - {r}")
    print("\nData provided by CoinGecko / On-chain data provided by GeckoTerminal (https://www.coingecko.com/en/api)")


def main() -> int:
    parser = argparse.ArgumentParser(description="SolSurvival — Solana DEX Backtester & Onchain Risk Lab")
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="Run the SolSurvival web dashboard & API")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)

    p_pools = sub.add_parser("pools", help="List live Solana DEX pools from CoinGecko Onchain")
    p_pools.add_argument("--mode", default="trending", choices=["trending", "new", "top"])
    p_pools.add_argument("--query", default=None)
    p_pools.add_argument("--limit", type=int, default=12)

    p_bt = sub.add_parser("backtest", help="Run naive vs AMM-slippage backtest on a Solana pool")
    p_bt.add_argument("pool", help="Solana pool address")
    p_bt.add_argument("--strategy", default="ema_pullback", choices=["ema_pullback", "volatility_breakout", "rsi_mean_reversion"])
    p_bt.add_argument("--timeframe", default="hour", choices=["minute", "hour", "day"])
    p_bt.add_argument("--aggregate", type=int, default=1)
    p_bt.add_argument("--trade-size", type=float, default=1000.0)
    p_bt.add_argument("--capital", type=float, default=10000.0)
    p_bt.add_argument("--json", action="store_true")

    args = parser.parse_args()
    settings = get_settings()

    if args.command in (None, "serve"):
        host = getattr(args, "host", None) or settings.host
        port = getattr(args, "port", None) or settings.port
        uvicorn.run("solsurvival.api:app", host=host, port=port, app_dir=str(SRC_DIR))
        return 0
    if args.command == "pools":
        asyncio.run(_cmd_pools(args.mode, args.query, args.limit))
        return 0
    if args.command == "backtest":
        asyncio.run(_cmd_backtest(args))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
