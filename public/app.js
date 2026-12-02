const state = {
  instruments: [],
  selectedSymbol: "RELIANCE",
  recommendations: [],
  screener: [],
};

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`${res.status}: ${txt}`);
  }
  return res.json();
}

function pill(text) {
  return `<span class="pill pill-${text}">${text}</span>`;
}

function renderTable(elId, cols, rows, onRowClick = null) {
  const el = document.getElementById(elId);
  if (!rows || rows.length === 0) {
    el.innerHTML = `<tr><td class="muted">No records available.</td></tr>`;
    return;
  }
  const head = `<thead><tr>${cols.map(c => `<th>${c.label}</th>`).join("")}</tr></thead>`;
  const body = rows.map((r, i) =>
    `<tr data-idx="${i}" class="${onRowClick ? "clickable" : ""}">` +
    cols.map(c => `<td>${c.render ? c.render(r) : (r[c.key] ?? "-")}</td>`).join("") +
    `</tr>`
  ).join("");
  el.innerHTML = `${head}<tbody>${body}</tbody>`;
  if (onRowClick) {
    el.querySelectorAll("tbody tr").forEach(tr => {
      tr.addEventListener("click", () => onRowClick(rows[Number(tr.dataset.idx)]));
    });
  }
}

function populateSymbolSelects(filterText = "") {
  const q = filterText.trim().toUpperCase();
  const filtered = q
    ? state.instruments.filter(i =>
        i.symbol.toUpperCase().includes(q) ||
        i.name.toUpperCase().includes(q) ||
        i.sector.toUpperCase().includes(q) ||
        (i.bse_code || "").includes(q)
      )
    : state.instruments;
  const list = filtered.length ? filtered : state.instruments;
  const sel = document.getElementById("globalSymbolSelect");
  sel.innerHTML = list.map(i => `<option value="${i.symbol}">${i.symbol} — ${i.name} (${i.sector})</option>`).join("");
  if (list.some(i => i.symbol === state.selectedSymbol)) sel.value = state.selectedSymbol;
  else if (list.length) {
    state.selectedSymbol = list[0].symbol;
    sel.value = state.selectedSymbol;
  }

  const btSel = document.getElementById("btSymbol");
  if (btSel && btSel.options.length === 0) {
    btSel.innerHTML = state.instruments.map(i => `<option value="${i.symbol}">${i.symbol}</option>`).join("");
    btSel.value = state.selectedSymbol;
  }
}

function switchTab(tabName) {
  document.querySelectorAll(".tab").forEach(b => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".tab-panel").forEach(p => p.classList.toggle("active", p.id === `tab-${tabName}`));
  const wrap = (fn) => fn().catch(err => {
    document.getElementById("provenanceBanner").innerText = `Error in ${tabName}: ${err.message}`;
  });
  if (tabName === "terminal") wrap(loadTerminal);
  if (tabName === "screener") wrap(applyScreenerFilters);
  if (tabName === "signals") wrap(loadSignals);
  if (tabName === "agents") wrap(loadAgents);
  if (tabName === "portfolio") wrap(loadPortfolio);
  if (tabName === "health") wrap(loadHealthAndNews);
}

async function plotCandlestickSmc(divId, symbol, interval = "1d", opts = {}, height = 580) {
  const [cRes, sRes] = await Promise.all([
    api(`/api/v1/market/candles/NSE/${encodeURIComponent(symbol)}?interval=${interval}&limit=140`),
    api(`/api/v1/market/smc/NSE/${encodeURIComponent(symbol)}?interval=${interval}`),
  ]);
  const bars = cRes.candles || [];
  const smc = sRes.smc || {};
  if (!bars.length) return;

  const x = bars.map(b => b.timestamp);
  const traces = [
    {
      type: "candlestick",
      x,
      open: bars.map(b => b.open),
      high: bars.map(b => b.high),
      low: bars.map(b => b.low),
      close: bars.map(b => b.close),
      name: symbol,
      xaxis: "x",
      yaxis: "y",
    },
    {
      type: "bar",
      x,
      y: bars.map(b => b.volume),
      name: "Volume",
      marker: { color: "rgba(56,189,248,0.45)" },
      xaxis: "x",
      yaxis: "y2",
    },
    {
      type: "scatter",
      mode: "lines",
      x,
      y: bars.map(b => b.rsi_14),
      name: "RSI(14)",
      line: { color: "#a78bfa", width: 1.4 },
      xaxis: "x",
      yaxis: "y3",
    },
  ];

  if (opts.ema !== false) {
    [["ema_20", "EMA 20", "#38bdf8"], ["ema_50", "EMA 50", "#f59e0b"], ["sma_200", "SMA 200", "#c084fc"]].forEach(([k, nm, col]) => {
      traces.push({ type: "scatter", mode: "lines", x, y: bars.map(b => b[k]), name: nm, line: { color: col, width: 1.3 }, xaxis: "x", yaxis: "y" });
    });
  }
  if (opts.supertrend !== false) {
    traces.push({ type: "scatter", mode: "lines", x, y: bars.map(b => b.supertrend_line), name: "Supertrend", line: { color: "#f472b6", width: 1.4 }, xaxis: "x", yaxis: "y" });
  }
  if (opts.vwap !== false) {
    traces.push({ type: "scatter", mode: "lines", x, y: bars.map(b => b.vwap), name: "VWAP", line: { color: "#2dd4bf", width: 1.2, dash: "dot" }, xaxis: "x", yaxis: "y" });
  }

  const shapes = [];
  if (opts.ob !== false && smc.active_order_blocks) {
    const xEnd = x[x.length - 1];
    smc.active_order_blocks.slice(0, 5).forEach(ob => {
      const bull = ob.direction > 0;
      shapes.push({
        type: "rect", xref: "x", yref: "y",
        x0: ob.origin_ts, x1: xEnd, y0: ob.lo, y1: ob.hi,
        fillcolor: bull ? "rgba(16,185,129,0.18)" : "rgba(239,68,68,0.18)",
        line: { color: bull ? "#10b981" : "#ef4444", width: 1 },
      });
    });
    (smc.active_fvgs || []).slice(0, 4).forEach(f => {
      shapes.push({
        type: "rect", xref: "x", yref: "y",
        x0: f.timestamp, x1: xEnd, y0: f.lo, y1: f.hi,
        fillcolor: f.direction > 0 ? "rgba(56,189,248,0.14)" : "rgba(245,158,11,0.14)",
        line: { width: 0 },
      });
    });
  }

  if (opts.stopLoss) {
    shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, yref: "y", y0: opts.stopLoss, y1: opts.stopLoss, line: { color: "#ef4444", dash: "dash", width: 1.5 } });
  }
  if (opts.target1) {
    shapes.push({ type: "line", xref: "paper", x0: 0, x1: 1, yref: "y", y0: opts.target1, y1: opts.target1, line: { color: "#10b981", dash: "dot", width: 1.5 } });
  }

  if (smc.structure_events && smc.structure_events.length) {
    const evs = smc.structure_events.slice(-8);
    traces.push({
      type: "scatter",
      mode: "markers+text",
      x: evs.map(e => e.timestamp),
      y: evs.map(e => e.level),
      text: evs.map(e => `${e.event_type} ${e.direction === "bull" ? "▲" : "▼"}`),
      textposition: "top center",
      marker: { size: 7, symbol: "diamond", color: evs.map(e => e.direction === "bull" ? "#10b981" : "#ef4444") },
      name: "BOS/CHoCH",
      xaxis: "x",
      yaxis: "y",
    });
  }

  Plotly.newPlot(divId, traces, {
    title: `${symbol} (${interval}) · SMC Bias: ${smc.bias || "NEUTRAL"} (${smc.premium_discount_zone || ""})`,
    paper_bgcolor: "#131c2b",
    plot_bgcolor: "#0e1624",
    font: { color: "#e6edf7", size: 11 },
    height,
    margin: { l: 48, r: 16, t: 38, b: 28 },
    xaxis: { rangeslider: { visible: false }, gridcolor: "#1e293b" },
    yaxis: { domain: [0.38, 1], gridcolor: "#1e293b", title: "Price (₹)" },
    yaxis2: { domain: [0.20, 0.34], gridcolor: "#1e293b", title: "Vol" },
    yaxis3: { domain: [0, 0.16], gridcolor: "#1e293b", title: "RSI" },
    shapes,
    legend: { orientation: "h", y: -0.08 },
  }, { responsive: true });
  return smc;
}

async function loadOverview() {
  const [ov, recsRes, scrRes] = await Promise.all([
    api("/api/v1/market/overview"),
    api("/api/v1/recommendations"),
    api("/api/v1/screener"),
  ]);
  state.recommendations = recsRes.recommendations || [];
  state.screener = scrRes.results || [];

  const prov = ov.provider || {};
  document.getElementById("provenanceBanner").innerHTML =
    `<strong>DATA PROVIDER:</strong> <code>${prov.provider}</code> | <strong>FEED MODE:</strong> <code>${(prov.feed_mode || "").toUpperCase()}</code> | ` +
    `<strong>SESSION:</strong> <code>${ov.session.state}</code> (${ov.session.session_name}) | <strong>AS OF:</strong> <code>${ov.as_of_ist}</code> — <em>Decision-support only; not investment advice.</em>`;

  document.getElementById("indicesGrid").innerHTML = (ov.indices || []).slice(0, 5).map(i => `
    <div class="kpi">
      <div class="kpi-label">${i.symbol} [${i.freshness}]</div>
      <div class="kpi-val">₹${Number(i.ltp).toLocaleString("en-IN")}</div>
      <div class="kpi-sub ${i.change_pct >= 0 ? "pos" : "neg"}">${i.change_pct >= 0 ? "+" : ""}${i.change_pct}%</div>
    </div>
  `).join("");

  const b = ov.breadth || {};
  document.getElementById("breadthGrid").innerHTML = `
    <div class="kpi"><div class="kpi-label">Advances / Declines</div><div class="kpi-val">${b.advances} / ${b.declines}</div><div class="kpi-sub">A/D Ratio: ${b.ad_ratio}</div></div>
    <div class="kpi"><div class="kpi-label">% Above 50 EMA</div><div class="kpi-val">${b.pct_above_sma50}%</div></div>
    <div class="kpi"><div class="kpi-label">% Above 200 SMA</div><div class="kpi-val">${b.pct_above_sma200}%</div></div>
    <div class="kpi"><div class="kpi-label">20D Highs / Lows</div><div class="kpi-val">${b.new_20d_highs} / ${b.new_20d_lows}</div></div>
    <div class="kpi"><div class="kpi-label">Market Regime</div><div class="kpi-val">${b.breadth_regime}</div></div>
  `;

  await plotCandlestickSmc("overviewNiftyChart", "NIFTY 50", "1d", { vwap: false }, 390);

  const secs = ov.sectors || [];
  Plotly.newPlot("overviewSectorChart", [{
    type: "bar",
    orientation: "h",
    y: secs.map(s => s.sector),
    x: secs.map(s => s.avg_change_pct),
    marker: { color: secs.map(s => s.avg_change_pct >= 0 ? "#10b981" : "#ef4444") },
  }], {
    title: "Sector Performance Snapshot (%)",
    paper_bgcolor: "#131c2b", plot_bgcolor: "#0e1624", font: { color: "#e6edf7" }, height: 390,
    margin: { l: 90, r: 20, t: 40, b: 35 },
  }, { responsive: true });

  const sortedMovers = [...state.recommendations].sort((a, z) => z.change_pct - a.change_pct).slice(0, 10);
  Plotly.newPlot("overviewMoversChart", [{
    type: "bar",
    x: sortedMovers.map(r => r.symbol),
    y: sortedMovers.map(r => r.change_pct),
    marker: { color: sortedMovers.map(r => r.change_pct >= 0 ? "#10b981" : "#ef4444") },
  }], {
    title: "Top Movers (% Change)",
    paper_bgcolor: "#131c2b", plot_bgcolor: "#0e1624", font: { color: "#e6edf7" }, height: 380,
  }, { responsive: true });

  Plotly.newPlot("overviewScatterChart", [{
    type: "scatter",
    mode: "markers+text",
    x: state.recommendations.map(r => r.rsi_14),
    y: state.recommendations.map(r => r.rel_volume),
    text: state.recommendations.map(r => r.symbol),
    textposition: "top center",
    marker: {
      size: 10,
      color: state.recommendations.map(r => r.action === "BUY_SETUP" ? "#10b981" : (r.action === "SELL_SETUP" || r.action === "NO_TRADE" ? "#ef4444" : "#38bdf8")),
    },
  }], {
    title: "RSI(14) vs Relative Volume (Green=BUY, Blue=WATCH/HOLD, Red=SELL/BLOCKED)",
    xaxis: { title: "RSI(14)" }, yaxis: { title: "Rel Volume" },
    paper_bgcolor: "#131c2b", plot_bgcolor: "#0e1624", font: { color: "#e6edf7" }, height: 380,
  }, { responsive: true });

  // Populate screener sector filter
  const fltSec = document.getElementById("fltSector");
  const uniqueSectors = [...new Set(state.recommendations.map(r => r.sector))].sort();
  fltSec.innerHTML = `<option value="ALL">ALL</option>` + uniqueSectors.map(s => `<option value="${s}">${s}</option>`).join("");

  renderTable("overviewRecTable", [
    { label: "Symbol", key: "symbol" },
    { label: "Sector", key: "sector" },
    { label: "LTP ₹", key: "ltp" },
    { label: "Chg%", render: r => `<span class="${r.change_pct >= 0 ? "pos" : "neg"}">${r.change_pct}%</span>` },
    { label: "Action", render: r => pill(r.action) },
    { label: "When to Buy / Sell / Hold", key: "when_to_act" },
    { label: "Stop ₹", key: "stop_loss" },
    { label: "Target 1 ₹", key: "target_1" },
    { label: "SMC Bias", key: "smc_bias" },
    { label: "Zone", key: "smc_zone" },
    { label: "Freshness", key: "freshness" },
  ], state.recommendations, r => {
    state.selectedSymbol = r.symbol;
    document.getElementById("globalSymbolSelect").value = r.symbol;
    switchTab("terminal");
  });
}

async function applyScreenerFilters() {
  const scrMap = Object.fromEntries(state.screener.map(r => [r.symbol, r]));
  const combined = state.recommendations.map(r => ({ ...(scrMap[r.symbol] || {}), ...r }));
  const sec = document.getElementById("fltSector").value;
  const act = document.getElementById("fltAction").value;
  const smc = document.getElementById("fltSmc").value;
  const st = document.getElementById("fltSupertrend").value;
  const minRsi = Number(document.getElementById("fltMinRsi").value || 0);
  const maxRsi = Number(document.getElementById("fltMaxRsi").value || 100);
  const minVol = Number(document.getElementById("fltMinVol").value || 0);
  const abv50 = document.getElementById("fltAbove50").checked;

  const filtered = combined.filter(r => {
    if (sec !== "ALL" && r.sector !== sec) return false;
    if (act !== "ALL" && r.action !== act) return false;
    if (smc !== "ALL" && r.smc_bias !== smc) return false;
    if (st !== "ALL" && r.supertrend !== st) return false;
    const rsi = r.rsi_14 ?? 50;
    if (rsi < minRsi || rsi > maxRsi) return false;
    if ((r.rel_volume ?? 0) < minVol) return false;
    if (abv50 && !r.above_ema50) return false;
    return true;
  });

  document.getElementById("screenerCount").innerText = `Matched ${filtered.length} stocks (click any row to inspect in Stock Terminal).`;
  Plotly.newPlot("screenerScatterChart", [{
    type: "scatter", mode: "markers+text",
    x: filtered.map(r => r.rs_nifty_20d ?? r.change_pct),
    y: filtered.map(r => r.rel_volume ?? 1),
    text: filtered.map(r => r.symbol),
    textposition: "top center",
    marker: { size: 10, color: "#38bdf8" },
  }], {
    title: "Filtered Screener: RS vs NIFTY 20D (%) vs Rel Volume",
    xaxis: { title: "RS vs NIFTY 20D (%)" }, yaxis: { title: "Rel Volume" },
    paper_bgcolor: "#131c2b", plot_bgcolor: "#0e1624", font: { color: "#e6edf7" }, height: 380,
  }, { responsive: true });

  if (filtered.length) {
    await plotCandlestickSmc("screenerMiniChart", filtered[0].symbol, "1d", { vwap: false }, 380);
  }

  renderTable("screenerTable", [
    { label: "Symbol", key: "symbol" },
    { label: "Sector", key: "sector" },
    { label: "LTP ₹", key: "ltp" },
    { label: "Action", render: r => pill(r.action) },
    { label: "When to Act", key: "when_to_act" },
    { label: "SMC", key: "smc_bias" },
    { label: "Supertrend", key: "supertrend" },
    { label: "RSI", key: "rsi_14" },
    { label: "RelVol", key: "rel_volume" },
  ], filtered, r => {
    state.selectedSymbol = r.symbol;
    document.getElementById("globalSymbolSelect").value = r.symbol;
    switchTab("terminal");
  });
}

async function loadTerminal() {
  const sym = state.selectedSymbol;
  const iv = document.getElementById("termInterval").value;
  document.getElementById("termTitle").innerText = `Stock Terminal & Order-Blocks — ${sym}`;

  if (!state.recommendations.length) {
    const recsRes = await api("/api/v1/recommendations");
    state.recommendations = recsRes.recommendations || [];
  }
  const rec = state.recommendations.find(r => r.symbol === sym);
  if (rec) {
    document.getElementById("termRecBanner").innerHTML =
      `${pill(rec.action)} <strong>${rec.when_to_act}</strong> | SMC: <code>${rec.smc_bias}</code> (<code>${rec.smc_zone}</code>) | Supertrend: <code>${rec.supertrend}</code> | Source: <code>${rec.source}</code> [${rec.freshness}]`;
    document.getElementById("ordStop").value = rec.stop_loss || (rec.ltp * 0.97).toFixed(2);
    document.getElementById("ordTarget").value = rec.target_1 || (rec.ltp * 1.05).toFixed(2);
    if (rec.suggested_qty > 0) document.getElementById("ordQty").value = rec.suggested_qty;
  }

  const smc = await plotCandlestickSmc("termMainChart", sym, iv, {
    ob: document.getElementById("chkOB").checked,
    ema: document.getElementById("chkEMA").checked,
    supertrend: document.getElementById("chkST").checked,
    vwap: document.getElementById("chkVWAP").checked,
    stopLoss: rec ? rec.stop_loss : null,
    target1: rec ? rec.target_1 : null,
  }, 600);

  if (smc) {
    document.getElementById("termSmcPanel").innerHTML = `
      <h3>Order-Block & Market Structure</h3>
      <p><strong>Bias:</strong> ${smc.bias} | <strong>Zone:</strong> ${smc.premium_discount_zone} (${smc.range_position_pct}%)</p>
      <p><strong>Swing High:</strong> ₹${smc.swing_high} | <strong>50% EQ:</strong> ₹${smc.equilibrium_50} | <strong>Swing Low:</strong> ₹${smc.swing_low}</p>
      <p><strong>Liquidity Sweeps:</strong> ${(smc.sweeps || []).length ? smc.sweeps.join("<br>") : "None on latest bar"}</p>
    `;
    const obsHtml = (smc.active_order_blocks || []).slice(0, 4).map(ob =>
      `<li><strong>${ob.direction > 0 ? "Bullish Demand OB" : "Bearish Supply OB"}</strong>: ₹${ob.lo}–₹${ob.hi} (EQ ₹${ob.eq_50}, ${ob.dist_pct}%)</li>`
    ).join("");
    const fvgHtml = (smc.active_fvgs || []).slice(0, 3).map(f =>
      `<li>${f.direction > 0 ? "Bull FVG" : "Bear FVG"}: ₹${f.lo}–₹${f.hi} (${f.status})</li>`
    ).join("");
    document.getElementById("termOrderBlocksPanel").innerHTML = `
      <h3>Active Order Blocks & FVGs</h3>
      <ul>${obsHtml || "<li>No unbroken OBs</li>"}</ul>
      <h4>Fair Value Gaps</h4>
      <ul>${fvgHtml || "<li>No open FVGs</li>"}</ul>
    `;
  }

  const note = await api(`/api/v1/research/symbol/${encodeURIComponent(sym)}`);
  const f = note.fundamental_point_in_time;
  document.getElementById("termFundamentalsPanel").innerHTML = `
    <h3>Point-in-Time Fundamentals & Peers</h3>
    <pre class="code-box">${JSON.stringify(f, null, 2)}</pre>
  `;
  const news = note.news || [];
  document.getElementById("termNewsPanel").innerHTML = news.length
    ? `<ul>${news.map(n => `<li><strong>[${n.is_official_filing ? "OFFICIAL" : (n.is_rumor ? "RUMOR" : "NEWS")}]</strong> ${n.headline}</li>`).join("")}</ul>`
    : `<p class="muted">No stored filings/news for ${sym}.</p>`;
}

async function loadSignals() {
  const res = await api("/api/v1/signals?limit=150");
  const flt = document.getElementById("sigFilterState").value;
  const sigs = (res.signals || []).filter(s => flt === "ALL" || s.status === flt);
  document.getElementById("signalsGrid").innerHTML = sigs.slice(0, 24).map(s => `
    <div class="card">
      <div class="toolbar-row">
        <strong>${s.symbol} · ${s.strategy_id} (${s.timeframe})</strong>
        ${pill(s.status)}
      </div>
      <p class="muted">LTP ₹${s.current_price} | Entry ₹${s.entry_zone[0]}–₹${s.entry_zone[1]} | Stop ₹${s.stop_loss} | Target ₹${s.targets[0] || "-"} | ${s.reward_risk}R</p>
      <p class="muted">Qty: ${s.suggested_qty} | Max Loss: ₹${s.max_planned_loss_inr} | Score: ${s.scorecard.total_score}/100 | ${s.freshness}</p>
      <p style="font-size:12px;"><strong>Evidence:</strong> ${(s.evidence || []).join(", ")}</p>
      ${(s.block_reasons || []).length ? `<p class="neg" style="font-size:12px;">Blocked: ${s.block_reasons.join(", ")}</p>` : ""}
    </div>
  `).join("");
}

async function loadAgents() {
  const sym = state.selectedSymbol;
  const verdictEl = document.getElementById("agentVerdict");
  const stepsEl = document.getElementById("agentStepsGrid");
  verdictEl.innerText = `Running 7-Agent Trading Desk for ${sym}...`;
  stepsEl.innerHTML = "";
  try {
    const res = await api(`/api/v1/agents/analyze/${encodeURIComponent(sym)}`, { method: "POST" });
    verdictEl.innerHTML = `${pill(res.recommended_action)} <strong>${res.guidance}</strong>`;
    stepsEl.innerHTML = (res.steps || []).map(st => `
      <div class="card">
        <div class="toolbar-row">
          <strong>${st.agent_name}</strong>
          <span class="pill pill-${st.status === "OK" ? "ok" : "NO_TRADE"}">${st.status}</span>
        </div>
        <p class="muted">${st.role}</p>
        <p style="font-size:12px;">${st.summary}</p>
        <pre class="code-box">${JSON.stringify(st.data, null, 2)}</pre>
      </div>
    `).join("");
  } catch (err) {
    verdictEl.innerHTML = `${pill("NO_TRADE")} <strong>Agent Error for ${sym}:</strong> ${err.message}`;
  }
}

async function runBacktest() {
  const sym = document.getElementById("btSymbol").value;
  const strat = document.getElementById("btStrategy").value;
  const slip = Number(document.getElementById("btSlippage").value || 5);
  const res = await api("/api/v1/research/backtests", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ symbol: sym, strategy_id: strat, slippage_bps: slip, run_walk_forward: true }),
  });
  const m = res.metrics;
  document.getElementById("btMetricsGrid").innerHTML = `
    <div class="kpi"><div class="kpi-label">Total Return</div><div class="kpi-val">${m.total_return_pct}%</div><div class="kpi-sub">B&H: ${m.benchmark_return_pct}%</div></div>
    <div class="kpi"><div class="kpi-label">Max Drawdown</div><div class="kpi-val">${m.max_drawdown_pct}%</div></div>
    <div class="kpi"><div class="kpi-label">Win Rate / Trades</div><div class="kpi-val">${m.win_rate_pct}% / ${m.trade_count}</div></div>
    <div class="kpi"><div class="kpi-label">Sharpe / PF</div><div class="kpi-val">${m.sharpe_ratio} / ${m.profit_factor}</div></div>
    <div class="kpi"><div class="kpi-label">Cost % Gross Edge</div><div class="kpi-val">${m.cost_pct_of_gross_edge}%</div></div>
  `;
  const eq = res.equity_curve || [];
  Plotly.newPlot("btEquityChart", [{
    type: "scatter", mode: "lines", x: eq.map(e => e.timestamp), y: eq.map(e => e.equity), name: "Equity (₹)",
  }], {
    title: `Simulated Equity Curve — ${sym} (${strat})`,
    paper_bgcolor: "#131c2b", plot_bgcolor: "#0e1624", font: { color: "#e6edf7" }, height: 370,
  }, { responsive: true });

  renderTable("btWfTable", [
    { label: "Fold", key: "fold" },
    { label: "Return%", key: "total_return_pct" },
    { label: "Win%", key: "win_rate_pct" },
    { label: "MaxDD%", key: "max_drawdown_pct" },
    { label: "Trades", key: "trade_count" },
  ], res.walk_forward || []);
  document.getElementById("btMonteCarlo").innerText = JSON.stringify(res.monte_carlo, null, 2);
  renderTable("btTradesTable", [
    { label: "Entry", key: "entry_ts" },
    { label: "Exit", key: "exit_ts" },
    { label: "Entry ₹", key: "entry_price" },
    { label: "Exit ₹", key: "exit_price" },
    { label: "Qty", key: "quantity" },
    { label: "Reason", key: "exit_reason" },
    { label: "Net P&L ₹", key: "net_pnl_inr" },
    { label: "R", key: "r_multiple" },
  ], res.trades || []);
}

async function loadPortfolio() {
  const pf = await api("/api/v1/portfolio/paper");
  const acct = pf.account || {};
  document.getElementById("pfMetricsGrid").innerHTML = `
    <div class="kpi"><div class="kpi-label">Virtual Equity</div><div class="kpi-val">₹${Number(pf.equity_inr).toLocaleString("en-IN")}</div></div>
    <div class="kpi"><div class="kpi-label">Available Cash</div><div class="kpi-val">₹${Number(pf.available_cash_inr).toLocaleString("en-IN")}</div></div>
    <div class="kpi"><div class="kpi-label">Unrealised P&L</div><div class="kpi-val">₹${pf.unrealised_pnl_inr}</div></div>
    <div class="kpi"><div class="kpi-label">Realised Today</div><div class="kpi-val">₹${pf.realised_pnl_today_inr}</div></div>
    <div class="kpi"><div class="kpi-label">Kill Switch</div><div class="kpi-val">${acct.kill_switch_active ? "ACTIVE (BLOCKED)" : "OFF"}</div></div>
  `;
  document.getElementById("btnKillSwitch").dataset.active = acct.kill_switch_active ? "1" : "0";
  renderTable("pfPositionsTable", [
    { label: "Symbol", key: "symbol" },
    { label: "Qty", key: "quantity" },
    { label: "Avg ₹", key: "avg_price" },
    { label: "LTP ₹", key: "ltp" },
    { label: "Unrealised ₹", key: "unrealised_pnl_inr" },
    { label: "Stop ₹", key: "stop_loss" },
  ], pf.positions || []);
  renderTable("pfOrdersTable", [
    { label: "Order ID", key: "order_id" },
    { label: "Symbol", key: "symbol" },
    { label: "Side", key: "side" },
    { label: "Qty", key: "quantity" },
    { label: "Status", key: "status" },
    { label: "Reason", key: "reject_reason" },
  ], pf.recent_orders || []);
}

async function loadHealthAndNews() {
  const [nRes, hRes] = await Promise.all([api("/api/v1/news"), api("/api/v1/system/data-health")]);
  renderTable("newsTable", [
    { label: "Symbol", key: "symbol" },
    { label: "Type", key: "event_type" },
    { label: "Headline", key: "headline" },
    { label: "Publisher", key: "publisher" },
    { label: "Official", key: "is_official_filing" },
  ], nRes.items || []);
  document.getElementById("dataHealthBox").innerText = JSON.stringify(hRes, null, 2);
}

async function init() {
  const instRes = await api("/api/v1/market/instruments");
  state.instruments = instRes.instruments || [];
  populateSymbolSelects();

  document.getElementById("globalSearchInput").addEventListener("input", e => populateSymbolSelects(e.target.value));
  document.getElementById("globalSymbolSelect").addEventListener("change", e => { state.selectedSymbol = e.target.value; });
  document.getElementById("btnOpenTerminal").addEventListener("click", () => switchTab("terminal"));
  document.getElementById("btnRunAgentsQuick").addEventListener("click", () => switchTab("agents"));
  document.querySelectorAll(".tab").forEach(btn => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));

  ["fltSector", "fltAction", "fltSmc", "fltSupertrend", "fltMinRsi", "fltMaxRsi", "fltMinVol", "fltAbove50"].forEach(id => {
    document.getElementById(id).addEventListener("change", applyScreenerFilters);
  });
  ["termInterval", "chkOB", "chkEMA", "chkST", "chkVWAP"].forEach(id => {
    document.getElementById(id).addEventListener("change", loadTerminal);
  });
  document.getElementById("sigFilterState").addEventListener("change", loadSignals);
  document.getElementById("btnScanSignals").addEventListener("click", async () => {
    await api("/api/v1/signals/scan", { method: "POST" });
    await loadSignals();
  });
  document.getElementById("btnRunAgents").addEventListener("click", loadAgents);
  document.getElementById("btnRunBacktest").addEventListener("click", runBacktest);

  document.getElementById("btnAskAssistant").addEventListener("click", async () => {
    const q = document.getElementById("assistantQuestion").value;
    const ans = await api(`/api/v1/research/assistant?symbol=${encodeURIComponent(state.selectedSymbol)}&question=${encodeURIComponent(q)}`);
    document.getElementById("assistantAnswer").innerText = ans.answer;
  });

  document.getElementById("btnPlacePaperOrder").addEventListener("click", async () => {
    try {
      const res = await api("/api/v1/paper/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          exchange: "NSE",
          symbol: state.selectedSymbol,
          side: document.getElementById("ordSide").value,
          product: document.getElementById("ordProd").value,
          quantity: Number(document.getElementById("ordQty").value),
          stop_loss: Number(document.getElementById("ordStop").value),
          target_price: Number(document.getElementById("ordTarget").value),
        }),
      });
      document.getElementById("ordResult").innerText = `Order ${res.order.order_id}: ${res.order.status} ${res.order.reject_reason || ""}`;
    } catch (err) {
      document.getElementById("ordResult").innerText = `Error: ${err.message}`;
    }
  });

  document.getElementById("btnKillSwitch").addEventListener("click", async e => {
    const cur = e.target.dataset.active === "1";
    await api("/api/v1/paper/kill-switch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ active: !cur }),
    });
    await loadPortfolio();
  });

  document.getElementById("btnRunAutomation").addEventListener("click", async () => {
    const res = await api("/api/v1/system/run-automation", { method: "POST" });
    document.getElementById("provenanceBanner").innerHTML =
      `<strong>AUTOMATION COMPLETE (${res.as_of_ist}):</strong> Evaluated ${res.signals_evaluated} signals · ${res.buy_setups} BUY_SETUP · ${res.exits_triggered} exits triggered.`;
    await loadOverview();
  });

  let autoTimer = null;
  document.getElementById("chkAutoRefresh").addEventListener("change", e => {
    if (e.target.checked) {
      autoTimer = setInterval(async () => {
        try {
          await api("/api/v1/system/run-automation", { method: "POST" });
          await loadOverview();
        } catch (_) {}
      }, 30000);
    } else if (autoTimer) {
      clearInterval(autoTimer);
      autoTimer = null;
    }
  });

  document.getElementById("btnRefreshYahoo").addEventListener("click", async () => {
    try {
      document.getElementById("provenanceBanner").innerText = "Fetching live Yahoo Finance India (.NS) quotes (UNOFFICIAL)...";
      const res = await api("/api/v1/market/refresh-live", { method: "POST" });
      await loadOverview();
      if (res.errors && res.errors.length) {
        document.getElementById("provenanceBanner").innerHTML += ` | <span class="neg">Yahoo warnings: ${res.errors.length}</span>`;
      }
    } catch (err) {
      document.getElementById("provenanceBanner").innerText = `Live Yahoo fetch error: ${err.message}`;
    }
  });

  document.getElementById("btnBootstrap").addEventListener("click", async () => {
    await api("/api/v1/system/bootstrap", { method: "POST" });
    await loadOverview();
  });

  await loadOverview();
}

init().catch(err => {
  document.getElementById("provenanceBanner").innerText = `Initialization error: ${err.message}`;
});
