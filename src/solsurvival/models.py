from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class PoolSummary(BaseModel):
    pool_address: str
    name: str
    dex: str
    base_symbol: str
    quote_symbol: str
    base_mint: str
    price_usd: float
    reserve_usd: float
    volume_24h_usd: float
    price_change_24h_pct: float
    fdv_usd: Optional[float] = None
    buys_24h: int = 0
    sells_24h: int = 0
    pool_created_at: Optional[str] = None
    liquidity_tier: Literal["DEEP", "MID", "LONG_TAIL", "THIN_RISK"] = "LONG_TAIL"


class Candle(BaseModel):
    time: int  # Unix timestamp in seconds
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


class SolanaTokenRisk(BaseModel):
    mint_address: str
    rpc_verified: bool
    mint_authority_revoked: Optional[bool] = None
    freeze_authority_revoked: Optional[bool] = None
    decimals: Optional[int] = None
    total_supply: Optional[float] = None
    top10_holder_pct: Optional[float] = None
    largest_holder_pct: Optional[float] = None
    safety_score: int = Field(ge=0, le=100)
    risk_flags: list[str] = Field(default_factory=list)
    rpc_error: Optional[str] = None


class BacktestRequest(BaseModel):
    pool_address: str = Field(min_length=20, max_length=64)
    strategy: Literal["ema_pullback", "volatility_breakout", "rsi_mean_reversion"] = "ema_pullback"
    timeframe: Literal["minute", "hour", "day"] = "hour"
    aggregate: int = Field(default=1, ge=1, le=24)
    candle_limit: int = Field(default=240, ge=80, le=500)
    initial_capital_usd: float = Field(default=10000.0, gt=0, le=10_000_000)
    trade_size_usd: float = Field(default=1000.0, gt=0, le=1_000_000)
    dex_fee_bps: float = Field(default=25.0, ge=0.0, le=300.0)
    priority_fee_usd: float = Field(default=0.02, ge=0.0, le=25.0)
    sl_atr_mult: float = Field(default=1.5, ge=0.5, le=5.0)
    tp_atr_mult: float = Field(default=3.0, ge=1.0, le=10.0)


class EquityPoint(BaseModel):
    time: int
    equity: float


class TradeLedgerEntry(BaseModel):
    entry_time: int
    exit_time: int
    side: Literal["LONG"]
    entry_price: float
    exit_price: float
    slippage_bps: float
    fees_usd: float
    pnl_usd: float
    exit_reason: Literal["STOP_LOSS", "TAKE_PROFIT", "END_OF_DATA"]


class BacktestMetrics(BaseModel):
    final_equity_usd: float
    net_return_pct: float
    total_trades: int
    win_rate_pct: float
    profit_factor: float
    max_drawdown_pct: float
    mc_95_drawdown_pct: float
    sharpe_ratio: float
    avg_roundtrip_slippage_bps: float
    total_fees_usd: float
    total_slippage_usd: float
    equity_curve: list[EquityPoint]


class BacktestComparison(BaseModel):
    pool: PoolSummary
    solana_risk: SolanaTokenRisk
    candles: list[Candle]
    naive: BacktestMetrics
    realistic: BacktestMetrics
    slippage_drag_pct: float
    max_safe_order_usd: float
    buy_and_hold_pool_pct: float
    sol_spot_usd: Optional[float] = None
    sol_24h_change_pct: Optional[float] = None
    survival_verdict: Literal["VIABLE", "LIQUIDITY_CONSTRAINED", "HIGH_RUG_OR_SLIPPAGE_RISK"]
    verdict_reasons: list[str]
    trades: list[TradeLedgerEntry]
    data_source: str


class WalletTokenHolding(BaseModel):
    mint: str
    symbol: str
    amount: float
    price_usd: Optional[float] = None
    value_usd: Optional[float] = None
    mint_authority_revoked: Optional[bool] = None
    freeze_authority_revoked: Optional[bool] = None
    risk_flags: list[str] = Field(default_factory=list)


class WalletRiskReport(BaseModel):
    wallet_address: str
    sol_balance: float
    sol_price_usd: Optional[float] = None
    sol_value_usd: Optional[float] = None
    holdings: list[WalletTokenHolding]
    total_priced_usd: float
    unpriced_tokens_count: int
    high_risk_tokens_count: int
    warnings: list[str]
