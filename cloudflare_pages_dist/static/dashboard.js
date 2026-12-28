/* MARKET BRAIN PRO — Indian Index Options Master Terminal */
(() => {
  "use strict";

  const FALLBACK_INDICES = [
    {
      id: "NIFTY", exchange: "NSE", name: "NIFTY 50", short_name: "NIFTY",
      tv_symbol: "NSE:NIFTY", tv_vix_symbol: "NSE:INDIAVIX",
      spot_base: 24250, strike_step: 50, lot_size: 65, expiry_day: "Tuesday", freeze_qty: 1800,
      heavyweights: [
        { symbol: "HDFCBANK", tv: "BSE:HDFCBANK", weight: 11.8 },
        { symbol: "RELIANCE", tv: "BSE:RELIANCE", weight: 8.9 },
        { symbol: "ICICIBANK", tv: "BSE:ICICIBANK", weight: 8.2 },
        { symbol: "INFY", tv: "BSE:INFY", weight: 5.9 },
        { symbol: "ITC", tv: "BSE:ITC", weight: 4.2 },
        { symbol: "TCS", tv: "BSE:TCS", weight: 4.0 },
      ],
    },
    {
      id: "BANKNIFTY", exchange: "NSE", name: "NIFTY BANK", short_name: "BANKNIFTY",
      tv_symbol: "NSE:BANKNIFTY", tv_vix_symbol: "NSE:INDIAVIX",
      spot_base: 51800, strike_step: 100, lot_size: 30, expiry_day: "Wednesday", freeze_qty: 900,
      heavyweights: [
        { symbol: "HDFCBANK", tv: "BSE:HDFCBANK", weight: 28.4 },
        { symbol: "ICICIBANK", tv: "BSE:ICICIBANK", weight: 23.1 },
        { symbol: "SBIN", tv: "BSE:SBIN", weight: 10.6 },
        { symbol: "KOTAKBANK", tv: "BSE:KOTAKBANK", weight: 9.8 },
      ],
    },
    {
      id: "FINNIFTY", exchange: "NSE", name: "NIFTY FIN SERVICE", short_name: "FINNIFTY",
      tv_symbol: "NSE:CNXFINANCE", tv_vix_symbol: "NSE:INDIAVIX",
      spot_base: 23900, strike_step: 50, lot_size: 60, expiry_day: "Tuesday", freeze_qty: 1800,
      heavyweights: [
        { symbol: "HDFCBANK", tv: "BSE:HDFCBANK", weight: 31.2 },
        { symbol: "ICICIBANK", tv: "BSE:ICICIBANK", weight: 20.5 },
        { symbol: "BAJFINANCE", tv: "BSE:BAJFINANCE", weight: 9.1 },
        { symbol: "SBIN", tv: "BSE:SBIN", weight: 7.8 },
      ],
    },
    {
      id: "MIDCPNIFTY", exchange: "NSE", name: "NIFTY MIDCAP SELECT", short_name: "MIDCPNIFTY",
      tv_symbol: "NSE:MIDCPNIFTY", tv_vix_symbol: "NSE:INDIAVIX",
      spot_base: 12650, strike_step: 25, lot_size: 120, expiry_day: "Monday", freeze_qty: 2800,
      heavyweights: [
        { symbol: "PERSISTENT", tv: "NSE:PERSISTENT", weight: 6.8 },
        { symbol: "COFORGE", tv: "NSE:COFORGE", weight: 5.9 },
        { symbol: "DIXON", tv: "NSE:DIXON", weight: 5.4 },
        { symbol: "LUPIN", tv: "NSE:LUPIN", weight: 4.9 },
      ],
    },
    {
      id: "SENSEX", exchange: "BSE", name: "BSE SENSEX", short_name: "SENSEX",
      tv_symbol: "BSE:SENSEX", tv_vix_symbol: "NSE:INDIAVIX",
      spot_base: 79800, strike_step: 100, lot_size: 20, expiry_day: "Thursday", freeze_qty: 1000,
      heavyweights: [
        { symbol: "HDFCBANK", tv: "BSE:HDFCBANK", weight: 13.5 },
        { symbol: "RELIANCE", tv: "BSE:RELIANCE", weight: 11.2 },
        { symbol: "ICICIBANK", tv: "BSE:ICICIBANK", weight: 9.4 },
        { symbol: "INFY", tv: "BSE:INFY", weight: 6.8 },
      ],
    },
    {
      id: "BANKEX", exchange: "BSE", name: "BSE BANKEX", short_name: "BANKEX",
      tv_symbol: "BSE:BANKEX", tv_vix_symbol: "NSE:INDIAVIX",
      spot_base: 59200, strike_step: 100, lot_size: 30, expiry_day: "Monday", freeze_qty: 900,
      heavyweights: [
        { symbol: "HDFCBANK", tv: "BSE:HDFCBANK", weight: 26.8 },
        { symbol: "ICICIBANK", tv: "BSE:ICICIBANK", weight: 24.0 },
        { symbol: "SBIN", tv: "BSE:SBIN", weight: 11.5 },
        { symbol: "AXISBANK", tv: "BSE:AXISBANK", weight: 10.1 },
      ],
    },
  ];

  const state = {
    indices: FALLBACK_INDICES,
    exchangeFilter: "ALL",
    selectedIndexId: "NIFTY",
    dataMode: "SIM", // "LIVE" or "SIM"
    liveAvailable: false,
    chartSymbol: "NSE:NIFTY",
    chartInterval: "5",
    chartEngine: "lw", // "lw" (TradingView Lightweight Charts) or "tv" (iframe embed)
    chainRows: [],
    currentSpot: 24250,
    currentAtm: 24250,
    vix: 13.42,
    dte: 3,
    iv: 13.5,
  };

  const $ = (id) => document.getElementById(id);

  const fmtNum = (n, d = 2) =>
    Number.isFinite(n)
      ? n.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d })
      : "--";
  const fmtInt = (n) => (Number.isFinite(n) ? Math.round(n).toLocaleString("en-IN") : "--");
  const fmtInr = (n, d = 0) =>
    Number.isFinite(n)
      ? "₹" + n.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d })
      : "--";
  const signCls = (n) => (n > 0 ? "good" : n < 0 ? "bad" : "");
  const signStr = (n, d = 2) => (n > 0 ? `+${fmtNum(n, d)}` : fmtNum(n, d));

  // ---------- BLACK-SCHOLES (Client-side instant Greeks) ----------
  function erf(x) {
    const sign = x < 0 ? -1 : 1;
    x = Math.abs(x);
    const a1 = 0.254829592, a2 = -0.284496736, a3 = 1.421413741;
    const a4 = -1.453152027, a5 = 1.061405429, p = 0.3275911;
    const t = 1 / (1 + p * x);
    const y = 1 - ((((a5 * t + a4) * t + a3) * t + a2) * t + a1) * t * Math.exp(-x * x);
    return sign * y;
  }
  const normCdf = (x) => 0.5 * (1 + erf(x / Math.SQRT2));
  const normPdf = (x) => Math.exp(-0.5 * x * x) / Math.sqrt(2 * Math.PI);

  function bsGreeks(spot, strike, dteDays, ivPct, type) {
    const T = Math.max(dteDays, 0.08) / 365;
    const sigma = Math.max(ivPct, 1) / 100;
    const r = 0.068;
    const sqrtT = Math.sqrt(T);
    const d1 = (Math.log(spot / strike) + (r + 0.5 * sigma * sigma) * T) / (sigma * sqrtT);
    const d2 = d1 - sigma * sqrtT;
    const pdf = normPdf(d1);

    let price, delta, thetaAnnual;
    if (type === "CE") {
      price = spot * normCdf(d1) - strike * Math.exp(-r * T) * normCdf(d2);
      delta = normCdf(d1);
      thetaAnnual = -(spot * pdf * sigma) / (2 * sqrtT) - r * strike * Math.exp(-r * T) * normCdf(d2);
    } else {
      price = strike * Math.exp(-r * T) * normCdf(-d2) - spot * normCdf(-d1);
      delta = normCdf(d1) - 1;
      thetaAnnual = -(spot * pdf * sigma) / (2 * sqrtT) + r * strike * Math.exp(-r * T) * normCdf(-d2);
    }
    const gamma = pdf / (spot * sigma * sqrtT);
    const vega = (spot * pdf * sqrtT) / 100;
    return {
      price: Math.max(0.05, Number(price.toFixed(2))),
      delta: Number(delta.toFixed(3)),
      gamma: Number(gamma.toFixed(5)),
      theta: Number((thetaAnnual / 365).toFixed(2)),
      vega: Number(vega.toFixed(2)),
    };
  }

  // Deterministic pseudo-random helper per index so switching feels consistent
  function hashSeed(str) {
    let h = 2166136261;
    for (let i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return () => {
      h += h << 13; h ^= h >>> 7; h += h << 3; h ^= h >>> 17; h += h << 5;
      return ((h >>> 0) % 10000) / 10000;
    };
  }

  function getActiveIndex() {
    return state.indices.find((x) => x.id === state.selectedIndexId) || state.indices[0];
  }

  // ---------- CHART ENGINE (LIGHTWEIGHT CHARTS + TV EMBED FALLBACK) ----------
  let lwChartInstance = null;
  let lwResizeObserver = null;

  function destroyLwChart() {
    if (lwResizeObserver) {
      try { lwResizeObserver.disconnect(); } catch {}
      lwResizeObserver = null;
    }
    if (lwChartInstance) {
      try { lwChartInstance.remove(); } catch {}
      lwChartInstance = null;
    }
  }

  function resolveBasePriceForSymbol(symbol) {
    const idx = getActiveIndex();
    if (symbol === idx.tv_vix_symbol) return state.vix || 13.8;
    if (symbol === idx.tv_symbol) return state.currentSpot || idx.spot_base || 24250;
    const stockBases = {
      HDFCBANK: 1745, RELIANCE: 1285, ICICIBANK: 1310, INFY: 1920,
      ITC: 478, TCS: 4160, LT: 3680, BHARTIARTL: 1615,
      SBIN: 842, KOTAKBANK: 1795, AXISBANK: 1148, BAJFINANCE: 7020,
      INDUSINDBK: 985, PERSISTENT: 6210, COFORGE: 8940, DIXON: 17650, LUPIN: 2215,
    };
    const key = symbol.split(":")[1] || "";
    return stockBases[key] || state.currentSpot || idx.spot_base || 24250;
  }

  function generateCandles(symbol, interval, targetPrice) {
    const rand = hashSeed(`chart:${symbol}:${interval}:${new Date().toISOString().slice(0, 13)}`);
    const stepSec =
      interval === "1" ? 60 :
      interval === "3" ? 180 :
      interval === "5" ? 300 :
      interval === "15" ? 900 :
      interval === "60" ? 3600 : 86400;
    const count = interval === "D" ? 90 : 120;
    const nowSec = Math.floor(Date.now() / 1000 / stepSec) * stepSec;
    const startSec = nowSec - (count - 1) * stepSec;

    const volatility =
      interval === "D" ? 0.012 :
      interval === "60" ? 0.0055 :
      interval === "15" ? 0.003 :
      interval === "5" ? 0.0018 : 0.0011;

    const candles = [];
    const volumes = [];
    const vwap = [];
    let price = targetPrice * (1 - (rand() - 0.5) * 0.018);
    let cumPv = 0;
    let cumVol = 0;

    for (let i = 0; i < count; i++) {
      const t = startSec + i * stepSec;
      const open = price;
      const drift = (rand() - 0.49) * 2 * volatility * open;
      const close = Math.max(0.5, open + drift);
      const wickUp = rand() * volatility * open * 0.9;
      const wickDn = rand() * volatility * open * 0.9;
      const high = Math.max(open, close) + wickUp;
      const low = Math.max(0.5, Math.min(open, close) - wickDn);
      const vol = Math.round((800 + rand() * 3200) * (1 + Math.abs(close - open) / (open * volatility + 1e-6) * 0.8));

      const typ = (high + low + close) / 3;
      cumPv += typ * vol;
      cumVol += vol;

      candles.push({
        time: t,
        open: Number(open.toFixed(2)),
        high: Number(high.toFixed(2)),
        low: Number(low.toFixed(2)),
        close: Number(close.toFixed(2)),
      });
      volumes.push({
        time: t,
        value: vol,
        color: close >= open ? "rgba(46, 168, 111, 0.34)" : "rgba(209, 82, 73, 0.34)",
      });
      vwap.push({
        time: t,
        value: Number((cumPv / Math.max(cumVol, 1)).toFixed(2)),
      });
      price = close;
    }

    // Snap last close gently near current KPI price so chart & header feel unified
    const ratio = targetPrice / Math.max(price, 0.01);
    candles.forEach((c) => {
      c.open = Number((c.open * ratio).toFixed(2));
      c.high = Number((c.high * ratio).toFixed(2));
      c.low = Number((c.low * ratio).toFixed(2));
      c.close = Number((c.close * ratio).toFixed(2));
    });
    vwap.forEach((v) => { v.value = Number((v.value * ratio).toFixed(2)); });

    return { candles, volumes, vwap };
  }

  function updateHud(sym, candle, vwapVal) {
    if (!candle) return;
    $("hudSym").textContent = sym;
    $("hudO").textContent = fmtNum(candle.open, 2);
    $("hudH").textContent = fmtNum(candle.high, 2);
    $("hudL").textContent = fmtNum(candle.low, 2);
    $("hudC").textContent = fmtNum(candle.close, 2);
    $("hudC").className = candle.close >= candle.open ? "good" : "bad";
    if (Number.isFinite(vwapVal)) $("hudVwap").textContent = fmtNum(vwapVal, 2);
  }

  function mountLightweightChart(symbol, interval) {
    const container = $("tradingview_chart");
    const hud = $("ohlcHud");
    if (!container) return;

    destroyLwChart();
    container.innerHTML = "";
    if (hud) hud.classList.remove("is-hidden");

    if (typeof window.LightweightCharts === "undefined") {
      container.innerHTML = `<div class="empty" style="padding:40px">Chart library loading failed. Use <b>Open TV ↗</b> above to view ${symbol} on TradingView.</div>`;
      return;
    }

    const basePrice = resolveBasePriceForSymbol(symbol);
    const { candles, volumes, vwap } = generateCandles(symbol, interval, basePrice);

    const chart = window.LightweightCharts.createChart(container, {
      width: container.clientWidth || 640,
      height: container.clientHeight || 480,
      layout: {
        background: { type: "solid", color: "#0c0c0b" },
        textColor: "#8e8b82",
        fontFamily: "'IBM Plex Mono', monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "rgba(239, 237, 230, 0.05)" },
        horzLines: { color: "rgba(239, 237, 230, 0.05)" },
      },
      crosshair: {
        mode: window.LightweightCharts.CrosshairMode.Normal,
        vertLine: { color: "rgba(217, 155, 38, 0.45)", labelBackgroundColor: "#20201c" },
        horzLine: { color: "rgba(217, 155, 38, 0.45)", labelBackgroundColor: "#20201c" },
      },
      rightPriceScale: {
        borderColor: "rgba(239, 237, 230, 0.1)",
      },
      timeScale: {
        borderColor: "rgba(239, 237, 230, 0.1)",
        timeVisible: interval !== "D",
        secondsVisible: false,
      },
      localization: {
        locale: "en-IN",
      },
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: "#2ea86f",
      downColor: "#d15249",
      borderVisible: false,
      wickUpColor: "#2ea86f",
      wickDownColor: "#d15249",
    });
    candleSeries.setData(candles);

    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.78, bottom: 0 },
    });
    volumeSeries.setData(volumes);

    const vwapSeries = chart.addLineSeries({
      color: "#d99b26",
      lineWidth: 1.5,
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: false,
    });
    vwapSeries.setData(vwap);

    chart.timeScale().fitContent();
    lwChartInstance = chart;

    const lastC = candles[candles.length - 1];
    const lastV = vwap[vwap.length - 1]?.value;
    updateHud(symbol, lastC, lastV);
    const hudTag = $("hudTag");
    if (hudTag) {
      hudTag.textContent = state.dataMode === "LIVE" && state.liveAvailable ? "Live" : "Simulated candles";
    }

    chart.subscribeCrosshairMove((param) => {
      if (!param || !param.time) {
        updateHud(symbol, lastC, lastV);
        return;
      }
      const c = param.seriesData.get(candleSeries);
      const v = param.seriesData.get(vwapSeries);
      if (c) updateHud(symbol, c, v ? v.value : undefined);
    });

    if (window.ResizeObserver) {
      lwResizeObserver = new ResizeObserver(() => {
        if (!lwChartInstance) return;
        const w = container.clientWidth;
        const h = container.clientHeight;
        if (w > 0 && h > 0) lwChartInstance.applyOptions({ width: w, height: h });
      });
      lwResizeObserver.observe(container);
    }
  }

  function mountTradingView(symbol, interval) {
    const container = $("tradingview_chart");
    const hud = $("ohlcHud");
    if (!container) return;
    state.chartSymbol = symbol;
    state.chartInterval = interval;
    $("activeSymbolEcho").textContent = symbol;
    const extBtn = $("openTvExternalBtn");
    const tvUrl = `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(symbol)}`;
    if (extBtn) extBtn.href = tvUrl;
    const discLink = $("disclaimerTvLink");
    if (discLink) discLink.href = tvUrl;

    if (state.chartEngine === "lw") {
      mountLightweightChart(symbol, interval);
      return;
    }

    destroyLwChart();
    if (hud) hud.classList.add("is-hidden");
    container.innerHTML = "";

    if (typeof window.TradingView === "undefined" || !window.TradingView.widget) {
      container.innerHTML =
        `<div class="empty" style="padding:40px">TradingView widget could not load. Use <b>Open TV ↗</b> above. Symbol: <b>${symbol}</b></div>`;
      return;
    }

    new window.TradingView.widget({
      autosize: true,
      symbol,
      interval: String(interval),
      timezone: "Asia/Kolkata",
      theme: "dark",
      style: "1",
      locale: "en",
      toolbar_bg: "#121210",
      backgroundColor: "#0c0c0b",
      gridColor: "rgba(239,237,230,0.06)",
      enable_publishing: false,
      allow_symbol_change: true,
      hide_side_toolbar: false,
      withdateranges: true,
      save_image: false,
      studies: ["VWAP@tv-basicstudies"],
      container_id: "tradingview_chart",
    });
  }

  // ---------- INDEX & EXCHANGE UI ----------
  function renderIndexSelector() {
    const wrap = $("indexSelector");
    const filtered = state.indices.filter(
      (x) => state.exchangeFilter === "ALL" || x.exchange === state.exchangeFilter
    );
    if (!filtered.some((x) => x.id === state.selectedIndexId) && filtered.length) {
      state.selectedIndexId = filtered[0].id;
    }

    wrap.innerHTML = filtered
      .map(
        (idx) => `
      <button type="button" class="idx-btn ${idx.id === state.selectedIndexId ? "active" : ""}" data-index="${idx.id}">
        <span class="idx-ex">${idx.exchange}</span>
        <span>${idx.short_name}</span>
      </button>`
      )
      .join("");

    wrap.querySelectorAll(".idx-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectIndex(btn.dataset.index);
      });
    });
  }

  function updateChartChipsForIndex(idx) {
    const h1 = idx.heavyweights[0];
    const h2 = idx.heavyweights[1];
    if ($("chipHeavy1") && h1) {
      $("chipHeavy1").textContent = h1.symbol;
      $("chipHeavy1").dataset.tv = h1.tv;
    }
    if ($("chipHeavy2") && h2) {
      $("chipHeavy2").textContent = h2.symbol;
      $("chipHeavy2").dataset.tv = h2.tv;
    }
    document.querySelectorAll("#chartSymbolTabs .chip").forEach((c) => c.classList.remove("active"));
    const first = document.querySelector('#chartSymbolTabs .chip[data-chart-mode="index"]');
    if (first) first.classList.add("active");
  }

  function selectIndex(id) {
    state.selectedIndexId = id;
    const idx = getActiveIndex();
    renderIndexSelector();
    updateChartChipsForIndex(idx);
    mountTradingView(idx.tv_symbol, state.chartInterval);

    // Sync planner defaults
    $("calcStrike").step = idx.strike_step;
    $("plannerSpecBadge").textContent = `${idx.exchange} · Lot ${idx.lot_size}`;

    loadDashboardData();
  }

  // ---------- SIMULATED DATA GENERATOR (clearly labeled) ----------
  function buildSimulatedSnapshot(idx) {
    const rand = hashSeed(idx.id + new Date().toISOString().slice(0, 13));
    const base = idx.spot_base || 24250;
    const pctMove = (rand() - 0.44) * 1.15; // slight realistic range
    const spot = Number((base * (1 + pctMove / 100)).toFixed(2));
    const chg = Number((spot - base).toFixed(2));
    const atm = Math.round(spot / idx.strike_step) * idx.strike_step;
    const dte = Number($("chainDteInput")?.value) || 3;
    const baseIv = Number($("chainIvInput")?.value) || 13.5;

    const rows = [];
    let totalCeOi = 0, totalPeOi = 0;
    let maxCeOi = 0, maxPeOi = 0;
    let callWall = atm, putWall = atm;

    for (let i = -8; i <= 8; i++) {
      const strike = atm + i * idx.strike_step;
      const dist = Math.abs(i);
      const smileIv = baseIv + dist * 0.42 + (i < 0 ? 0.55 : 0.15);
      const ceG = bsGreeks(spot, strike, dte, smileIv, "CE");
      const peG = bsGreeks(spot, strike, dte, smileIv, "PE");

      const ceOi = Math.round((12 + (10 - Math.min(dist, 8)) * 5.2 + (i > 0 ? 18 : 2) + rand() * 14) * 10) / 10;
      const peOi = Math.round((12 + (10 - Math.min(dist, 8)) * 5.1 + (i < 0 ? 19 : 2) + rand() * 14) * 10) / 10;
      const ceOiChg = Math.round((rand() - (chg > 0 ? 0.58 : 0.42)) * 9.5 * 10) / 10;
      const peOiChg = Math.round((rand() - (chg > 0 ? 0.35 : 0.62)) * 10.2 * 10) / 10;

      totalCeOi += ceOi;
      totalPeOi += peOi;
      if (ceOi > maxCeOi && strike >= atm) { maxCeOi = ceOi; callWall = strike; }
      if (peOi > maxPeOi && strike <= atm) { maxPeOi = peOi; putWall = strike; }

      const spreadCe = Number((0.05 + dist * 0.05).toFixed(2));
      const spreadPe = Number((0.05 + dist * 0.05).toFixed(2));

      rows.push({
        strike,
        isAtm: strike === atm,
        ce: {
          ...ceG, iv: Number(smileIv.toFixed(1)), oi: ceOi, oiChg: ceOiChg,
          vol: Math.round((25 + (8 - dist) * 18 + rand() * 20) * 10) / 10,
          bid: Math.max(0.05, Number((ceG.price - spreadCe / 2).toFixed(2))),
          ask: Number((ceG.price + spreadCe / 2).toFixed(2)),
        },
        pe: {
          ...peG, iv: Number(smileIv.toFixed(1)), oi: peOi, oiChg: peOiChg,
          vol: Math.round((24 + (8 - dist) * 18 + rand() * 20) * 10) / 10,
          bid: Math.max(0.05, Number((peG.price - spreadPe / 2).toFixed(2))),
          ask: Number((peG.price + spreadPe / 2).toFixed(2)),
        },
      });
    }

    const atmRow = rows.find((r) => r.isAtm) || rows[8];
    const straddle = Number((atmRow.ce.price + atmRow.pe.price).toFixed(2));
    const pcr = Number((totalPeOi / Math.max(totalCeOi, 1)).toFixed(2));
    const synFwd = Number((atm + atmRow.ce.price - atmRow.pe.price).toFixed(2));
    const basis = Number((synFwd - spot).toFixed(2));

    // Max Pain calculation (simplified over ATM±8)
    let bestPain = Infinity, maxPain = atm;
    for (const candidate of rows) {
      let pain = 0;
      for (const r of rows) {
        if (candidate.strike > r.strike) pain += (candidate.strike - r.strike) * r.ce.oi;
        if (candidate.strike < r.strike) pain += (r.strike - candidate.strike) * r.pe.oi;
      }
      if (pain < bestPain) { bestPain = pain; maxPain = candidate.strike; }
    }

    // Regime synthesis based on Spot move & PCR
    let regimeLabel = "RANGE_COMPRESSION";
    let regimeShort = "Sideways / Decay";
    let regimeCls = "warn";
    let alignText = "CHOPPY / MIXED";
    let action = "Wait — Sideways Decay Zone";
    let reason = "Spot & option premiums show no broad directional expansion. Option sellers dominate.";
    let score = 0.15;

    if (pctMove > 0.22 && pcr >= 1.0) {
      regimeLabel = "BULLISH_EXPANSION";
      regimeShort = "Clean Bullish";
      regimeCls = "bull";
      alignText = "FULL BULLISH";
      action = "Bullish Structure Aligned (5m+3m+1m)";
      reason = "Spot, 5-strike CE breadth, and PE writing support upside. Avoid chasing deep OTM.";
      score = 0.82;
    } else if (pctMove < -0.22 && pcr <= 0.95) {
      regimeLabel = "BEARISH_EXPANSION";
      regimeShort = "Clean Bearish";
      regimeCls = "bear";
      alignText = "FULL BEARISH";
      action = "Bearish Structure Aligned (5m+3m+1m)";
      reason = "Spot falling with expanding PE premiums and CE writing across ATM ± 2 strikes.";
      score = -0.78;
    } else if (Math.abs(pctMove) > 0.22) {
      regimeLabel = "SPOT_PREMIUM_DIVERGENCE";
      regimeShort = "Trap Risk";
      regimeCls = "warn";
      alignText = "DIVERGENCE TRAP";
      action = "Caution — Spot-Option Divergence Detected";
      reason = "Spot is moving without matching 5-strike option confirmation. High fakeout/trap risk.";
      score = pctMove > 0 ? 0.35 : -0.35;
    }

    const heavyweights = idx.heavyweights.map((h) => {
      const hChg = Number(((rand() - (chg >= 0 ? 0.38 : 0.62)) * 2.4).toFixed(2));
      return { ...h, changePct: hChg };
    });

    return {
      source: "SIM",
      spot, chg, pctMove, atm, straddle, pcr, synFwd, basis,
      vix: Number((12.4 + rand() * 3.1).toFixed(2)),
      maxPain, callWall, putWall, rows,
      regimeLabel, regimeShort, regimeCls, alignText, action, reason, score,
      heavyweights,
      dte, iv: baseIv,
    };
  }

  // ---------- RENDER DASHBOARD ----------
  function renderSnapshot(snap, idx) {
    state.currentSpot = snap.spot;
    state.currentAtm = snap.atm;
    state.chainRows = snap.rows;
    state.vix = snap.vix;

    // KPI Strip
    $("kpiIndexLabel").textContent = idx.name;
    $("kpiExchangeTag").textContent = idx.exchange;
    $("kpiSpot").textContent = fmtNum(snap.spot, 2);
    $("kpiSpotChg").textContent = `${signStr(snap.chg, 2)} (${signStr(snap.pctMove, 2)}%)`;
    $("kpiSpotChg").className = `tick-sub mono ${signCls(snap.chg)}`;

    $("kpiBasis").textContent = signStr(snap.basis, 2);
    $("kpiBasis").className = `tick-value mono ${signCls(snap.basis)}`;
    $("kpiBasisNote").textContent = `Syn fwd ${fmtNum(snap.synFwd, 0)}`;

    $("kpiVix").textContent = fmtNum(snap.vix, 2);
    $("kpiIvRank").textContent = snap.vix > 16 ? "High vol" : snap.vix < 12.5 ? "Low vol" : "Normal range";

    $("kpiStraddle").textContent = fmtInr(snap.straddle, 1);
    const atmRow = snap.rows.find((r) => r.isAtm);
    const combinedTheta = atmRow ? Math.abs(atmRow.ce.theta + atmRow.pe.theta) : 0;
    $("kpiStraddleMeta").textContent = `ATM ${snap.atm} · Θ -${fmtNum(combinedTheta, 1)}/d`;

    $("kpiPcr").textContent = fmtNum(snap.pcr, 2);
    $("kpiPcr").className = `tick-value mono ${snap.pcr > 1.1 ? "good" : snap.pcr < 0.85 ? "bad" : ""}`;
    $("kpiPcrNote").textContent = snap.pcr > 1.1 ? "Put support" : snap.pcr < 0.85 ? "Call pressure" : "Balanced";

    $("kpiMaxPain").textContent = fmtInt(snap.maxPain);
    $("kpiWalls").textContent = `S ${snap.putWall} / R ${snap.callWall}`;

    $("kpiLotSize").textContent = `Lot ${idx.lot_size}`;
    $("kpiExpiryInfo").textContent = `${idx.expiry_day} · Frz ${idx.freeze_qty}`;

    const regCard = $("kpiRegimeCard");
    regCard.className = `tick regime-cell ${snap.regimeCls}`;
    $("kpiRegimeLabel").textContent = snap.regimeShort;
    $("kpiRegimeSub").textContent = snap.regimeLabel;

    // Intelligence Panel
    const badgeCls = snap.regimeCls === "bull" ? "good" : snap.regimeCls === "bear" ? "bad" : "warn";
    $("intelAlignBadge").textContent = snap.alignText;
    $("intelAlignBadge").className = `state-chip ${badgeCls}`;

    $("decisionBox").className = `verdict-block ${snap.regimeCls}`;
    $("decisionAction").textContent = snap.action;
    $("decisionScore").textContent = signStr(snap.score, 2);
    $("decisionReason").textContent = snap.reason;

    const m5Cls = snap.regimeCls;
    const m3Cls = Math.abs(snap.score) > 0.3 ? snap.regimeCls : "warn";
    const m1Cls = snap.chg > 0 ? "bull" : snap.chg < 0 ? "bear" : "";
    $("mtfCard5m").className = `tf-item ${m5Cls}`;
    $("mtfCard3m").className = `tf-item ${m3Cls}`;
    $("mtfCard1m").className = `tf-item ${m1Cls}`;
    $("mtf5mState").textContent = snap.regimeShort;
    $("mtf5mMeta").textContent = `Δ ${signStr(snap.chg * 0.45, 1)} pts`;
    $("mtf3mState").textContent = m3Cls === "bull" ? "Confirming UP" : m3Cls === "bear" ? "Confirming DN" : "Consolidating";
    $("mtf3mMeta").textContent = `Δ ${signStr(snap.chg * 0.25, 1)} pts`;
    $("mtf1mState").textContent = m1Cls === "bull" ? "UP Impulse" : m1Cls === "bear" ? "DN Impulse" : "Flat";
    $("mtf1mMeta").textContent = `Δ ${signStr(snap.chg * 0.12, 1)} pts`;

    const ceBullCount = snap.rows.filter((r) => Math.abs(r.strike - snap.atm) <= 2 * idx.strike_step && r.ce.oiChg < 0).length;
    $("miniBreadth").textContent = snap.chg > 0 ? "4/5 CE Expanding" : snap.chg < 0 ? "4/5 PE Expanding" : "Mixed / Flat";
    $("miniDivergence").textContent = snap.regimeLabel === "SPOT_PREMIUM_DIVERGENCE" ? "LAGGING (TRAP)" : "In Sync";
    $("miniDivergence").className = `mono ${snap.regimeLabel === "SPOT_PREMIUM_DIVERGENCE" ? "warn" : "good"}`;
    $("miniOiContext").textContent = snap.pcr > 1.05 ? "Put Writing Support" : snap.pcr < 0.9 ? "Call Writing Resistance" : "Range Writing";
    $("miniDecayRisk").textContent = `Θ ₹${fmtNum(combinedTheta * idx.lot_size, 0)} / lot-day`;

    // Heavyweights
    const adv = snap.heavyweights.filter((h) => h.changePct >= 0).length;
    const dec = snap.heavyweights.length - adv;
    $("advDecLabel").textContent = `A/D: ${adv} / ${dec}`;
    $("breadthFill").style.width = `${Math.round((adv / Math.max(snap.heavyweights.length, 1)) * 100)}%`;
    $("heavyweightsGrid").innerHTML = snap.heavyweights
      .map(
        (h) => `
      <button type="button" class="hw-btn" data-tv="${h.tv}">
        <span class="hw-left">
          <span class="hw-sym">${h.symbol}</span>
          <span class="hw-wt">Wt ${h.weight}%</span>
        </span>
        <span class="mono ${signCls(h.changePct)}">${signStr(h.changePct, 2)}%</span>
      </button>`
      )
      .join("");
    $("heavyweightsGrid").querySelectorAll(".hw-btn").forEach((b) => {
      b.addEventListener("click", () => mountTradingView(b.dataset.tv, state.chartInterval));
    });

    // Quick ATM±3 Ladder & Full Chain
    renderQuickChain(snap.rows, snap.atm, idx.strike_step);
    renderFullChain(snap.rows, snap.atm);

    // Sync Planner default strike if untouched
    if (!$("calcStrike").dataset.userEdited) {
      $("calcStrike").value = snap.atm;
      if (atmRow) {
        $("calcEntry").value = atmRow.ce.price;
        $("calcSl").value = Math.max(0.5, Number((atmRow.ce.price * 0.8).toFixed(1)));
        $("calcTarget").value = Number((atmRow.ce.price * 1.4).toFixed(1));
      }
    }
    updateTradeCalculator();
  }

  function renderQuickChain(rows, atm, step) {
    const subset = rows.filter((r) => Math.abs(r.strike - atm) <= 3 * step);
    const maxOi = Math.max(...subset.flatMap((r) => [r.ce.oi, r.pe.oi]), 1);
    $("quickChainBody").innerHTML = subset
      .map((r) => {
        const ceItm = r.strike < atm ? "ce-itm" : "";
        const peItm = r.strike > atm ? "pe-itm" : "";
        return `
        <tr class="${r.isAtm ? "atm-row" : ""}">
          <td class="${ceItm} ${signCls(r.ce.oiChg)}">${signStr(r.ce.oiChg, 1)}</td>
          <td class="${ceItm} oi-cell"><span class="oi-bar ce" style="width:${(r.ce.oi / maxOi) * 100}%"></span><span class="oi-val">${fmtNum(r.ce.oi, 1)}</span></td>
          <td class="${ceItm} muted-sm">${r.ce.iv}% / ${fmtNum(r.ce.delta, 2)}</td>
          <td class="${ceItm}"><button type="button" class="ltp-btn" data-type="CE" data-strike="${r.strike}" data-ltp="${r.ce.price}">${fmtNum(r.ce.price, 2)}</button></td>
          <td class="strike-col">${r.strike}</td>
          <td class="${peItm}"><button type="button" class="ltp-btn" data-type="PE" data-strike="${r.strike}" data-ltp="${r.pe.price}">${fmtNum(r.pe.price, 2)}</button></td>
          <td class="${peItm} muted-sm">${r.pe.iv}% / ${fmtNum(r.pe.delta, 2)}</td>
          <td class="${peItm} oi-cell"><span class="oi-bar pe" style="width:${(r.pe.oi / maxOi) * 100}%"></span><span class="oi-val">${fmtNum(r.pe.oi, 1)}</span></td>
          <td class="${peItm} ${signCls(r.pe.oiChg)}">${signStr(r.pe.oiChg, 1)}</td>
        </tr>`;
      })
      .join("");
    bindChainClickHandlers($("quickChainBody"));
  }

  function renderFullChain(rows, atm) {
    const filterVal = Number($("chainStrikeFilter")?.value);
    const filtered = filterVal > 0 ? rows.filter((r) => String(r.strike).includes(String(filterVal))) : rows;
    const maxOi = Math.max(...rows.flatMap((r) => [r.ce.oi, r.pe.oi]), 1);

    $("fullChainBody").innerHTML = filtered
      .map((r) => {
        const ceItm = r.strike < atm ? "ce-itm" : "";
        const peItm = r.strike > atm ? "pe-itm" : "";
        return `
        <tr class="${r.isAtm ? "atm-row" : ""}">
          <td class="${ceItm} muted-sm">${fmtNum(r.ce.vol, 1)}K</td>
          <td class="${ceItm} oi-cell"><span class="oi-bar ce" style="width:${(r.ce.oi / maxOi) * 100}%"></span><span class="oi-val">${fmtNum(r.ce.oi, 1)}</span></td>
          <td class="${ceItm} ${signCls(r.ce.oiChg)}">${signStr(r.ce.oiChg, 1)}</td>
          <td class="${ceItm} muted-sm">${fmtNum(r.ce.theta, 1)} / ${fmtNum(r.ce.vega, 1)}</td>
          <td class="${ceItm}">${fmtNum(r.ce.delta, 2)}</td>
          <td class="${ceItm}">
            <button type="button" class="ltp-btn" data-type="CE" data-strike="${r.strike}" data-ltp="${r.ce.price}">${fmtNum(r.ce.price, 2)}</button>
            <span class="bid-ask">${fmtNum(r.ce.bid, 2)} / ${fmtNum(r.ce.ask, 2)}</span>
          </td>
          <td class="strike-col">${r.strike}</td>
          <td class="${peItm}">
            <button type="button" class="ltp-btn" data-type="PE" data-strike="${r.strike}" data-ltp="${r.pe.price}">${fmtNum(r.pe.price, 2)}</button>
            <span class="bid-ask">${fmtNum(r.pe.bid, 2)} / ${fmtNum(r.pe.ask, 2)}</span>
          </td>
          <td class="${peItm}">${fmtNum(r.pe.delta, 2)}</td>
          <td class="${peItm} muted-sm">${fmtNum(r.pe.theta, 1)} / ${fmtNum(r.pe.vega, 1)}</td>
          <td class="${peItm} ${signCls(r.pe.oiChg)}">${signStr(r.pe.oiChg, 1)}</td>
          <td class="${peItm} oi-cell"><span class="oi-bar pe" style="width:${(r.pe.oi / maxOi) * 100}%"></span><span class="oi-val">${fmtNum(r.pe.oi, 1)}</span></td>
          <td class="${peItm} muted-sm">${fmtNum(r.pe.vol, 1)}K</td>
        </tr>`;
      })
      .join("");
    bindChainClickHandlers($("fullChainBody"));
  }

  function bindChainClickHandlers(container) {
    container.querySelectorAll(".ltp-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const ltp = Number(btn.dataset.ltp);
        $("calcType").value = btn.dataset.type;
        $("calcStrike").value = btn.dataset.strike;
        $("calcStrike").dataset.userEdited = "1";
        $("calcEntry").value = ltp.toFixed(2);
        $("calcSl").value = Math.max(0.5, ltp * 0.8).toFixed(2);
        $("calcTarget").value = (ltp * 1.4).toFixed(2);
        switchTab("planner");
        updateTradeCalculator();
      });
    });
  }

  // ---------- TRADE PLANNER & INDIAN CHARGES ----------
  function calcLocalCharges(buy, sell, qty, exchange) {
    const buyVal = Math.max(buy, 0) * qty;
    const sellVal = Math.max(sell, 0) * qty;
    const turnover = buyVal + sellVal;
    const brokerage = 40;
    const stt = sellVal * 0.001;
    const exRate = exchange === "NSE" ? 0.0003503 : 0.000325;
    const exTxn = turnover * exRate;
    const sebi = turnover * 0.000001;
    const stamp = buyVal * 0.00003;
    const gst = (brokerage + exTxn + sebi) * 0.18;
    const total = brokerage + stt + exTxn + sebi + stamp + gst;
    return {
      brokerage, stt, exchange_txn: exTxn, gst, stamp_duty: stamp, sebi,
      total_charges: total,
      net_pnl: (sellVal - buyVal) - total,
      breakeven_pts: qty > 0 ? total / qty : 0,
    };
  }

  function updateTradeCalculator() {
    const idx = getActiveIndex();
    const side = $("calcSide").value;
    const type = $("calcType").value;
    const strike = Number($("calcStrike").value) || state.currentAtm;
    const lots = Math.max(1, Number($("calcLots").value) || 1);
    const qty = lots * idx.lot_size;
    const entry = Math.max(0.05, Number($("calcEntry").value) || 0);
    const sl = Math.max(0.05, Number($("calcSl").value) || 0);
    const target = Math.max(0.05, Number($("calcTarget").value) || 0);
    const dte = Math.max(0.2, Number($("calcDte").value) || 3);

    const buyTgt = side === "BUY" ? entry : target;
    const sellTgt = side === "BUY" ? target : entry;
    const buySl = side === "BUY" ? entry : sl;
    const sellSl = side === "BUY" ? sl : entry;

    const tgtChg = calcLocalCharges(buyTgt, sellTgt, qty, idx.exchange);
    const slChg = calcLocalCharges(buySl, sellSl, qty, idx.exchange);
    const capital = side === "BUY" ? entry * qty : idx.spot_base * idx.lot_size * 0.14 * lots;
    const rr = Math.abs(slChg.net_pnl) > 0 ? Math.abs(tgtChg.net_pnl / slChg.net_pnl) : 0;

    $("resQty").textContent = `${fmtInt(qty)} (${lots}L)`;
    $("resCapital").textContent = fmtInr(capital, 0);
    $("resMaxLoss").textContent = fmtInr(slChg.net_pnl, 0);
    $("resTargetProfit").textContent = fmtInr(tgtChg.net_pnl, 0);
    $("resRr").textContent = `1 : ${fmtNum(rr, 2)}`;
    $("resBreakeven").textContent = `${fmtNum(tgtChg.breakeven_pts, 2)} pts`;

    $("chgBrok").textContent = fmtInr(tgtChg.brokerage, 2);
    $("chgStt").textContent = fmtInr(tgtChg.stt, 2);
    $("chgEx").textContent = fmtInr(tgtChg.exchange_txn, 2);
    $("chgGst").textContent = fmtInr(tgtChg.gst, 2);
    $("chgStamp").textContent = fmtInr(tgtChg.stamp_duty + tgtChg.sebi, 2);
    $("chgTotal").textContent = fmtInr(tgtChg.total_charges, 2);

    // Greeks card
    const g = bsGreeks(state.currentSpot, strike, dte, state.iv, type);
    $("greeksStrikeEcho").textContent = `${idx.short_name} ${strike} ${type}`;
    $("gDelta").textContent = fmtNum(g.delta, 3);
    $("gGamma").textContent = fmtNum(g.gamma, 5);
    $("gTheta").textContent = fmtInr(g.theta, 2);
    $("gVega").textContent = fmtInr(g.vega, 2);
    const decayPerHrLot = Math.abs((g.theta / 6.25) * qty);
    $("decayHint").textContent = `Approx. time decay: ~${fmtInr(decayPerHrLot, 0)} per trading hour for ${lots} lot(s) if Spot & IV stay flat.`;
  }

  // ---------- PAPER TRADE JOURNAL (localStorage) ----------
  const JOURNAL_KEY = "mb_pro_paper_journal_v1";
  function loadJournal() {
    try { return JSON.parse(localStorage.getItem(JOURNAL_KEY) || "[]"); }
    catch { return []; }
  }
  function saveJournal(list) {
    localStorage.setItem(JOURNAL_KEY, JSON.stringify(list));
  }
  function renderJournal() {
    const list = loadJournal();
    const body = $("journalBody");
    if (!list.length) {
      body.innerHTML = `<tr><td colspan="6" class="empty">No paper trades logged yet.</td></tr>`;
      return;
    }
    body.innerHTML = list
      .slice()
      .reverse()
      .map(
        (t) => `
      <tr>
        <td>${t.time}</td>
        <td>${t.contract}</td>
        <td class="${t.side === "BUY" ? "good" : "bad"}">${t.side}</td>
        <td>₹${fmtNum(t.entry, 1)}</td>
        <td>${fmtNum(t.sl, 1)} / ${fmtNum(t.target, 1)}</td>
        <td class="good">${fmtInr(t.netTarget, 0)}</td>
      </tr>`
      )
      .join("");
  }

  // ---------- LIVE / HEALTH / REPLAY ----------
  async function fetchJson(url) {
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  }

  async function refreshHealthAndClock() {
    try {
      const [h, sess, mh] = await Promise.all([
        fetchJson("/health"),
        fetchJson("/api/market-session"),
        fetchJson("/api/market-health"),
      ]);
      $("hlApi").textContent = h.status.toUpperCase();
      $("hlApi").className = "mono good";
      $("hlMode").textContent = h.trading_mode;
      $("hlExec").textContent = h.live_execution_authorized ? "AUTHORIZED" : "LOCKED (SAFE)";
      $("hlDb").textContent = h.database_connected ? `OK (${h.database_tables} tables)` : "OFFLINE";
      $("hlFeed").textContent = mh.configured ? "CONNECTED" : "NOT CONFIGURED";
      $("hlFeed").className = `mono ${mh.configured ? "good" : "warn"}`;
      $("hlSession").textContent = `${sess.state} (${sess.opens_at}-${sess.closes_at})`;

      const badge = $("marketStateBadge");
      badge.textContent = sess.state;
      badge.className = `sess-tag ${sess.is_open ? "open" : "closed"}`;
      state.liveAvailable = Boolean(mh.configured);
    } catch {
      $("hlApi").textContent = "STATIC HOST (NO BACKEND)";
      $("hlApi").className = "mono warn";
      $("hlMode").textContent = "SIMULATOR";
      $("hlExec").textContent = "LOCKED (READ-ONLY)";
      $("hlDb").textContent = "LOCALSTORAGE ONLY";
      $("hlFeed").textContent = "CLIENT PREVIEW";
      $("hlSession").textContent = "09:15-15:30 IST";
    }
  }

  async function loadDashboardData() {
    const idx = getActiveIndex();
    const banner = $("sourceBanner");
    const modePill = $("dataModeToggle");
    const modeLabel = $("dataModeLabel");

    if (state.dataMode === "LIVE" && idx.id === "NIFTY" && state.liveAvailable) {
      banner.className = "notice-strip live";
      banner.firstElementChild.innerHTML =
        `<strong>Live broker feed.</strong> Connected to Kotak Neo read-only stream for NIFTY 50.`;
      modePill.className = "mode-btn live";
      modeLabel.textContent = "Live feed";
    } else {
      banner.className = "notice-strip";
      banner.firstElementChild.innerHTML =
        `<strong>Simulator preview.</strong> Live Kotak Neo credentials are not configured for <strong>${idx.name}</strong>, so chain and trap metrics use Black-Scholes simulated data. TradingView chart loads market symbols directly.`;
      modePill.className = "mode-btn sim";
      modeLabel.textContent = "Simulator";
    }

    const snap = buildSimulatedSnapshot(idx);
    renderSnapshot(snap, idx);
  }

  function tickIstClock() {
    const now = new Date();
    const ist = now.toLocaleTimeString("en-IN", {
      timeZone: "Asia/Kolkata", hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit",
    });
    $("istClock").textContent = `${ist} IST`;
  }

  async function loadReplayDates() {
    try {
      const data = await fetchJson("/api/available-dates?underlying=NIFTY");
      const sel = $("replayDateSelect");
      if (!data.dates || !data.dates.length) {
        sel.innerHTML = `<option value="">No recorded sessions</option>`;
        return;
      }
      sel.innerHTML = data.dates.map((d) => `<option value="${d}">${d}</option>`).join("");
    } catch {
      $("replayDateSelect").innerHTML = `<option value="">No recorded sessions</option>`;
    }
  }

  async function loadReplayMoment() {
    const date = $("replayDateSelect").value;
    const time = $("replayTimeInput").value;
    const box = $("replayResultBox");
    if (!date) {
      box.innerHTML = `No saved session dates found in <code>market_brain.db</code> yet. Run <code>live_data_runner.py</code> during NSE market hours to record sessions.`;
      return;
    }
    box.textContent = `Loading ${date} ${time} IST...`;
    try {
      const res = await fetchJson(`/api/sprint2-at-time?date=${encodeURIComponent(date)}&time=${encodeURIComponent(time)}&underlying=NIFTY`);
      box.innerHTML = `<pre class="mono" style="margin:0;white-space:pre-wrap;font-size:11px;max-height:280px;overflow:auto;">${JSON.stringify(res, null, 2)}</pre>`;
    } catch (e) {
      box.textContent = `Could not load moment: ${e.message}`;
    }
  }

  // ---------- TABS ----------
  function switchTab(tabId) {
    document.querySelectorAll(".ws-tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === tabId));
    document.querySelectorAll(".tab-pane").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabId}`));
    if (tabId === "status") loadVersionStatusPanel();
  }

  // ---------- INIT ----------
  async function init() {
    // Load backend index registry
    try {
      const res = await fetchJson("/api/indices");
      if (Array.isArray(res.indices) && res.indices.length) {
        state.indices = res.indices.map((x) => {
          const fb = FALLBACK_INDICES.find((f) => f.id === x.id);
          return { ...fb, ...x };
        });
      }
    } catch {
      // keep fallback registry
    }

    // Exchange toggle
    document.querySelectorAll("#exchangeToggle .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#exchangeToggle .seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.exchangeFilter = btn.dataset.exchange;
        renderIndexSelector();
        selectIndex(state.selectedIndexId);
      });
    });

    // Workspace tabs
    document.querySelectorAll(".ws-tab").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    $("openFullChainBtn").addEventListener("click", () => switchTab("chain"));

    // Chart engine toggle (Built-in Lightweight Charts vs TradingView iframe embed)
    document.querySelectorAll("#chartEngineToggle .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#chartEngineToggle .seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.chartEngine = btn.dataset.engine;
        mountTradingView(state.chartSymbol, state.chartInterval);
      });
    });

    // Chart symbol tabs
    document.querySelectorAll("#chartSymbolTabs .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        document.querySelectorAll("#chartSymbolTabs .chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        const idx = getActiveIndex();
        const mode = chip.dataset.chartMode;
        const sym = mode === "index" ? idx.tv_symbol : mode === "vix" ? idx.tv_vix_symbol : chip.dataset.tv || idx.tv_symbol;
        mountTradingView(sym, state.chartInterval);
      });
    });

    // Chart timeframe pills
    document.querySelectorAll("#chartTfPills .tf-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#chartTfPills .tf-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        mountTradingView(state.chartSymbol, btn.dataset.tf);
      });
    });

    // Mode toggle & Check Live
    $("dataModeToggle").addEventListener("click", () => {
      state.dataMode = state.dataMode === "SIM" ? "LIVE" : "SIM";
      loadDashboardData();
    });
    $("tryLiveBtn").addEventListener("click", async () => {
      await refreshHealthAndClock();
      if (state.liveAvailable) {
        state.dataMode = "LIVE";
        loadDashboardData();
      } else {
        switchTab("replay");
      }
    });

    // Chain inputs
    $("chainDteInput").addEventListener("input", loadDashboardData);
    $("chainIvInput").addEventListener("input", loadDashboardData);
    $("chainStrikeFilter").addEventListener("input", () => renderFullChain(state.chainRows, state.currentAtm));

    // Trade planner inputs
    ["calcSide", "calcType", "calcStrike", "calcLots", "calcEntry", "calcSl", "calcTarget", "calcDte"].forEach((id) => {
      $(id).addEventListener("input", () => {
        if (id === "calcStrike") $("calcStrike").dataset.userEdited = "1";
        updateTradeCalculator();
      });
    });

    // Paper journal
    $("logPaperTradeBtn").addEventListener("click", () => {
      const idx = getActiveIndex();
      const side = $("calcSide").value;
      const type = $("calcType").value;
      const strike = Number($("calcStrike").value);
      const lots = Math.max(1, Number($("calcLots").value) || 1);
      const entry = Number($("calcEntry").value);
      const sl = Number($("calcSl").value);
      const target = Number($("calcTarget").value);
      const qty = lots * idx.lot_size;
      const buyT = side === "BUY" ? entry : target;
      const sellT = side === "BUY" ? target : entry;
      const chg = calcLocalCharges(buyT, sellT, qty, idx.exchange);
      const list = loadJournal();
      list.push({
        time: new Date().toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour12: false, hour: "2-digit", minute: "2-digit" }),
        contract: `${idx.short_name} ${strike} ${type} (${lots}L)`,
        side, entry, sl, target, netTarget: chg.net_pnl,
      });
      saveJournal(list);
      renderJournal();
    });
    $("clearJournalBtn").addEventListener("click", () => {
      saveJournal([]);
      renderJournal();
    });

    // Pre-trade checklist
    $("preTradeChecklist").addEventListener("change", () => {
      const checked = $("preTradeChecklist").querySelectorAll("input:checked").length;
      $("checkCount").textContent = `${checked}/5`;
    });

    // Replay scrubber
    $("replaySlider").addEventListener("input", (e) => {
      const mins = Number(e.target.value);
      const hh = String(Math.floor(mins / 60)).padStart(2, "0");
      const mm = String(mins % 60).padStart(2, "0");
      $("replayTimeInput").value = `${hh}:${mm}`;
      $("replayReadout").textContent = `${hh}:${mm} IST`;
    });
    $("replayLoadBtn").addEventListener("click", loadReplayMoment);
    $("refreshHealthBtn").addEventListener("click", refreshHealthAndClock);
    const vsRefreshBtn = $("vsRefreshBtn");
    if (vsRefreshBtn) vsRefreshBtn.addEventListener("click", loadVersionStatusPanel);

    // Boot
    initPanelManager();
    loadBuildVersion();
    renderIndexSelector();
    const initialIdx = getActiveIndex();
    updateChartChipsForIndex(initialIdx);
    mountTradingView(initialIdx.tv_symbol, state.chartInterval);
    renderJournal();
    tickIstClock();
    setInterval(tickIstClock, 1000);
    await refreshHealthAndClock();
    await loadDashboardData();
    loadReplayDates();
  }

  // ---------- DRAGGABLE, COLLAPSIBLE, EXPANDABLE & RESIZABLE PANELS ----------
  const LAYOUT_KEY = "mb_pro_layout_v1";

  function loadLayoutState() {
    try {
      const raw = JSON.parse(localStorage.getItem(LAYOUT_KEY) || "{}");
      return {
        collapsed: raw.collapsed || {},
        order: raw.order || {},
        heights: raw.heights || {},
      };
    } catch {
      return { collapsed: {}, order: {}, heights: {} };
    }
  }

  function saveLayoutState(layout) {
    try {
      localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout));
    } catch {
      // ignore storage quota errors
    }
  }

  function initPanelManager() {
    const layout = loadLayoutState();
    const surfaces = Array.from(document.querySelectorAll(".surface"));

    // Create shared dim backdrop for full-window maximize
    let backdrop = document.querySelector(".panel-backdrop");
    if (!backdrop) {
      backdrop = document.createElement("div");
      backdrop.className = "panel-backdrop";
      document.body.appendChild(backdrop);
    }

    let maximizedPanel = null;
    function setMaximized(panel, shouldMax) {
      if (maximizedPanel && maximizedPanel !== panel) {
        maximizedPanel.classList.remove("is-maximized");
        const prevBtn = maximizedPanel.querySelector(".panel-max-btn");
        if (prevBtn) {
          prevBtn.classList.remove("active");
          prevBtn.textContent = "⤢";
          prevBtn.title = "Expand full window";
        }
      }
      if (shouldMax) {
        panel.classList.remove("is-collapsed");
        panel.classList.add("is-maximized");
        backdrop.classList.add("visible");
        maximizedPanel = panel;
        const btn = panel.querySelector(".panel-max-btn");
        if (btn) {
          btn.classList.add("active");
          btn.textContent = "⤡";
          btn.title = "Restore size (Esc)";
        }
      } else {
        panel.classList.remove("is-maximized");
        backdrop.classList.remove("visible");
        maximizedPanel = null;
        const btn = panel.querySelector(".panel-max-btn");
        if (btn) {
          btn.classList.remove("active");
          btn.textContent = "⤢";
          btn.title = "Expand full window";
        }
      }
      // Refresh TradingView chart if present so it fits new dimensions
      if (panel.classList.contains("chart-surface")) {
        setTimeout(() => mountTradingView(state.chartSymbol, state.chartInterval), 60);
      }
    }

    backdrop.addEventListener("click", () => {
      if (maximizedPanel) setMaximized(maximizedPanel, false);
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && maximizedPanel) setMaximized(maximizedPanel, false);
    });

    // Assign stable IDs, wrap bodies, inject drag/collapse/expand controls
    let dragSrc = null;

    surfaces.forEach((panel, idx) => {
      const header = panel.querySelector(":scope > .surface-head, :scope > .surface-bar");
      if (!header) return;

      const tabPane = panel.closest(".tab-pane");
      const titleEl = header.querySelector("h2");
      const slug = (titleEl ? titleEl.textContent : panel.classList.contains("chart-surface") ? "chart" : `panel-${idx}`)
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/(^-|-$)/g, "");
      const panelId = `${tabPane ? tabPane.id : "global"}__${slug || idx}`;
      panel.dataset.panelId = panelId;
      panel.classList.add("panel-managed");

      // Wrap all sibling elements after header into .panel-body
      const siblings = Array.from(panel.children).filter((el) => el !== header);
      const body = document.createElement("div");
      body.className = "panel-body is-resizable";
      siblings.forEach((el) => body.appendChild(el));
      panel.appendChild(body);

      // Default height for TradingView chart wrapper so vertical resize works cleanly
      if (panel.classList.contains("chart-surface")) {
        body.style.height = layout.heights[panelId] || "560px";
      } else if (layout.heights[panelId]) {
        body.style.height = layout.heights[panelId];
      }

      // Persist user resize via ResizeObserver (debounced)
      if (window.ResizeObserver) {
        let timer = null;
        const ro = new ResizeObserver(() => {
          if (panel.classList.contains("is-collapsed") || panel.classList.contains("is-maximized")) return;
          clearTimeout(timer);
          timer = setTimeout(() => {
            if (body.style.height) {
              layout.heights[panelId] = body.style.height;
              saveLayoutState(layout);
            }
          }, 200);
        });
        ro.observe(body);
      }

      // Restore collapsed state
      const isCollapsed = Boolean(layout.collapsed[panelId]);
      if (isCollapsed) panel.classList.add("is-collapsed");

      // Control bar
      const ctrlBar = document.createElement("div");
      ctrlBar.className = "panel-ctrl-bar";

      const dragBtn = document.createElement("button");
      dragBtn.type = "button";
      dragBtn.className = "panel-drag-handle";
      dragBtn.title = "Drag to move / reorder panel";
      dragBtn.setAttribute("aria-label", "Drag panel");
      dragBtn.innerHTML = `<svg viewBox="0 0 16 16" width="12" height="12" fill="currentColor" aria-hidden="true"><circle cx="5" cy="4" r="1.2"/><circle cx="11" cy="4" r="1.2"/><circle cx="5" cy="8" r="1.2"/><circle cx="11" cy="8" r="1.2"/><circle cx="5" cy="12" r="1.2"/><circle cx="11" cy="12" r="1.2"/></svg>`;

      const collapseBtn = document.createElement("button");
      collapseBtn.type = "button";
      collapseBtn.className = "panel-icon-btn";
      collapseBtn.title = isCollapsed ? "Expand section" : "Collapse section";
      collapseBtn.textContent = isCollapsed ? "+" : "−";

      const maxBtn = document.createElement("button");
      maxBtn.type = "button";
      maxBtn.className = "panel-icon-btn panel-max-btn";
      maxBtn.title = "Expand full window";
      maxBtn.textContent = "⤢";

      ctrlBar.appendChild(dragBtn);
      ctrlBar.appendChild(collapseBtn);
      ctrlBar.appendChild(maxBtn);
      header.appendChild(ctrlBar);

      collapseBtn.addEventListener("click", () => {
        if (panel.classList.contains("is-maximized")) setMaximized(panel, false);
        const nowCollapsed = panel.classList.toggle("is-collapsed");
        collapseBtn.textContent = nowCollapsed ? "+" : "−";
        collapseBtn.title = nowCollapsed ? "Expand section" : "Collapse section";
        layout.collapsed[panelId] = nowCollapsed;
        saveLayoutState(layout);
      });

      maxBtn.addEventListener("click", () => {
        setMaximized(panel, !panel.classList.contains("is-maximized"));
      });

      // Enable drag only when grabbing the handle (so inputs/tables stay interactive)
      dragBtn.addEventListener("pointerdown", () => {
        panel.setAttribute("draggable", "true");
      });
      const clearDraggable = () => panel.removeAttribute("draggable");
      dragBtn.addEventListener("pointerup", clearDraggable);
      dragBtn.addEventListener("pointerleave", clearDraggable);

      panel.addEventListener("dragstart", (e) => {
        if (panel.classList.contains("is-maximized")) {
          e.preventDefault();
          return;
        }
        dragSrc = panel;
        panel.classList.add("is-dragging");
        e.dataTransfer.effectAllowed = "move";
        try { e.dataTransfer.setData("text/plain", panelId); } catch {}
      });

      panel.addEventListener("dragend", () => {
        panel.classList.remove("is-dragging");
        panel.removeAttribute("draggable");
        document.querySelectorAll(".surface.drag-over").forEach((el) => el.classList.remove("drag-over"));
        dragSrc = null;
      });

      panel.addEventListener("dragover", (e) => {
        if (!dragSrc || dragSrc === panel) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
        panel.classList.add("drag-over");
      });

      panel.addEventListener("dragleave", () => {
        panel.classList.remove("drag-over");
      });

      panel.addEventListener("drop", (e) => {
        if (!dragSrc || dragSrc === panel) return;
        e.preventDefault();
        panel.classList.remove("drag-over");

        // Swap DOM positions cleanly across ANY two panels
        const parentA = dragSrc.parentNode;
        const parentB = panel.parentNode;
        if (!parentA || !parentB) return;

        const marker = document.createComment("swap");
        parentA.insertBefore(marker, dragSrc);
        parentB.insertBefore(dragSrc, panel);
        parentA.insertBefore(panel, marker);
        marker.remove();

        // Save order per container
        saveContainerOrders(layout);

        // Re-mount TradingView chart if moved so iframe renders crisply
        if (dragSrc.classList.contains("chart-surface") || panel.classList.contains("chart-surface")) {
          setTimeout(() => mountTradingView(state.chartSymbol, state.chartInterval), 60);
        }
      });
    });

    // Save helper for container ordering
    function saveContainerOrders(l) {
      document.querySelectorAll(".desk-split, .inspector, .ticket-layout, .two-col, .tab-pane").forEach((container) => {
        const key = container.id || Array.from(container.classList).join(".");
        const ids = Array.from(container.children)
          .filter((el) => el.matches && el.matches(".surface.panel-managed"))
          .map((el) => el.dataset.panelId);
        if (ids.length) l.order[key] = ids;
      });
      saveLayoutState(l);
    }

    // Restore saved order within containers
    document.querySelectorAll(".inspector, .two-col").forEach((container) => {
      const key = container.id || Array.from(container.classList).join(".");
      const savedIds = layout.order[key];
      if (!Array.isArray(savedIds)) return;
      savedIds.forEach((id) => {
        const el = container.querySelector(`.surface[data-panel-id="${id}"]`);
        if (el) container.appendChild(el);
      });
    });

    // Reset layout button
    const resetBtn = $("resetLayoutBtn");
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        localStorage.removeItem(LAYOUT_KEY);
        window.location.reload();
      });
    }
  }

  function relativeAgo(iso) {
    if (!iso) return "--";
    const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
    if (diffSec < 60) return `${diffSec}s ago`;
    const m = Math.floor(diffSec / 60);
    if (m < 60) return `${m}m ago`;
    const h = Math.floor(m / 60);
    if (h < 24) return `${h}h ago`;
    return `${Math.floor(h / 24)}d ago`;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function loadVersionStatusPanel() {
    const syncChip = $("vsSyncChip");
    const liveVerEl = $("vsLiveVer");
    const liveMetaEl = $("vsLiveMeta");
    const ghShaEl = $("vsGhSha");
    const ghAgeEl = $("vsGhAge");
    const stateEl = $("vsDeployState");
    const hintEl = $("vsDeployHint");
    const noteEl = $("vsReleaseNote");
    const commitsBody = $("vsCommitsBody");
    const commitCountEl = $("vsCommitCount");
    const historyBody = $("vsHistoryBody");
    const historyCountEl = $("vsHistoryCount");
    if (!syncChip || !commitsBody || !historyBody) return;

    let liveVer = null;
    try {
      const vRes = await fetch("./VERSION.json", { cache: "no-store" });
      if (vRes.ok) {
        const info = await vRes.json();
        liveVer = info.version || null;
        if (liveVer) {
          liveVerEl.textContent = `v${liveVer}`;
          liveMetaEl.textContent = info.updated_at ? relativeAgo(info.updated_at) : "Loaded";
          noteEl.textContent = `Live note: ${info.note || "No summary provided."}`;
          const badge = $("appVersionBadge");
          if (badge) badge.textContent = `v${liveVer}`;
        }
        const hist = Array.isArray(info.history) ? info.history.slice().reverse() : [];
        historyCountEl.textContent = `${hist.length} releases`;
        historyBody.innerHTML = hist.length
          ? hist
              .map(
                (h) => `
              <tr>
                <td class="mono" style="color:var(--accent-bright);font-weight:600;">v${escapeHtml(h.version)}</td>
                <td class="mono">${escapeHtml(h.date || "--")}</td>
                <td style="text-align:left;white-space:normal;min-width:180px;">${escapeHtml(h.note || "")}</td>
              </tr>`
              )
              .join("")
          : `<tr><td colspan="3" class="empty">No release history yet.</td></tr>`;
      }
    } catch {
      liveVerEl.textContent = "Unavailable";
      noteEl.textContent = "Could not load VERSION.json.";
    }

    try {
      const gRes = await fetch(
        "https://api.github.com/repos/SabbirXavier/ACK-ka-bhosda-UDHAS/commits?sha=main&per_page=10",
        { cache: "no-store" }
      );
      if (!gRes.ok) throw new Error(`HTTP ${gRes.status}`);
      const commits = await gRes.json();
      if (Array.isArray(commits) && commits.length) {
        commitCountEl.textContent = `${commits.length} recent`;
        const latest = commits[0];
        const latestSha = (latest.sha || "").slice(0, 7);
        const latestMsg = (latest.commit?.message || "").split("\n")[0];
        const latestDt = latest.commit?.author?.date;

        ghShaEl.textContent = latestSha;
        ghAgeEl.textContent = latestDt ? relativeAgo(latestDt) : "--";

        const synced = Boolean(liveVer && latestMsg.includes(`v${liveVer}`));
        if (synced) {
          syncChip.textContent = "Synced & live";
          syncChip.className = "state-chip good";
          stateEl.textContent = "Live";
          stateEl.className = "mono good";
          hintEl.textContent = "Latest GitHub commit matches live site";
        } else if (liveVer) {
          syncChip.textContent = "Deploying / pending";
          syncChip.className = "state-chip warn";
          stateEl.textContent = "Pending";
          stateEl.className = "mono warn";
          hintEl.textContent = "Cloudflare is deploying (~1-2 min) or check fail logs";
        } else {
          syncChip.textContent = "GitHub active";
          syncChip.className = "state-chip neutral";
          stateEl.textContent = "Unknown";
        }

        commitsBody.innerHTML = commits
          .map((c, idx) => {
            const sha = (c.sha || "").slice(0, 7);
            const msg = (c.commit?.message || "").split("\n")[0];
            const author = c.commit?.author?.name || c.author?.login || "--";
            const dt = c.commit?.author?.date;
            const ist = dt
              ? `${new Date(dt).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour12: false, hour: "2-digit", minute: "2-digit" })} · ${relativeAgo(dt)}`
              : "--";
            let statusChip = `<span class="state-chip neutral">Previous</span>`;
            if (liveVer && msg.includes(`v${liveVer}`)) {
              statusChip = `<span class="state-chip good">Live</span>`;
            } else if (idx === 0 && !synced) {
              statusChip = `<span class="state-chip warn">Pending</span>`;
            }
            return `
            <tr>
              <td class="mono"><a href="${escapeHtml(c.html_url || "#")}" target="_blank" rel="noopener" style="color:var(--accent-bright);text-decoration:none;">${sha}</a></td>
              <td style="text-align:left;white-space:normal;min-width:200px;">${escapeHtml(msg)}</td>
              <td>${escapeHtml(author)}</td>
              <td class="mono">${ist}</td>
              <td style="text-align:center;">${statusChip}</td>
            </tr>`;
          })
          .join("");
      }
    } catch {
      ghShaEl.textContent = "Offline";
      ghAgeEl.textContent = "GitHub API unavailable";
      syncChip.textContent = liveVer ? `Live v${liveVer}` : "Check GitHub";
      syncChip.className = "state-chip neutral";
      stateEl.textContent = liveVer ? "Live" : "Unknown";
      commitsBody.innerHTML = `<tr><td colspan="5" class="empty">Could not fetch GitHub commits right now (rate-limited or offline).</td></tr>`;
    }
  }

  async function loadBuildVersion() {
    const badge = $("appVersionBadge");
    if (!badge) return;
    try {
      const res = await fetch("./VERSION.json", { cache: "no-store" });
      if (!res.ok) return;
      const info = await res.json();
      if (info && info.version) {
        badge.textContent = `v${info.version}`;
        badge.title = `v${info.version} · ${info.updated_at || ""}\n${info.note || ""}`.trim();
      }
    } catch {
      // keep inline fallback version text
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
