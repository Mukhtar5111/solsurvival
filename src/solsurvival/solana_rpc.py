from __future__ import annotations

import re
import time
from typing import Any, Optional
import httpx

from .config import Settings, get_settings
from .models import SolanaTokenRisk, WalletRiskReport, WalletTokenHolding

BASE58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
SPL_TOKEN_PROGRAM_ID = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
LAMPORTS_PER_SOL = 1_000_000_000.0


def is_valid_solana_address(addr: str) -> bool:
    return bool(addr and BASE58_RE.match(addr.strip()))


def score_solana_token_risk(
    mint_authority_revoked: Optional[bool],
    freeze_authority_revoked: Optional[bool],
    top10_holder_pct: Optional[float],
    largest_holder_pct: Optional[float],
    reserve_usd: Optional[float] = None,
) -> tuple[int, list[str]]:
    """Deterministic, auditable 0-100 onchain safety score (higher = safer)."""
    score = 100
    flags: list[str] = []

    if mint_authority_revoked is False:
        score -= 30
        flags.append("Active Mint Authority: issuer can mint unlimited supply.")
    elif mint_authority_revoked is None:
        score -= 10
        flags.append("Mint authority could not be verified onchain.")

    if freeze_authority_revoked is False:
        score -= 25
        flags.append("Active Freeze Authority: issuer can freeze token accounts.")
    elif freeze_authority_revoked is None:
        score -= 5

    if largest_holder_pct is not None:
        if largest_holder_pct >= 30.0:
            score -= 25
            flags.append(f"Extreme single-account concentration ({largest_holder_pct:.1f}% of supply).")
        elif largest_holder_pct >= 15.0:
            score -= 12
            flags.append(f"Elevated single-account holding ({largest_holder_pct:.1f}% of supply).")

    if top10_holder_pct is not None:
        if top10_holder_pct >= 70.0:
            score -= 20
            flags.append(f"Top-10 accounts hold {top10_holder_pct:.1f}% of supply.")
        elif top10_holder_pct >= 45.0:
            score -= 10
            flags.append(f"Top-10 accounts hold {top10_holder_pct:.1f}% of supply.")

    if reserve_usd is not None:
        if reserve_usd < 25_000:
            score -= 20
            flags.append(f"Thin pool liquidity (${reserve_usd:,.0f}); severe exit slippage risk.")
        elif reserve_usd < 100_000:
            score -= 8
            flags.append(f"Long-tail liquidity (${reserve_usd:,.0f}); size orders conservatively.")

    return max(0, min(100, score)), flags


class SolanaRpcClient:
    """Read-only Solana Mainnet JSON-RPC client for SPL mint risk and wallet inspection."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._cache: dict[str, tuple[float, Any]] = {}

    async def _rpc(self, method: str, params: list[Any], ttl_sec: float = 90.0) -> Any:
        key = f"{method}|{params}"
        hit = self._cache.get(key)
        if hit and time.monotonic() <= hit[0]:
            return hit[1]

        payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        async with httpx.AsyncClient(timeout=15.0, verify=True) as client:
            resp = await client.post(
                self.settings.solana_rpc_url,
                json=payload,
                headers={"Content-Type": "application/json"},
            )
            resp.raise_for_status()
            body = resp.json()

        if "error" in body:
            raise RuntimeError(f"Solana RPC error ({method}): {body['error']}")
        result = body.get("result")
        self._cache[key] = (time.monotonic() + ttl_sec, result)
        return result

    async def audit_token_mint(
        self,
        mint_address: str,
        reserve_usd: Optional[float] = None,
    ) -> SolanaTokenRisk:
        clean = (mint_address or "").strip()
        if not is_valid_solana_address(clean):
            return SolanaTokenRisk(
                mint_address=clean or "unknown",
                rpc_verified=False,
                safety_score=35,
                risk_flags=["Invalid or missing SPL mint address."],
                rpc_error="Invalid Solana base58 mint address.",
            )

        try:
            acct = await self._rpc("getAccountInfo", [clean, {"encoding": "jsonParsed"}])
            val = (acct or {}).get("value") or {}
            parsed_info = (((val.get("data") or {}).get("parsed")) or {}).get("info") or {}

            mint_auth = parsed_info.get("mintAuthority")
            freeze_auth = parsed_info.get("freezeAuthority")
            decimals = int(parsed_info.get("decimals", 0))
            raw_supply = float(parsed_info.get("supply", 0))
            total_supply = raw_supply / (10 ** decimals) if decimals >= 0 else raw_supply

            mint_revoked = mint_auth is None
            freeze_revoked = freeze_auth is None

            top10_pct: Optional[float] = None
            largest_pct: Optional[float] = None
            try:
                import asyncio

                try:
                    largest = await self._rpc("getTokenLargestAccounts", [clean])
                except Exception:
                    await asyncio.sleep(0.45)
                    largest = await self._rpc("getTokenLargestAccounts", [clean])
                holders = (largest or {}).get("value") or []
                if holders and total_supply > 0:
                    amounts = []
                    for h in holders[:10]:
                        ui_amt = h.get("uiAmount")
                        if ui_amt is None and h.get("amount") is not None:
                            ui_amt = float(h["amount"]) / (10 ** decimals)
                        amounts.append(float(ui_amt or 0.0))
                    largest_pct = round(min(100.0, (amounts[0] / total_supply) * 100.0), 2) if amounts else 0.0
                    top10_pct = round(min(100.0, (sum(amounts) / total_supply) * 100.0), 2)
            except Exception:
                pass

            score, flags = score_solana_token_risk(
                mint_authority_revoked=mint_revoked,
                freeze_authority_revoked=freeze_revoked,
                top10_holder_pct=top10_pct,
                largest_holder_pct=largest_pct,
                reserve_usd=reserve_usd,
            )
            return SolanaTokenRisk(
                mint_address=clean,
                rpc_verified=True,
                mint_authority_revoked=mint_revoked,
                freeze_authority_revoked=freeze_revoked,
                decimals=decimals,
                total_supply=round(total_supply, 2),
                top10_holder_pct=top10_pct,
                largest_holder_pct=largest_pct,
                safety_score=score,
                risk_flags=flags,
            )
        except Exception as exc:
            score, flags = score_solana_token_risk(None, None, None, None, reserve_usd=reserve_usd)
            return SolanaTokenRisk(
                mint_address=clean,
                rpc_verified=False,
                safety_score=score,
                risk_flags=flags,
                rpc_error=str(exc),
            )

    async def audit_wallet(
        self,
        wallet_address: str,
        sol_price_usd: Optional[float],
        token_prices_fn,
    ) -> WalletRiskReport:
        clean = wallet_address.strip()
        if not is_valid_solana_address(clean):
            raise ValueError("Invalid Solana wallet address (expected base58 public key).")

        bal_res = await self._rpc("getBalance", [clean], ttl_sec=30.0)
        lamports = float((bal_res or {}).get("value") or 0.0)
        sol_balance = round(lamports / LAMPORTS_PER_SOL, 6)
        sol_val = round(sol_balance * sol_price_usd, 2) if sol_price_usd else None

        tok_res = await self._rpc(
            "getTokenAccountsByOwner",
            [clean, {"programId": SPL_TOKEN_PROGRAM_ID}, {"encoding": "jsonParsed"}],
            ttl_sec=45.0,
        )
        accounts = (tok_res or {}).get("value") or []
        raw_holdings: list[tuple[str, float]] = []
        for item in accounts:
            info = ((((item.get("account") or {}).get("data") or {}).get("parsed")) or {}).get("info") or {}
            mint = str(info.get("mint") or "")
            amt = float(((info.get("tokenAmount") or {}).get("uiAmount")) or 0.0)
            if mint and amt > 0:
                raw_holdings.append((mint, amt))

        # Limit RPC fan-out to top 10 non-zero SPL balances
        raw_holdings = raw_holdings[:10]
        mints = [m for m, _ in raw_holdings]
        prices: dict[str, float] = await token_prices_fn(mints) if mints else {}

        holdings: list[WalletTokenHolding] = []
        total_priced = sol_val or 0.0
        unpriced = 0
        high_risk = 0
        warnings: list[str] = []

        for mint, amt in raw_holdings:
            p_usd = prices.get(mint)
            v_usd = round(amt * p_usd, 2) if p_usd is not None else None
            if v_usd is not None:
                total_priced += v_usd
            else:
                unpriced += 1

            risk = await self.audit_token_mint(mint)
            if risk.safety_score < 60:
                high_risk += 1
            holdings.append(
                WalletTokenHolding(
                    mint=mint,
                    symbol=f"{mint[:4]}...{mint[-4:]}",
                    amount=round(amt, 4),
                    price_usd=round(p_usd, 6) if p_usd is not None else None,
                    value_usd=v_usd,
                    mint_authority_revoked=risk.mint_authority_revoked,
                    freeze_authority_revoked=risk.freeze_authority_revoked,
                    risk_flags=risk.risk_flags[:2],
                )
            )

        if high_risk > 0:
            warnings.append(f"{high_risk} SPL token(s) show active mint/freeze authority or heavy concentration.")
        if unpriced > 0:
            warnings.append(f"{unpriced} illiquid/unindexed SPL token(s) have no CoinGecko market price.")

        return WalletRiskReport(
            wallet_address=clean,
            sol_balance=sol_balance,
            sol_price_usd=sol_price_usd,
            sol_value_usd=sol_val,
            holdings=holdings,
            total_priced_usd=round(total_priced, 2),
            unpriced_tokens_count=unpriced,
            high_risk_tokens_count=high_risk,
            warnings=warnings,
        )
