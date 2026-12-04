from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    coingecko_api_key: str
    coingecko_plan: str  # "pro" | "demo" | "public"
    solana_rpc_url: str
    host: str
    port: int

    @property
    def is_pro(self) -> bool:
        return bool(self.coingecko_api_key) and self.coingecko_plan.lower() == "pro"

    @property
    def is_demo(self) -> bool:
        return bool(self.coingecko_api_key) and self.coingecko_plan.lower() == "demo"

    @property
    def coingecko_rest_base(self) -> str:
        if self.is_pro:
            return "https://pro-api.coingecko.com/api/v3"
        return "https://api.coingecko.com/api/v3"

    @property
    def onchain_base(self) -> str:
        # CoinGecko Analyst/Pro keys include native /onchain endpoints (500 RPM).
        # Free public mode uses CoinGecko's public GeckoTerminal v2 onchain API.
        if self.is_pro:
            return "https://pro-api.coingecko.com/api/v3/onchain"
        return "https://api.geckoterminal.com/api/v2"

    def coingecko_headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": "SolSurvival/1.0"}
        if self.is_pro:
            headers["x-cg-pro-api-key"] = self.coingecko_api_key
        elif self.is_demo:
            headers["x-cg-demo-api-key"] = self.coingecko_api_key
        return headers


def get_settings() -> Settings:
    return Settings(
        coingecko_api_key=os.getenv("COINGECKO_API_KEY", "").strip(),
        coingecko_plan=os.getenv("COINGECKO_PLAN", "public").strip().lower() or "public",
        solana_rpc_url=os.getenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com").strip(),
        host=os.getenv("HOST", "127.0.0.1").strip(),
        port=int(os.getenv("PORT", "8000")),
    )
