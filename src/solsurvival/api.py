from __future__ import annotations

from pathlib import Path
from typing import Optional
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .backtester import run_survival_backtest
from .coingecko_client import CoinGeckoClient
from .config import get_settings
from .models import BacktestComparison, BacktestRequest, PoolSummary, WalletRiskReport
from .solana_rpc import SolanaRpcClient

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(
    cg_client: Optional[CoinGeckoClient] = None,
    rpc_client: Optional[SolanaRpcClient] = None,
) -> FastAPI:
    settings = get_settings()
    cg = cg_client or CoinGeckoClient(settings)
    rpc = rpc_client or SolanaRpcClient(settings)

    app = FastAPI(
        title="SolSurvival — Solana DEX Backtester & Onchain Risk Lab",
        version=__version__,
    )

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/styles.css", include_in_schema=False)
    async def styles_css() -> FileResponse:
        return FileResponse(STATIC_DIR / "styles.css")

    @app.get("/engine.js", include_in_schema=False)
    async def engine_js() -> FileResponse:
        return FileResponse(STATIC_DIR / "engine.js")

    @app.get("/app.js", include_in_schema=False)
    async def app_js() -> FileResponse:
        return FileResponse(STATIC_DIR / "app.js")

    @app.get("/api/health")
    async def health() -> dict[str, object]:
        sol_price, sol_chg = await cg.get_sol_spot()
        return {
            "status": "ok",
            "version": __version__,
            "coingecko_plan": settings.coingecko_plan if settings.coingecko_api_key else "public",
            "solana_rpc_configured": bool(settings.solana_rpc_url),
            "sol_spot_usd": sol_price,
            "sol_24h_change_pct": sol_chg,
        }

    @app.get("/api/pools", response_model=list[PoolSummary])
    async def list_pools(
        mode: str = Query("trending", pattern="^(trending|new|top)$"),
        query: Optional[str] = Query(None, max_length=64),
        limit: int = Query(16, ge=1, le=30),
    ) -> list[PoolSummary]:
        try:
            return await cg.list_solana_pools(mode=mode, query=query, limit=limit)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"CoinGecko Onchain API error: {exc}") from exc

    @app.post("/api/backtest", response_model=BacktestComparison)
    async def backtest_pool(req: BacktestRequest) -> BacktestComparison:
        try:
            pool = await cg.get_pool(req.pool_address)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=f"Could not fetch Solana pool: {exc}") from exc

        try:
            candles = await cg.get_pool_ohlcv(
                req.pool_address,
                timeframe=req.timeframe,
                aggregate=req.aggregate,
                limit=req.candle_limit,
            )
            used_tf_note = ""
            if len(candles) < 45 and req.timeframe != "minute":
                # Auto-fallback to 15m candles for newly launched long-tail Solana pools
                fallback_candles = await cg.get_pool_ohlcv(
                    req.pool_address,
                    timeframe="minute",
                    aggregate=15,
                    limit=req.candle_limit,
                )
                if len(fallback_candles) > len(candles):
                    candles = fallback_candles
                    used_tf_note = " (auto-fallback to 15m for new pool)"
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Could not fetch OHLCV candles: {exc}") from exc

        if len(candles) < 45:
            raise HTTPException(
                status_code=422,
                detail=f"Pool has only {len(candles)} candles available (need >= 45). Try a slightly older pool.",
            )

        solana_risk = await rpc.audit_token_mint(pool.base_mint, reserve_usd=pool.reserve_usd)
        sol_price, sol_chg = await cg.get_sol_spot()
        source_label = (
            "CoinGecko Pro Onchain API + Solana Mainnet RPC"
            if settings.is_pro
            else "CoinGecko Onchain (GeckoTerminal) + Solana Mainnet RPC"
        ) + used_tf_note
        return run_survival_backtest(
            pool=pool,
            candles=candles,
            solana_risk=solana_risk,
            req=req,
            sol_spot_usd=sol_price,
            sol_24h_change_pct=sol_chg,
            data_source=source_label,
        )

    @app.get("/api/wallet/{wallet_address}", response_model=WalletRiskReport)
    async def audit_wallet(wallet_address: str) -> WalletRiskReport:
        sol_price, _ = await cg.get_sol_spot()
        try:
            return await rpc.audit_wallet(
                wallet_address=wallet_address,
                sol_price_usd=sol_price,
                token_prices_fn=cg.get_solana_token_prices,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Solana RPC wallet audit error: {exc}") from exc

    return app


app = create_app()
