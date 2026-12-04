/* SolSurvival Static Mode Engine — identical CoinGecko Onchain, Solana Mainnet RPC, and AMM slippage math */
(function (global) {
  "use strict";

  const GECKO_BASE = "https://api.geckoterminal.com/api/v2";
  const CG_BASE = "https://api.coingecko.com/api/v3";
  const SOLANA_RPC_URLS = [
    "https://solana-rpc.publicnode.com",
    "https://api.mainnet-beta.solana.com",
  ];
  const SPL_TOKEN_PROGRAM_ID = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA";
  const BASE58_RE = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;

  const cache = new Map();
  function cacheGet(key) {
    const item = cache.get(key);
    if (!item || Date.now() > item.exp) {
      cache.delete(key);
      return null;
    }
    return item.val;
  }
  function cacheSet(key, val, ttlMs = 60000) {
    cache.set(key, { exp: Date.now() + ttlMs, val });
    return val;
  }

  async function fetchJson(url, ttlMs = 60000) {
    const hit = cacheGet(url);
    if (hit !== null) return hit;
    const res = await fetch(url, { headers: { Accept: "application/json" } });
    if (!res.ok) throw new Error(`HTTP ${res.status} from ${url}`);
    return cacheSet(url, await res.json(), ttlMs);
  }

  async function solanaRpc(method, params, ttlMs = 90000) {
    const key = `rpc:${method}:${JSON.stringify(params)}`;
    const hit = cacheGet(key);
    if (hit !== null) return hit;
    let lastErr = null;
    for (const rpcUrl of SOLANA_RPC_URLS) {
      try {
        const res = await fetch(rpcUrl, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
        });
        if (!res.ok) throw new Error(`RPC HTTP ${res.status}`);
        const body = await res.json();
        if (body.error) throw new Error(JSON.stringify(body.error));
        return cacheSet(key, body.result, ttlMs);
      } catch (err) {
        lastErr = err;
      }
    }
    throw lastErr || new Error("Solana RPC unavailable");
  }

  function safeFloat(v, d = 0) {
    const n = Number(v);
    return Number.isFinite(n) ? n : d;
  }

  function classifyTier(reserve) {
    if (reserve >= 1_000_000) return "DEEP";
    if (reserve >= 150_000) return "MID";
    if (reserve >= 25_000) return "LONG_TAIL";
    return "THIN_RISK";
  }

  function extractMint(relId) {
    if (!relId) return "";
    const idx = relId.indexOf("_");
    return idx >= 0 ? relId.slice(idx + 1) : relId;
  }

  function parsePool(item) {
    const a = item.attributes || {};
    const r = item.relationships || {};
    const baseId = ((r.base_token || {}).data || {}).id || "";
    const dexId = ((r.dex || {}).data || {}).id || "solana-dex";
    const name = String(a.name || "UNKNOWN / SOL");
    const parts = name.split("/").map((s) => s.trim());
    const reserve = safeFloat(a.reserve_in_usd, 0);
    const tx24 = (a.transactions || {}).h24 || {};
    return {
      pool_address: String(a.address || ""),
      name,
      dex: String(dexId),
      base_symbol: parts[0] || "TOKEN",
      quote_symbol: (parts[1] || "SOL").split(" ")[0],
      base_mint: extractMint(baseId),
      price_usd: safeFloat(a.base_token_price_usd, 0),
      reserve_usd: Math.round(reserve * 100) / 100,
      volume_24h_usd: Math.round(safeFloat((a.volume_usd || {}).h24, 0) * 100) / 100,
      price_change_24h_pct: Math.round(safeFloat((a.price_change_percentage || {}).h24, 0) * 100) / 100,
      fdv_usd: a.fdv_usd != null ? safeFloat(a.fdv_usd, null) : null,
      buys_24h: Number(tx24.buys || 0),
      sells_24h: Number(tx24.sells || 0),
      pool_created_at: a.pool_created_at || null,
      liquidity_tier: classifyTier(reserve),
    };
  }

  async function getSolSpot() {
    try {
      const data = await fetchJson(
        `${CG_BASE}/simple/price?ids=solana&vs_currencies=usd&include_24hr_change=true`,
        60000
      );
      const sol = data.solana || {};
      return {
        sol_spot_usd: sol.usd ? Math.round(Number(sol.usd) * 100) / 100 : null,
        sol_24h_change_pct: sol.usd_24h_change != null ? Math.round(Number(sol.usd_24h_change) * 100) / 100 : null,
      };
    } catch {
      return { sol_spot_usd: null, sol_24h_change_pct: null };
    }
  }

  async function health() {
    const spot = await getSolSpot();
    return {
      status: "ok",
      version: "1.0.0",
      coingecko_plan: "public",
      solana_rpc_configured: true,
      ...spot,
    };
  }

  async function listPools(mode = "trending", query = "", limit = 16) {
    let url;
    if (query && query.trim()) {
      url = `${GECKO_BASE}/search/pools?query=${encodeURIComponent(query.trim())}&network=solana&page=1`;
    } else if (mode === "new") {
      url = `${GECKO_BASE}/networks/solana/new_pools?page=1`;
    } else if (mode === "top") {
      url = `${GECKO_BASE}/networks/solana/pools?page=1&sort=h24_volume_usd_desc`;
    } else {
      url = `${GECKO_BASE}/networks/solana/trending_pools?page=1`;
    }
    const payload = await fetchJson(url, 45000);
    return (payload.data || [])
      .map(parsePool)
      .filter((p) => p.pool_address && p.price_usd > 0)
      .slice(0, limit);
  }

  async function getPool(poolAddress) {
    const payload = await fetchJson(`${GECKO_BASE}/networks/solana/pools/${encodeURIComponent(poolAddress.trim())}`, 45000);
    if (!payload.data) throw new Error(`Pool not found: ${poolAddress}`);
    return parsePool(payload.data);
  }

  async function getOhlcv(poolAddress, timeframe = "hour", aggregate = 1, limit = 240) {
    const url = `${GECKO_BASE}/networks/solana/pools/${encodeURIComponent(poolAddress.trim())}/ohlcv/${timeframe}?aggregate=${aggregate}&limit=${limit}&currency=usd`;
    const payload = await fetchJson(url, 60000);
    const rows = (((payload.data || {}).attributes || {}).ohlcv_list) || [];
    const seen = new Set();
    const out = [];
    for (const row of rows) {
      if (!Array.isArray(row) || row.length < 6) continue;
      const t = Number(row[0]);
      const c = safeFloat(row[4], 0);
      if (c <= 0 || seen.has(t)) continue;
      seen.add(t);
      out.push({
        time: t,
        open: safeFloat(row[1]),
        high: safeFloat(row[2]),
        low: safeFloat(row[3]),
        close: c,
        volume: safeFloat(row[5]),
      });
    }
    out.sort((a, b) => a.time - b.time);
    return out;
  }

  function scoreRisk(mintRevoked, freezeRevoked, top10, largest, reserveUsd) {
    let score = 100;
    const flags = [];
    if (mintRevoked === false) {
      score -= 30;
      flags.push("Active Mint Authority: issuer can mint unlimited supply.");
    } else if (mintRevoked === null) {
      score -= 10;
      flags.push("Mint authority could not be verified onchain.");
    }
    if (freezeRevoked === false) {
      score -= 25;
      flags.push("Active Freeze Authority: issuer can freeze token accounts.");
    } else if (freezeRevoked === null) {
      score -= 5;
    }
    if (largest !== null) {
      if (largest >= 30) {
        score -= 25;
        flags.push(`Extreme single-account concentration (${largest.toFixed(1)}% of supply).`);
      } else if (largest >= 15) {
        score -= 12;
        flags.push(`Elevated single-account holding (${largest.toFixed(1)}% of supply).`);
      }
    }
    if (top10 !== null) {
      if (top10 >= 70) {
        score -= 20;
        flags.push(`Top-10 accounts hold ${top10.toFixed(1)}% of supply.`);
      } else if (top10 >= 45) {
        score -= 10;
        flags.push(`Top-10 accounts hold ${top10.toFixed(1)}% of supply.`);
      }
    }
    if (reserveUsd != null) {
      if (reserveUsd < 25000) {
        score -= 20;
        flags.push(`Thin pool liquidity ($${Math.round(reserveUsd).toLocaleString()}); severe exit slippage risk.`);
      } else if (reserveUsd < 100000) {
        score -= 8;
        flags.push(`Long-tail liquidity ($${Math.round(reserveUsd).toLocaleString()}); size orders conservatively.`);
      }
    }
    return { safety_score: Math.max(0, Math.min(100, score)), risk_flags: flags };
  }

  async function auditTokenMint(mintAddress, reserveUsd = null) {
    const clean = String(mintAddress || "").trim();
    if (!BASE58_RE.test(clean)) {
      return {
        mint_address: clean || "unknown",
        rpc_verified: false,
        mint_authority_revoked: null,
        freeze_authority_revoked: null,
        top10_holder_pct: null,
        largest_holder_pct: null,
        safety_score: 35,
        risk_flags: ["Invalid or missing SPL mint address."],
      };
    }
    try {
      const acct = await solanaRpc("getAccountInfo", [clean, { encoding: "jsonParsed" }]);
      const info = (((acct || {}).value || {}).data || {}).parsed?.info || {};
      const mintRevoked = info.mintAuthority === null;
      const freezeRevoked = info.freezeAuthority === null;
      const decimals = Number(info.decimals || 0);
      const totalSupply = safeFloat(info.supply, 0) / Math.pow(10, decimals);

      let top10 = null;
      let largest = null;
      try {
        const res = await solanaRpc("getTokenLargestAccounts", [clean]);
        const holders = (res || {}).value || [];
        if (holders.length && totalSupply > 0) {
          const amts = holders.slice(0, 10).map((h) => {
            if (h.uiAmount != null) return safeFloat(h.uiAmount, 0);
            if (h.amount != null) return safeFloat(h.amount, 0) / Math.pow(10, decimals);
            return 0;
          });
          largest = Math.round(Math.min(100, (amts[0] / totalSupply) * 100) * 100) / 100;
          const sum10 = amts.reduce((a, b) => a + b, 0);
          top10 = Math.round(Math.min(100, (sum10 / totalSupply) * 100) * 100) / 100;
        }
      } catch {}

      const scored = scoreRisk(mintRevoked, freezeRevoked, top10, largest, reserveUsd);
      return {
        mint_address: clean,
        rpc_verified: true,
        mint_authority_revoked: mintRevoked,
        freeze_authority_revoked: freezeRevoked,
        decimals,
        total_supply: Math.round(totalSupply * 100) / 100,
        top10_holder_pct: top10,
        largest_holder_pct: largest,
        ...scored,
      };
    } catch (err) {
      const scored = scoreRisk(null, null, null, null, reserveUsd);
      return {
        mint_address: clean,
        rpc_verified: false,
        mint_authority_revoked: null,
        freeze_authority_revoked: null,
        top10_holder_pct: null,
        largest_holder_pct: null,
        rpc_error: String(err.message || err),
        ...scored,
      };
    }
  }

  function ammImpact(notional, reserve) {
    if (notional <= 0) return 0;
    if (reserve <= 0) return 0.5;
    const half = reserve / 2;
    return Math.min(0.5, notional / (half + notional));
  }

  function maxOrder1Pct(reserve) {
    if (reserve <= 0) return 0;
    return Math.round((reserve / 2) * (0.01 / 0.99) * 100) / 100;
  }

  function ema(arr, period) {
    const out = new Array(arr.length).fill(NaN);
    if (arr.length < period) return out;
    const alpha = 2 / (period + 1);
    let sum = 0;
    for (let i = 0; i < period; i++) sum += arr[i];
    out[period - 1] = sum / period;
    for (let i = period; i < arr.length; i++) out[i] = alpha * arr[i] + (1 - alpha) * out[i - 1];
    return out;
  }

  function atr(highs, lows, closes, period = 14) {
    const n = closes.length;
    const out = new Array(n).fill(NaN);
    if (n <= period) return out;
    const tr = new Array(n).fill(0);
    tr[0] = highs[0] - lows[0];
    for (let i = 1; i < n; i++) {
      tr[i] = Math.max(highs[i] - lows[i], Math.abs(highs[i] - closes[i - 1]), Math.abs(lows[i] - closes[i - 1]));
    }
    let sum = 0;
    for (let i = 1; i <= period; i++) sum += tr[i];
    out[period] = sum / period;
    for (let i = period + 1; i < n; i++) out[i] = (out[i - 1] * (period - 1) + tr[i]) / period;
    return out;
  }

  function rsi(closes, period = 14) {
    const n = closes.length;
    const out = new Array(n).fill(NaN);
    if (n <= period) return out;
    let avgG = 0, avgL = 0;
    for (let i = 1; i <= period; i++) {
      const d = closes[i] - closes[i - 1];
      if (d > 0) avgG += d; else avgL -= d;
    }
    avgG /= period;
    avgL /= period;
    out[period] = avgL === 0 ? 100 : 100 - 100 / (1 + avgG / avgL);
    for (let i = period + 1; i < n; i++) {
      const d = closes[i] - closes[i - 1];
      avgG = (avgG * (period - 1) + (d > 0 ? d : 0)) / period;
      avgL = (avgL * (period - 1) + (d < 0 ? -d : 0)) / period;
      out[i] = avgL === 0 ? 100 : 100 - 100 / (1 + avgG / avgL);
    }
    return out;
  }

  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a |= 0; a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function monteCarlo95Dd(pnls, startEq) {
    if (!pnls.length || startEq <= 0) return 0;
    const rand = mulberry32(42);
    const trials = 500;
    const dds = [];
    for (let t = 0; t < trials; t++) {
      const copy = pnls.slice();
      for (let i = copy.length - 1; i > 0; i--) {
        const j = Math.floor(rand() * (i + 1));
        [copy[i], copy[j]] = [copy[j], copy[i]];
      }
      let eq = startEq, peak = startEq, maxDd = 0;
      for (const p of copy) {
        eq += p;
        if (eq > peak) peak = eq;
        const dd = peak > 0 ? ((peak - eq) / peak) * 100 : 0;
        if (dd > maxDd) maxDd = dd;
      }
      dds.push(maxDd);
    }
    dds.sort((a, b) => a - b);
    return Math.round(dds[Math.floor(0.95 * (dds.length - 1))] * 100) / 100;
  }

  function shouldEnter(strategy, i, highs, lows, closes, ef, es, r) {
    if (Number.isNaN(es[i]) || Number.isNaN(r[i])) return false;
    if (strategy === "ema_pullback") {
      return closes[i] > es[i] && ef[i] > es[i] && lows[i] <= ef[i] && ef[i] <= closes[i] && r[i] >= 42 && r[i] <= 72;
    }
    if (strategy === "volatility_breakout") {
      if (i < 20) return false;
      let priorHigh = -Infinity;
      for (let k = i - 16; k < i; k++) if (highs[k] > priorHigh) priorHigh = highs[k];
      return closes[i] > priorHigh && closes[i] > es[i];
    }
    if (strategy === "rsi_mean_reversion") {
      if (i < 20) return false;
      let sum = 0;
      for (let k = i - 19; k <= i; k++) sum += closes[k];
      const mean = sum / 20;
      let varSum = 0;
      for (let k = i - 19; k <= i; k++) varSum += Math.pow(closes[k] - mean, 2);
      const lower = mean - 1.8 * Math.sqrt(varSum / 20);
      return closes[i - 1] < lower && closes[i] >= lower && r[i] <= 42;
    }
    return false;
  }

  function simulate(candles, req, reserveUsd, applyFriction) {
    const n = candles.length;
    const opens = candles.map((c) => c.open);
    const highs = candles.map((c) => c.high);
    const lows = candles.map((c) => c.low);
    const closes = candles.map((c) => c.close);
    const ef = ema(closes, 12);
    const es = ema(closes, 34);
    const a14 = atr(highs, lows, closes, 14);
    const r14 = rsi(closes, 14);

    const startCap = req.initial_capital_usd || 10000;
    const tradeSize = req.trade_size_usd || 2500;
    const slMult = req.sl_atr_mult || 1.5;
    const tpMult = req.tp_atr_mult || 3.0;
    const feeRate = applyFriction ? (req.dex_fee_bps ?? 25) / 10000 : 0;
    const prioFee = applyFriction ? (req.priority_fee_usd ?? 0.02) : 0;

    let equity = startCap;
    const curve = [{ time: candles[0].time, equity: Math.round(equity * 100) / 100 }];
    const trades = [];
    let totalFees = 0, totalSlip = 0;
    const slipBps = [];

    let i = 36;
    while (i < n - 1) {
      if (Number.isNaN(a14[i]) || a14[i] <= 0 || !shouldEnter(req.strategy, i, highs, lows, closes, ef, es, r14)) {
        i++;
        continue;
      }
      const notional = Math.min(tradeSize, Math.max(0, equity));
      if (notional < 10) break;

      const rawEntry = opens[i + 1];
      const eImp = applyFriction ? ammImpact(notional, reserveUsd) : 0;
      const fillEntry = rawEntry * (1 + eImp);
      const sl = Math.max(rawEntry * 0.1, rawEntry - slMult * a14[i]);
      const tp = rawEntry + tpMult * a14[i];

      let exitIdx = n - 1, rawExit = closes[n - 1], reason = "END_OF_DATA";
      for (let j = i + 1; j < n; j++) {
        if (lows[j] <= sl) { rawExit = sl; exitIdx = j; reason = "STOP_LOSS"; break; }
        if (highs[j] >= tp) { rawExit = tp; exitIdx = j; reason = "TAKE_PROFIT"; break; }
      }

      const qty = notional / fillEntry;
      const grossExit = qty * rawExit;
      const xImp = applyFriction ? ammImpact(grossExit, reserveUsd) : 0;
      const fillExit = rawExit * (1 - xImp);

      const rtFees = notional * feeRate + grossExit * feeRate + 2 * prioFee;
      const slipUsd = notional * eImp + grossExit * xImp;
      const pnl = qty * fillExit - notional - rtFees;

      equity = Math.max(0, equity + pnl);
      totalFees += rtFees;
      totalSlip += slipUsd;
      const rtBps = (eImp + xImp) * 10000;
      slipBps.push(rtBps);

      curve.push({ time: candles[exitIdx].time, equity: Math.round(equity * 100) / 100 });
      trades.push({
        entry_time: candles[i + 1].time,
        exit_time: candles[exitIdx].time,
        side: "LONG",
        entry_price: Number(fillEntry.toFixed(8)),
        exit_price: Number(fillExit.toFixed(8)),
        slippage_bps: Math.round(rtBps * 10) / 10,
        fees_usd: Math.round(rtFees * 100) / 100,
        pnl_usd: Math.round(pnl * 100) / 100,
        exit_reason: reason,
      });
      i = exitIdx + 1;
    }

    if (curve[curve.length - 1].time !== candles[n - 1].time) {
      curve.push({ time: candles[n - 1].time, equity: Math.round(equity * 100) / 100 });
    }

    const pnls = trades.map((t) => t.pnl_usd);
    const wins = pnls.filter((p) => p > 0);
    const losses = pnls.filter((p) => p < 0);
    const total = trades.length;
    const grossWin = wins.reduce((a, b) => a + b, 0);
    const grossLoss = Math.abs(losses.reduce((a, b) => a + b, 0));
    const pf = grossLoss > 0 ? grossWin / grossLoss : grossWin > 0 ? 99.99 : 0;

    let peak = curve[0].equity, maxDd = 0;
    for (const pt of curve) {
      if (pt.equity > peak) peak = pt.equity;
      const dd = peak > 0 ? ((peak - pt.equity) / peak) * 100 : 0;
      if (dd > maxDd) maxDd = dd;
    }

    let sharpe = 0;
    if (total > 1) {
      const rets = pnls.map((p) => p / tradeSize);
      const mean = rets.reduce((a, b) => a + b, 0) / total;
      const std = Math.sqrt(rets.reduce((a, b) => a + Math.pow(b - mean, 2), 0) / (total - 1));
      if (std > 0) sharpe = (mean / std) * Math.sqrt(total);
    }

    return {
      metrics: {
        final_equity_usd: Math.round(equity * 100) / 100,
        net_return_pct: Math.round(((equity - startCap) / startCap) * 10000) / 100,
        total_trades: total,
        win_rate_pct: total ? Math.round((wins.length / total) * 10000) / 100 : 0,
        profit_factor: Math.round(Math.min(99.99, pf) * 100) / 100,
        max_drawdown_pct: Math.round(maxDd * 100) / 100,
        mc_95_drawdown_pct: monteCarlo95Dd(pnls, startCap),
        sharpe_ratio: Math.round(sharpe * 100) / 100,
        avg_roundtrip_slippage_bps: slipBps.length ? Math.round((slipBps.reduce((a, b) => a + b, 0) / slipBps.length) * 10) / 10 : 0,
        total_fees_usd: Math.round(totalFees * 100) / 100,
        total_slippage_usd: Math.round(totalSlip * 100) / 100,
        equity_curve: curve,
      },
      trades,
    };
  }

  async function backtest(req) {
    const pool = await getPool(req.pool_address);
    let candles = await getOhlcv(req.pool_address, req.timeframe || "hour", req.aggregate || 1, 240);
    let note = "";
    if (candles.length < 45 && req.timeframe !== "minute") {
      const fb = await getOhlcv(req.pool_address, "minute", 15, 240);
      if (fb.length > candles.length) {
        candles = fb;
        note = " (auto-fallback to 15m for new pool)";
      }
    }
    if (candles.length < 45) {
      throw new Error(`Pool has only ${candles.length} candles available (need >= 45). Try another pool.`);
    }

    const [solanaRisk, spot] = await Promise.all([
      auditTokenMint(pool.base_mint, pool.reserve_usd),
      getSolSpot(),
    ]);

    const naiveRes = simulate(candles, req, pool.reserve_usd, false);
    const realRes = simulate(candles, req, pool.reserve_usd, true);
    const drag = Math.round((naiveRes.metrics.net_return_pct - realRes.metrics.net_return_pct) * 100) / 100;
    const safeCap = maxOrder1Pct(pool.reserve_usd);
    const bh = Math.round(((candles[candles.length - 1].close - candles[0].open) / candles[0].open) * 10000) / 100;

    const reasons = [];
    if (solanaRisk.safety_score < 55) reasons.push(`Low Solana onchain safety score (${solanaRisk.safety_score}/100).`);
    if (req.trade_size_usd > safeCap && safeCap > 0) {
      reasons.push(`Order size ($${Math.round(req.trade_size_usd).toLocaleString()}) exceeds 1% AMM impact ceiling ($${Math.round(safeCap).toLocaleString()}).`);
    }
    if (drag >= 5) reasons.push(`Liquidity friction erased ${drag.toFixed(2)}% of naive returns.`);
    if (realRes.metrics.total_trades < 5) reasons.push(`Small sample size (${realRes.metrics.total_trades} trades) over tested window.`);

    let verdict = "VIABLE";
    if (solanaRisk.safety_score < 55 || pool.reserve_usd < 25000 || drag >= 12) {
      verdict = "HIGH_RUG_OR_SLIPPAGE_RISK";
    } else if ((safeCap > 0 && req.trade_size_usd > safeCap) || drag >= 3 || realRes.metrics.net_return_pct <= 0) {
      verdict = "LIQUIDITY_CONSTRAINED";
    } else if (!reasons.length) {
      reasons.push("Pool depth, onchain token permissions, and friction-adjusted metrics pass baseline checks.");
    }

    return {
      pool,
      solana_risk: solanaRisk,
      candles,
      naive: naiveRes.metrics,
      realistic: realRes.metrics,
      slippage_drag_pct: drag,
      max_safe_order_usd: safeCap,
      buy_and_hold_pool_pct: bh,
      ...spot,
      survival_verdict: verdict,
      verdict_reasons: reasons,
      trades: realRes.trades.slice(-40),
      data_source: `CoinGecko Onchain (GeckoTerminal) + Solana Mainnet RPC${note}`,
    };
  }

  async function getTokenPrices(mints) {
    if (!mints.length) return {};
    const out = {};
    try {
      const url = `${GECKO_BASE}/simple/networks/solana/token_price/${mints.slice(0, 30).join(",")}`;
      const payload = await fetchJson(url, 60000);
      const map = (((payload.data || {}).attributes) || {}).token_prices || {};
      const byLower = Object.fromEntries(mints.map((m) => [m.toLowerCase(), m]));
      for (const [k, v] of Object.entries(map)) {
        if (v != null) out[byLower[k.toLowerCase()] || k] = Number(v);
      }
    } catch {}
    return out;
  }

  async function auditWallet(address) {
    const clean = String(address || "").trim();
    if (!BASE58_RE.test(clean)) throw new Error("Invalid Solana wallet address (expected base58 public key).");
    const [balRes, spot] = await Promise.all([
      solanaRpc("getBalance", [clean], 30000),
      getSolSpot(),
    ]);
    let tokRes = { value: [] };
    let splRpcRestricted = false;
    try {
      tokRes = await solanaRpc(
        "getTokenAccountsByOwner",
        [clean, { programId: SPL_TOKEN_PROGRAM_ID }, { encoding: "jsonParsed" }],
        45000
      );
    } catch {
      splRpcRestricted = true;
    }
    const solBalance = Math.round((safeFloat((balRes || {}).value, 0) / 1e9) * 1e6) / 1e6;
    const solVal = spot.sol_spot_usd ? Math.round(solBalance * spot.sol_spot_usd * 100) / 100 : null;
    const raw = [];
    for (const item of (tokRes || {}).value || []) {
      const info = (((item.account || {}).data || {}).parsed || {}).info || {};
      const mint = String(info.mint || "");
      const amt = safeFloat((info.tokenAmount || {}).uiAmount, 0);
      if (mint && amt > 0) raw.push({ mint, amt });
    }
    const top = raw.slice(0, 10);
    const prices = await getTokenPrices(top.map((x) => x.mint));

    const holdings = [];
    let totalPriced = solVal || 0;
    let unpriced = 0;
    let highRisk = 0;
    for (const item of top) {
      const pUsd = prices[item.mint] ?? null;
      const vUsd = pUsd !== null ? Math.round(item.amt * pUsd * 100) / 100 : null;
      if (vUsd !== null) totalPriced += vUsd; else unpriced++;
      const risk = await auditTokenMint(item.mint);
      if (risk.safety_score < 60) highRisk++;
      holdings.push({
        mint: item.mint,
        symbol: `${item.mint.slice(0, 4)}...${item.mint.slice(-4)}`,
        amount: Math.round(item.amt * 10000) / 10000,
        price_usd: pUsd !== null ? Number(pUsd.toFixed(6)) : null,
        value_usd: vUsd,
        mint_authority_revoked: risk.mint_authority_revoked,
        freeze_authority_revoked: risk.freeze_authority_revoked,
        risk_flags: risk.risk_flags.slice(0, 2),
      });
    }
    const warnings = [];
    if (splRpcRestricted) {
      warnings.push(
        "Live SOL balance verified on Solana Mainnet. Full SPL token enumeration is restricted on public browser CORS RPCs; run `python main.py serve` locally for full SPL holdings + mint audit."
      );
    }
    if (highRisk > 0) warnings.push(`${highRisk} SPL token(s) show active mint/freeze authority or heavy concentration.`);
    if (unpriced > 0) warnings.push(`${unpriced} illiquid/unindexed SPL token(s) have no CoinGecko market price.`);
    return {
      wallet_address: clean,
      sol_balance: solBalance,
      sol_price_usd: spot.sol_spot_usd,
      sol_value_usd: solVal,
      holdings,
      total_priced_usd: Math.round(totalPriced * 100) / 100,
      unpriced_tokens_count: unpriced,
      high_risk_tokens_count: highRisk,
      warnings,
    };
  }

  global.SolSurvivalStaticEngine = {
    health,
    listPools,
    backtest,
    auditWallet,
  };
})(window);
