# SolSurvival — 2.5-Minute Hackathon Demo Video Script

Target length: **2:15 to 2:45** (strictly under the 3-minute hackathon limit). Record in 1080p using Loom or OBS, and publish as an unlisted/public YouTube or Loom link.

---

### 0:00 – 0:25 | The Problem
- Show the SolSurvival landing workbench (`http://127.0.0.1:8000` or your live URL).
- Script: *"Most Solana DEX backtesters only show naive zero-slippage returns on surviving blue-chip tokens. On long-tail Solana pools, AMM price impact, swap fees, and active mint or freeze authorities erase naive profits fast. I built SolSurvival to expose that exact gap using CoinGecko Onchain data and live Solana Mainnet RPC."*

### 0:25 – 1:15 | Live Long-Tail Backtest (Naive vs. Reality)
- Click **New / Long-Tail** in the left Solana DEX Pools rail.
- Pick a pool with `$30K–$150K` liquidity (`LONG TAIL` badge).
- Set Order Size to `$2,500` and click **Run Survival Backtest**.
- Point to:
  1. The **Naive vs. Liquidity-Adjusted Equity Curve** (dashed naive line vs. solid realistic AMM line).
  2. **Hidden Liquidity Drag** & **1% Slippage Order Cap**.
  3. Change Order Size down to below the 1% Slippage Order Cap (e.g., `$300`) and re-run to show the slippage drag drop immediately.

### 1:15 – 1:50 | Live Solana Mainnet Onchain Audit
- Scroll to the **Solana Mainnet SPL Token Risk Audit** panel.
- Highlight live RPC results (`Mint Authority`, `Freeze Authority`, `Top-10 Holder Share`, `Safety Score 0-100`) and click **View Mint on Solscan** briefly to confirm it matches mainnet.
- Scroll down to the **Realistic Execution Ledger** showing per-trade round-trip slippage in basis points and fees.

### 1:50 – 2:20 | Solana Public Wallet Exposure Audit
- Switch to the **Solana Wallet Audit** tab.
- Click **Load Sample Public Address** (or paste your own public address).
- Show live SOL balance + SPL holdings priced with CoinGecko + automated mint/freeze authority warnings.

### 2:20 – 2:40 | CLI + Tests + Attribution Wrap-Up
- Briefly show terminal running `pytest -v` (all tests green) and `python main.py pools --mode trending`.
- Point to the visible CoinGecko & GeckoTerminal attribution in the footer and close cleanly.
