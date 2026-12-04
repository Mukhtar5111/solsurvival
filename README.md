---
title: SolSurvival
emoji: 📊
colorFrom: green
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
short_description: Solana DEX AMM slippage backtester and onchain SPL risk lab
---

# SolSurvival — Survivorship-Bias-Free Solana DEX Backtester & Onchain Risk Lab

**Live Demo:** https://mukhtar5111.github.io/solsurvival/  
**Built for the Long Tail Hackathon — Trading & Financial Markets with CoinGecko Data (built Dec 2026).**

Most DEX strategy backtesters hide two realities that destroy live Solana traders on long-tail pools: **constant-product AMM price impact** and **onchain SPL token risks** (active mint authority, active freeze authority, and extreme holder concentration).

**SolSurvival** puts both side by side. Select any trending, new, or long-tail Solana DEX pool, and SolSurvival runs:
1. A **Naive 0-Slippage Backtest** (what standard backtesters show),
2. A **Liquidity-Adjusted AMM Backtest** (constant-product price impact `trade_size / (reserve/2 + trade_size)`, DEX swap fees, Solana priority fees, zero-lookahead next-bar execution, conservative SL-first intrabar conflict resolution, and 500-trial Monte Carlo drawdown), and
3. A live **Solana Mainnet SPL Onchain Risk Audit** (`Mint Authority`, `Freeze Authority`, and `Top-10 Holder Concentration %`), plus a read-only **Solana Public Wallet Exposure Audit**.

---

## Quick Start (Runs in 60 Seconds, Zero API Key Required)

```bash
git clone https://github.com/Mukhtar5111/solsurvival.git
cd solsurvival

# 1. Create virtual environment & install dependencies
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt

# 2. Copy environment template (works out of the box with public CoinGecko Onchain endpoints)
cp .env.example .env

# 3. Launch the web dashboard & API
python main.py serve
```

Open **http://127.0.0.1:8000** in your browser.

### Optional: Use Your CoinGecko Analyst / Pro API Key
Edit `.env` (never commit `.env` to Git):
```env
COINGECKO_API_KEY=your_key_here
COINGECKO_PLAN=pro
```
When `COINGECKO_PLAN=pro` is set, SolSurvival automatically routes onchain and market requests through `https://pro-api.coingecko.com/api/v3/onchain` (500 RPM) using the `x-cg-pro-api-key` header.

### Headless CLI Usage

```bash
# List live trending or newly created long-tail Solana DEX pools
python main.py pools --mode new --limit 10

# Run a Naive vs. Realistic AMM slippage backtest from the terminal
python main.py backtest <SOLANA_POOL_ADDRESS> --strategy ema_pullback --trade-size 2500
```

### Run Automated Tests

```bash
pytest -v
```

---

## How CoinGecko API Is Used

SolSurvival integrates CoinGecko across four core workflows (`src/solsurvival/coingecko_client.py`):
- **Solana DEX Pool Discovery (`/networks/solana/trending_pools`, `/new_pools`, `/pools`, `/search/pools`):** Discovers deep, mid-cap, long-tail, and thin-liquidity Solana DEX pools with live USD reserve depth, 24h volume, buy/sell counts, and 24h price change.
- **Historical Pool OHLCV (`/networks/solana/pools/{pool}/ohlcv/{timeframe}`):** Feeds minute, hourly, and daily USD candles directly into both the TradingView candlestick chart and the zero-lookahead backtesting engine.
- **SOL Spot Benchmark (`/simple/price?ids=solana&vs_currencies=usd`):** Pulls live SOL/USD price and 24h change to contextualize pool performance.
- **Solana SPL Token Valuation (`/simple/token_price/solana`):** Prices every SPL token discovered during the read-only Solana Wallet Risk Audit.

---

## How Solana Is Used

SolSurvival queries **Solana Mainnet JSON-RPC** (`src/solsurvival/solana_rpc.py`, default `https://api.mainnet-beta.solana.com`) directly with read-only calls—zero private keys or mainnet funds required:
- **`getAccountInfo` (`jsonParsed`) on SPL Token Mints:** Verifies whether `mintAuthority` and `freezeAuthority` are revoked onchain and reads authoritative `decimals` and `supply`.
- **`getTokenLargestAccounts`:** Computes live **Largest Holder %** and **Top-10 Holder Concentration %** to quantify rug/whale-exit risk.
- **`getBalance` & `getTokenAccountsByOwner`:** Powers the read-only **Solana Wallet Risk Audit** tab, inspecting live SOL and SPL holdings for any public base58 Solana wallet address and cross-referencing them with CoinGecko market prices.

---

## Risk & Quantitative Methodology

- **Zero Look-Ahead Bias:** Indicators (`EMA 12/34`, `ATR 14`, `RSI 14`, `Donchian`, `Bollinger`) evaluate strictly on closed candle `t`; entries fill at candle `t + 1` open.
- **Constant-Product AMM Slippage Model:** Single-leg price impact for notional `Q` against a pool with total USD reserve `R` is modeled as `impact = Q / ((R / 2) + Q)` on both entry and exit, alongside configurable DEX swap fees (default `25 bps`) and Solana priority fees.
- **1% Slippage Order Ceiling:** Reports the exact maximum USD order size keeping single-leg AMM price impact `<= 1%`: `(R / 2) * (0.01 / 0.99)`.
- **Conservative Intrabar Ordering:** When both Stop-Loss and Take-Profit lie within the same candle's `[low, high]`, Stop-Loss is resolved first.
- **Monte Carlo Stress Test:** 500 seeded permutations of realized trade PnLs report the 95th-percentile peak-to-trough drawdown.

---

## Screenshots

### 1. Backtest Lab — Naive vs. Liquidity-Adjusted Equity Curve & Pool OHLCV
![SolSurvival Backtest Lab showing Naive vs Realistic AMM Slippage Equity Curve and CoinGecko Onchain OHLCV](docs/screenshots/01-backtest-comparison.png)

### 2. Solana Mainnet Public Wallet Exposure & SPL Rug-Risk Audit
![SolSurvival Solana Wallet Audit showing live SOL and SPL balances priced via CoinGecko with Mint and Freeze Authority flags](docs/screenshots/02-wallet-risk-audit.png)

---

## Free Live Deployment (1-Click Render / Docker)

Deploy for free using the included `render.yaml` or `Dockerfile`:
- **Render (1-Click Blueprint):** https://render.com/deploy?repo=https://github.com/Mukhtar5111/solsurvival
- **Hugging Face Spaces (Docker, no credit card):** Create a Docker Space pointing to this repository using `Dockerfile`.
- Add optional `COINGECKO_API_KEY` + `COINGECKO_PLAN=pro` in your host's secret environment variables (never commit `.env` to Git).

---

## Attribution & Disclaimer

- Data provided by [CoinGecko](https://www.coingecko.com/en/api)
- On-chain data provided by [GeckoTerminal](https://www.geckoterminal.com)

SolSurvival is an open-source research, paper-simulation, and onchain risk analysis tool. It does not execute live trades or constitute financial advice.
