from __future__ import annotations

import time
from typing import Any, Optional
import httpx

from .config import Settings, get_settings
from .models import Candle, PoolSummary


def classify_liquidity_tier(reserve_usd: float) -> str:
    if reserve_usd >= 1_000_000:
        return "DEEP"
    if reserve_usd >= 150_000:
        return "MID"
    if reserve_usd >= 25_000:
        return "LONG_TAIL"
    return "THIN_RISK"


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or val == "":
            return default
        return float(val)
    except (TypeError, ValueError):
        return default


def _extract_mint(rel_id: Optional[str]) -> str:
    if not rel_id:
        return ""
    return rel_id.split("_", 1)[1] if "_" in rel_id else rel_id


class CoinGeckoClient:
    """Async CoinGecko + GeckoTerminal Onchain client with TTL caching."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._cache: dict[str, tuple[float, Any]] = {}

    def _cache_get(self, key: str) -> Optional[Any]:
        entry = self._cache.get(key)
        if not entry:
            return None
        expires_at, val = entry
        if time.monotonic() > expires_at:
            self._cache.pop(key, None)
            return None
        return val

    def _cache_set(self, key: str, value: Any, ttl_sec: float = 60.0) -> Any:
        self._cache[key] = (time.monotonic() + ttl_sec, value)
        return value

    async def _get_json(self, url: str, params: Optional[dict[str, Any]] = None, ttl_sec: float = 60.0) -> Any:
        cache_key = f"{url}|{sorted((params or {}).items())}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        async with httpx.AsyncClient(timeout=15.0, verify=True) as client:
            resp = await client.get(url, params=params, headers=self.settings.coingecko_headers())
            resp.raise_for_status()
            data = resp.json()
        return self._cache_set(cache_key, data, ttl_sec=ttl_sec)

    def _parse_pool_item(self, item: dict[str, Any]) -> PoolSummary:
        attrs = item.get("attributes") or {}
        rels = item.get("relationships") or {}
        base_id = ((rels.get("base_token") or {}).get("data") or {}).get("id", "")
        dex_id = ((rels.get("dex") or {}).get("data") or {}).get("id", "solana-dex")
        name = str(attrs.get("name") or "UNKNOWN / SOL")
        parts = [p.strip() for p in name.split("/")]
        base_sym = parts[0] if parts else "TOKEN"
        quote_sym = parts[1].split()[0] if len(parts) > 1 else "SOL"

        reserve_usd = _safe_float(attrs.get("reserve_in_usd"), 0.0)
        vol_h24 = _safe_float((attrs.get("volume_usd") or {}).get("h24"), 0.0)
        chg_h24 = _safe_float((attrs.get("price_change_percentage") or {}).get("h24"), 0.0)
        tx_h24 = (attrs.get("transactions") or {}).get("h24") or {}
        fdv = attrs.get("fdv_usd")

        return PoolSummary(
            pool_address=str(attrs.get("address") or ""),
            name=name,
            dex=str(dex_id),
            base_symbol=base_sym,
            quote_symbol=quote_sym,
            base_mint=_extract_mint(base_id),
            price_usd=_safe_float(attrs.get("base_token_price_usd"), 0.0),
            reserve_usd=round(reserve_usd, 2),
            volume_24h_usd=round(vol_h24, 2),
            price_change_24h_pct=round(chg_h24, 2),
            fdv_usd=round(_safe_float(fdv), 2) if fdv is not None else None,
            buys_24h=int(tx_h24.get("buys") or 0),
            sells_24h=int(tx_h24.get("sells") or 0),
            pool_created_at=attrs.get("pool_created_at"),
            liquidity_tier=classify_liquidity_tier(reserve_usd),  # type: ignore[arg-type]
        )

    async def list_solana_pools(
        self,
        mode: str = "trending",
        query: Optional[str] = None,
        limit: int = 16,
    ) -> list[PoolSummary]:
        base = self.settings.onchain_base
        if query and query.strip():
            url = f"{base}/search/pools"
            payload = await self._get_json(url, params={"query": query.strip(), "network": "solana", "page": 1}, ttl_sec=45.0)
        elif mode == "new":
            url = f"{base}/networks/solana/new_pools"
            payload = await self._get_json(url, params={"page": 1}, ttl_sec=45.0)
        elif mode == "top":
            url = f"{base}/networks/solana/pools"
            payload = await self._get_json(url, params={"page": 1, "sort": "h24_volume_usd_desc"}, ttl_sec=60.0)
        else:
            url = f"{base}/networks/solana/trending_pools"
            payload = await self._get_json(url, params={"page": 1}, ttl_sec=45.0)

        items = payload.get("data") or []
        pools = [self._parse_pool_item(it) for it in items if isinstance(it, dict)]
        pools = [p for p in pools if p.pool_address and p.price_usd > 0]
        return pools[:limit]

    async def get_pool(self, pool_address: str) -> PoolSummary:
        base = self.settings.onchain_base
        url = f"{base}/networks/solana/pools/{pool_address.strip()}"
        payload = await self._get_json(url, ttl_sec=45.0)
        data = payload.get("data")
        if not isinstance(data, dict):
            raise ValueError(f"Pool not found on Solana: {pool_address}")
        return self._parse_pool_item(data)

    async def get_pool_ohlcv(
        self,
        pool_address: str,
        timeframe: str = "hour",
        aggregate: int = 1,
        limit: int = 240,
    ) -> list[Candle]:
        base = self.settings.onchain_base
        url = f"{base}/networks/solana/pools/{pool_address.strip()}/ohlcv/{timeframe}"
        payload = await self._get_json(
            url,
            params={"aggregate": aggregate, "limit": limit, "currency": "usd"},
            ttl_sec=60.0,
        )
        ohlcv_list = (((payload.get("data") or {}).get("attributes") or {}).get("ohlcv_list")) or []
        candles: list[Candle] = []
        for row in ohlcv_list:
            if not isinstance(row, list) or len(row) < 6:
                continue
            ts, o, h, l, c, v = row[:6]
            if _safe_float(c) <= 0:
                continue
            candles.append(
                Candle(
                    time=int(ts),
                    open=_safe_float(o),
                    high=_safe_float(h),
                    low=_safe_float(l),
                    close=_safe_float(c),
                    volume=_safe_float(v),
                )
            )
        # GeckoTerminal returns newest first; sort chronologically and deduplicate
        candles.sort(key=lambda x: x.time)
        dedup: list[Candle] = []
        seen: set[int] = set()
        for c in candles:
            if c.time not in seen:
                seen.add(c.time)
                dedup.append(c)
        return dedup

    async def get_sol_spot(self) -> tuple[Optional[float], Optional[float]]:
        url = f"{self.settings.coingecko_rest_base}/simple/price"
        try:
            data = await self._get_json(
                url,
                params={"ids": "solana", "vs_currencies": "usd", "include_24hr_change": "true"},
                ttl_sec=60.0,
            )
            sol = data.get("solana") or {}
            price = _safe_float(sol.get("usd"), 0.0)
            chg = sol.get("usd_24h_change")
            return (round(price, 2) if price > 0 else None, round(float(chg), 2) if chg is not None else None)
        except Exception:
            return (None, None)

    async def get_solana_token_prices(self, mints: list[str]) -> dict[str, float]:
        clean = [m.strip() for m in mints if m and m.strip()]
        if not clean:
            return {}
        out: dict[str, float] = {}
        # Primary: CoinGecko Onchain (GeckoTerminal) Solana token price endpoint
        try:
            joined = ",".join(clean[:30])
            url = f"{self.settings.onchain_base}/simple/networks/solana/token_price/{joined}"
            payload = await self._get_json(url, ttl_sec=60.0)
            price_map = (((payload.get("data") or {}).get("attributes")) or {}).get("token_prices") or {}
            lower_to_orig = {m.lower(): m for m in clean}
            for k, v in price_map.items():
                if v is not None:
                    orig = lower_to_orig.get(k.lower(), k)
                    out[orig] = float(v)
        except Exception:
            pass

        if out:
            return out

        # Fallback: CoinGecko spot token_price endpoint
        url = f"{self.settings.coingecko_rest_base}/simple/token_price/solana"
        try:
            data = await self._get_json(
                url,
                params={"contract_addresses": ",".join(clean[:30]), "vs_currencies": "usd"},
                ttl_sec=60.0,
            )
            lower_to_orig = {m.lower(): m for m in clean}
            for k, v in (data or {}).items():
                if isinstance(v, dict) and v.get("usd") is not None:
                    orig = lower_to_orig.get(k.lower(), k)
                    out[orig] = float(v["usd"])
        except Exception:
            pass
        return out
