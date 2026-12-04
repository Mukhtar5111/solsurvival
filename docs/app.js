const state = {
  mode: "trending",
  pools: [],
  selectedPool: null,
  equityChart: null,
  candleChart: null,
  useStaticEngine: false,
};

async function apiHealth() {
  try {
    const res = await fetch("/api/health");
    if (res.ok) {
      const ct = res.headers.get("content-type") || "";
      if (ct.includes("application/json")) return await res.json();
    }
  } catch {}
  state.useStaticEngine = true;
  return await window.SolSurvivalStaticEngine.health();
}

async function apiListPools(mode, query) {
  if (state.useStaticEngine) {
    return await window.SolSurvivalStaticEngine.listPools(mode, query, 16);
  }
  const params = new URLSearchParams({ mode, limit: "16" });
  if (query.trim()) params.set("query", query.trim());
  const res = await fetch(`/api/pools?${params.toString()}`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Failed to load pools");
  }
  return await res.json();
}

async function apiBacktest(body) {
  if (state.useStaticEngine) {
    return await window.SolSurvivalStaticEngine.backtest(body);
  }
  const resp = await fetch("/api/backtest", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }));
    throw new Error(err.detail || "Backtest failed");
  }
  return await resp.json();
}

async function apiAuditWallet(addr) {
  if (state.useStaticEngine) {
    return await window.SolSurvivalStaticEngine.auditWallet(addr);
  }
  const resp = await fetch(`/api/wallet/${encodeURIComponent(addr)}`);
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }));
    throw new Error(err.detail || "Wallet audit failed");
  }
  return await resp.json();
}

const fmtUsd = (n) => {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return "--";
  const v = Number(n);
  if (Math.abs(v) >= 1_000_000) return `$${(v / 1_000_000).toFixed(2)}M`;
  if (Math.abs(v) >= 1_000) return `$${v.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
  return `$${v.toFixed(2)}`;
};

const fmtPrice = (n) => {
  if (n === null || n === undefined) return "--";
  const v = Number(n);
  if (v === 0) return "$0";
  if (v >= 1) return `$${v.toFixed(4)}`;
  if (v >= 0.001) return `$${v.toFixed(6)}`;
  return `$${v.toExponential(3)}`;
};

const fmtPct = (n) => {
  if (n === null || n === undefined) return "--";
  const v = Number(n);
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
};

const fmtTime = (unixSec) => {
  const d = new Date(unixSec * 1000);
  return d.toISOString().slice(5, 16).replace("T", " ");
};

const tierBadgeClass = (tier) => {
  if (tier === "DEEP") return "badge badge-ok";
  if (tier === "MID") return "badge";
  if (tier === "LONG_TAIL") return "badge badge-warn";
  return "badge badge-danger";
};

const verdictBadgeClass = (verdict) => {
  if (verdict === "VIABLE") return "badge badge-ok";
  if (verdict === "LIQUIDITY_CONSTRAINED") return "badge badge-warn";
  return "badge badge-danger";
};

async function loadHealth() {
  try {
    const data = await apiHealth();
    const tierLabel = data.coingecko_plan === "pro" ? "CoinGecko Pro API" : "CoinGecko Public Onchain";
    document.getElementById("api-tier-label").textContent = tierLabel;
    if (data.sol_spot_usd) {
      document.getElementById("sol-spot-price").textContent = `$${Number(data.sol_spot_usd).toFixed(2)}`;
      const chgEl = document.getElementById("sol-spot-chg");
      if (data.sol_24h_change_pct !== null && data.sol_24h_change_pct !== undefined) {
        chgEl.textContent = fmtPct(data.sol_24h_change_pct);
        chgEl.className = `mono ${data.sol_24h_change_pct >= 0 ? "val-pos" : "val-neg"}`;
      }
    }
  } catch {
    document.getElementById("api-tier-label").textContent = "Offline";
  }
}

async function loadPools(mode = state.mode, query = "") {
  const statusEl = document.getElementById("pool-list-status");
  const listEl = document.getElementById("pool-list");
  statusEl.textContent = "Loading live Solana DEX pools...";
  listEl.innerHTML = "";

  try {
    const pools = await apiListPools(mode, query);
    state.pools = pools;
    statusEl.textContent = pools.length ? `${pools.length} live Solana pools loaded` : "No matching Solana pools found.";

    pools.forEach((p, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pool-item";
      btn.setAttribute("role", "option");
      if (state.selectedPool === p.pool_address) btn.classList.add("selected");

      const chgClass = p.price_change_24h_pct >= 0 ? "val-pos" : "val-neg";
      btn.innerHTML = `
        <div class="pool-item-top">
          <span class="pool-item-name">${escapeHtml(p.name)}</span>
          <span class="${tierBadgeClass(p.liquidity_tier)}">${escapeHtml(p.liquidity_tier.replace("_", " "))}</span>
        </div>
        <div class="pool-item-meta mono">
          <span>Liq ${fmtUsd(p.reserve_usd)}</span>
          <span class="${chgClass}">${fmtPct(p.price_change_24h_pct)}</span>
        </div>
      `;
      btn.addEventListener("click", () => selectPool(p.pool_address, true));
      listEl.appendChild(btn);

      if (idx === 0 && !state.selectedPool) {
        selectPool(p.pool_address, true);
      }
    });
  } catch (err) {
    statusEl.textContent = `Could not fetch pools: ${err.message}`;
  }
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function selectPool(poolAddress, autoRun = false) {
  state.selectedPool = poolAddress;
  document.getElementById("input-pool-address").value = poolAddress;
  document.querySelectorAll(".pool-item").forEach((el, idx) => {
    const p = state.pools[idx];
    el.classList.toggle("selected", Boolean(p && p.pool_address === poolAddress));
  });
  if (autoRun) runBacktest();
}

async function runBacktest(event) {
  if (event) event.preventDefault();
  const poolAddress = document.getElementById("input-pool-address").value.trim();
  if (!poolAddress) return;

  const strategy = document.getElementById("input-strategy").value;
  const [timeframe, aggStr] = document.getElementById("input-timeframe").value.split(":");
  const tradeSize = Number(document.getElementById("input-trade-size").value) || 2500;
  const dexFeeBps = Number(document.getElementById("input-dex-fee").value) || 25;

  const errEl = document.getElementById("backtest-error");
  const emptyEl = document.getElementById("backtest-empty");
  const loadEl = document.getElementById("backtest-loading");
  const resEl = document.getElementById("backtest-results");
  const btn = document.getElementById("btn-run-backtest");

  errEl.classList.add("hidden");
  emptyEl.classList.add("hidden");
  resEl.classList.add("hidden");
  loadEl.classList.remove("hidden");
  btn.disabled = true;

  try {
    const data = await apiBacktest({
      pool_address: poolAddress,
      strategy,
      timeframe,
      aggregate: Number(aggStr) || 1,
      trade_size_usd: tradeSize,
      dex_fee_bps: dexFeeBps,
    });
    resEl.classList.remove("hidden");
    renderBacktest(data);
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  } finally {
    loadEl.classList.add("hidden");
    btn.disabled = false;
  }
}

function renderBacktest(data) {
  const { pool, solana_risk, naive, realistic } = data;

  document.getElementById("res-pool-name").textContent = pool.name;
  document.getElementById("res-dex-badge").textContent = pool.dex;
  const tierEl = document.getElementById("res-tier-badge");
  tierEl.textContent = pool.liquidity_tier.replace("_", " ");
  tierEl.className = tierBadgeClass(pool.liquidity_tier);

  const verdictEl = document.getElementById("res-verdict-badge");
  verdictEl.textContent = data.survival_verdict.replace(/_/g, " ");
  verdictEl.className = verdictBadgeClass(data.survival_verdict);

  const reasonsEl = document.getElementById("res-verdict-reasons");
  reasonsEl.innerHTML = data.verdict_reasons.map((r) => `<li>${escapeHtml(r)}</li>`).join("");

  document.getElementById("res-liquidity").textContent = fmtUsd(pool.reserve_usd);
  document.getElementById("res-safe-cap").textContent = fmtUsd(data.max_safe_order_usd);
  const bhEl = document.getElementById("res-bh");
  bhEl.textContent = fmtPct(data.buy_and_hold_pool_pct);
  bhEl.className = `mono ${data.buy_and_hold_pool_pct >= 0 ? "val-pos" : "val-neg"}`;

  // KPIs
  const kNaive = document.getElementById("kpi-naive-ret");
  kNaive.textContent = fmtPct(naive.net_return_pct);
  kNaive.className = `kpi-value mono ${naive.net_return_pct >= 0 ? "val-pos" : "val-neg"}`;
  document.getElementById("kpi-naive-meta").textContent =
    `${naive.total_trades} trades | WR ${naive.win_rate_pct}% | PF ${naive.profit_factor}`;

  const kReal = document.getElementById("kpi-real-ret");
  kReal.textContent = fmtPct(realistic.net_return_pct);
  kReal.className = `kpi-value mono ${realistic.net_return_pct >= 0 ? "val-pos" : "val-neg"}`;
  document.getElementById("kpi-real-meta").textContent =
    `Max DD ${realistic.max_drawdown_pct}% | MC95 DD ${realistic.mc_95_drawdown_pct}%`;

  const kDrag = document.getElementById("kpi-drag");
  kDrag.textContent = `-${Math.abs(data.slippage_drag_pct).toFixed(2)}%`;
  kDrag.className = `kpi-value mono ${data.slippage_drag_pct > 3 ? "val-neg" : "val-warn"}`;
  document.getElementById("kpi-drag-meta").textContent =
    `Avg RT ${realistic.avg_roundtrip_slippage_bps} bps | Fees ${fmtUsd(realistic.total_fees_usd)}`;

  const kSafe = document.getElementById("kpi-safety");
  kSafe.textContent = `${solana_risk.safety_score}/100`;
  kSafe.className = `kpi-value mono ${solana_risk.safety_score >= 75 ? "val-pos" : solana_risk.safety_score >= 55 ? "val-warn" : "val-neg"}`;
  document.getElementById("kpi-safety-meta").textContent =
    solana_risk.rpc_verified ? "Verified on Solana Mainnet" : "RPC fallback (unverified)";

  document.getElementById("chart-dd-badge").textContent = `Sharpe ${realistic.sharpe_ratio}`;
  document.getElementById("chart-candle-count").textContent = `${data.candles.length} bars`;

  // Solana Onchain Audit
  const mintLink = document.getElementById("solscan-mint-link");
  mintLink.href = `https://solscan.io/token/${encodeURIComponent(solana_risk.mint_address)}`;
  setAuthLabel("audit-mint-auth", solana_risk.mint_authority_revoked);
  setAuthLabel("audit-freeze-auth", solana_risk.freeze_authority_revoked);
  document.getElementById("audit-top10").textContent =
    solana_risk.top10_holder_pct !== null ? `${solana_risk.top10_holder_pct}%` : "N/A";
  document.getElementById("audit-largest").textContent =
    solana_risk.largest_holder_pct !== null ? `${solana_risk.largest_holder_pct}%` : "N/A";

  const flagsEl = document.getElementById("audit-flags");
  if (solana_risk.risk_flags.length) {
    flagsEl.innerHTML = solana_risk.risk_flags.map((f) => `<li>${escapeHtml(f)}</li>`).join("");
  } else {
    flagsEl.innerHTML = `<li class="val-pos">No critical SPL mint authority, freeze authority, or holder concentration flags detected.</li>`;
  }

  // Ledger
  document.getElementById("ledger-summary").textContent =
    `Showing ${data.trades.length} executed trades (zero-lookahead next-bar open fills)`;
  const tbody = document.getElementById("ledger-body");
  if (!data.trades.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="muted">No signals triggered under this strategy and timeframe. Try another strategy or 15-minute candles.</td></tr>`;
  } else {
    tbody.innerHTML = data.trades
      .slice()
      .reverse()
      .map((t) => {
        const pnlClass = t.pnl_usd >= 0 ? "val-pos" : "val-neg";
        return `
          <tr>
            <td class="mono">${fmtTime(t.entry_time)}</td>
            <td class="mono">${fmtTime(t.exit_time)}</td>
            <td class="num">${fmtPrice(t.entry_price)}</td>
            <td class="num">${fmtPrice(t.exit_price)}</td>
            <td class="num">${t.slippage_bps.toFixed(1)} bps</td>
            <td class="num">${fmtUsd(t.fees_usd)}</td>
            <td class="num ${pnlClass}">${t.pnl_usd >= 0 ? "+" : ""}${fmtUsd(t.pnl_usd)}</td>
            <td><span class="badge">${escapeHtml(t.exit_reason)}</span></td>
          </tr>
        `;
      })
      .join("");
  }

  renderCharts(data);
}

function setAuthLabel(id, revoked) {
  const el = document.getElementById(id);
  if (revoked === true) {
    el.textContent = "Revoked (Safe)";
    el.className = "val-pos";
  } else if (revoked === false) {
    el.textContent = "Active (Risk)";
    el.className = "val-neg";
  } else {
    el.textContent = "Unverified";
    el.className = "muted";
  }
}

function renderCharts(data) {
  if (!window.LightweightCharts) return;

  const eqContainer = document.getElementById("equity-chart");
  const candleContainer = document.getElementById("candle-chart");
  eqContainer.innerHTML = "";
  candleContainer.innerHTML = "";

  const commonOpts = {
    layout: { background: { color: "#ffffff" }, textColor: "#525866", fontFamily: "JetBrains Mono, monospace" },
    grid: { vertLines: { color: "#f1f1ed" }, horzLines: { color: "#f1f1ed" } },
    rightPriceScale: { borderColor: "#e4e4df" },
    timeScale: { borderColor: "#e4e4df", timeVisible: true },
  };

  const eqChart = window.LightweightCharts.createChart(eqContainer, {
    ...commonOpts,
    autoSize: true,
    height: 290,
  });

  const naiveSeries = eqChart.addLineSeries({
    color: "#94a3b8",
    lineWidth: 2,
    lineStyle: 2,
    title: "Naive",
  });
  naiveSeries.setData(data.naive.equity_curve.map((p) => ({ time: p.time, value: p.equity })));

  const realSeries = eqChart.addLineSeries({
    color: data.realistic.net_return_pct >= 0 ? "#0f766e" : "#b91c1c",
    lineWidth: 2.5,
    title: "Realistic",
  });
  realSeries.setData(data.realistic.equity_curve.map((p) => ({ time: p.time, value: p.equity })));
  eqChart.timeScale().fitContent();
  state.equityChart = eqChart;

  const cChart = window.LightweightCharts.createChart(candleContainer, {
    ...commonOpts,
    autoSize: true,
    height: 290,
  });
  const cSeries = cChart.addCandlestickSeries({
    upColor: "#047857",
    downColor: "#b91c1c",
    borderVisible: false,
    wickUpColor: "#047857",
    wickDownColor: "#b91c1c",
  });
  cSeries.setData(
    data.candles.map((c) => ({
      time: c.time,
      open: c.open,
      high: c.high,
      low: c.low,
      close: c.close,
    }))
  );
  cChart.timeScale().fitContent();
  state.candleChart = cChart;
}

async function runWalletAudit(event) {
  if (event) event.preventDefault();
  const addr = document.getElementById("wallet-address-input").value.trim();
  if (!addr) return;

  const errEl = document.getElementById("wallet-error");
  const loadEl = document.getElementById("wallet-loading");
  const resEl = document.getElementById("wallet-results");
  const btn = document.getElementById("btn-audit-wallet");

  errEl.classList.add("hidden");
  resEl.classList.add("hidden");
  loadEl.classList.remove("hidden");
  btn.disabled = true;

  try {
    const data = await apiAuditWallet(addr);
    document.getElementById("w-sol-bal").textContent = `${data.sol_balance} SOL`;
    document.getElementById("w-sol-usd").textContent = data.sol_value_usd !== null ? fmtUsd(data.sol_value_usd) : "--";
    document.getElementById("w-total-usd").textContent = fmtUsd(data.total_priced_usd);
    document.getElementById("w-risky-count").textContent = String(data.high_risk_tokens_count);
    document.getElementById("w-unpriced-count").textContent = String(data.unpriced_tokens_count);

    const warnEl = document.getElementById("wallet-warnings");
    warnEl.innerHTML = data.warnings.length
      ? data.warnings.map((w) => `<li class="val-warn">${escapeHtml(w)}</li>`).join("")
      : `<li class="val-pos">No high-risk SPL mint flags detected in audited holdings.</li>`;

    const tbody = document.getElementById("wallet-table-body");
    if (!data.holdings.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="muted">No non-zero SPL token balances found on this address.</td></tr>`;
    } else {
      tbody.innerHTML = data.holdings
        .map(
          (h) => `
          <tr>
            <td class="mono"><a href="https://solscan.io/token/${encodeURIComponent(h.mint)}" target="_blank" rel="noopener noreferrer">${escapeHtml(h.symbol)}</a></td>
            <td class="num">${h.amount}</td>
            <td class="num">${h.price_usd !== null ? fmtPrice(h.price_usd) : "Unpriced"}</td>
            <td class="num">${h.value_usd !== null ? fmtUsd(h.value_usd) : "--"}</td>
            <td>${h.mint_authority_revoked === true ? '<span class="val-pos">Revoked</span>' : h.mint_authority_revoked === false ? '<span class="val-neg">Active</span>' : "N/A"}</td>
            <td>${h.freeze_authority_revoked === true ? '<span class="val-pos">Revoked</span>' : h.freeze_authority_revoked === false ? '<span class="val-neg">Active</span>' : "N/A"}</td>
            <td class="muted">${escapeHtml(h.risk_flags.join(" ") || "Clean")}</td>
          </tr>
        `
        )
        .join("");
    }
    resEl.classList.remove("hidden");
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
  } finally {
    loadEl.classList.add("hidden");
    btn.disabled = false;
  }
}

document.addEventListener("DOMContentLoaded", () => {
  // Navigation tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.view;
      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-selected", String(b === btn));
      });
      document.getElementById("view-backtest").classList.toggle("hidden", target !== "backtest");
      document.getElementById("view-wallet").classList.toggle("hidden", target !== "wallet");
    });
  });

  // Pool filter buttons
  document.querySelectorAll(".pill-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.mode = btn.dataset.mode;
      document.querySelectorAll(".pill-btn").forEach((b) => b.classList.toggle("active", b === btn));
      document.getElementById("pool-search-input").value = "";
      loadPools(state.mode, "");
    });
  });

  document.getElementById("btn-refresh-pools").addEventListener("click", () => {
    loadPools(state.mode, document.getElementById("pool-search-input").value);
  });

  document.getElementById("pool-search-form").addEventListener("submit", (e) => {
    e.preventDefault();
    loadPools(state.mode, document.getElementById("pool-search-input").value);
  });

  document.getElementById("backtest-form").addEventListener("submit", runBacktest);
  document.getElementById("wallet-form").addEventListener("submit", runWalletAudit);
  document.getElementById("btn-sample-wallet").addEventListener("click", () => {
    // Public Solana Foundation delegation treasury example address
    document.getElementById("wallet-address-input").value = "vines1vzrYbzLMRdu58ou5XTby4qAqVRLmqo36NKPTg";
    runWalletAudit();
  });

  (async () => {
    await loadHealth();
    await loadPools("trending");
  })();
});
