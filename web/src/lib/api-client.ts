import {
  buildDeterministicBacktest,
  buildDeterministicExecutionOrder,
  buildDeterministicGeminiEvaluation,
  buildDeterministicWalkForward,
  cancelOfflineExecutionOrder,
  flattenOfflineExecutionPositions,
  GEMINI_CONFLUENCE_BY_SYMBOL,
  getOfflineReconciliationStatus,
  getOfflineV3Profiles,
  INITIAL_CONTROL_PLANE_SNAPSHOT,
  INITIAL_EXECUTION_STATUS,
  INITIAL_PRIVATE_STREAM_STATUS,
  runOfflineReconciliation,
  updateOfflineV3Profile,
} from "./demo-data";
import type {
  BacktestEquityPoint,
  BacktestRequestPayload,
  BacktestSummary,
  BacktestTradeRecord,
  ControlPlaneSnapshot,
  EvaluateSignalRequestPayload,
  ExecutionExchangeProfile,
  ExecutionMarketType,
  ExecutionMode,
  ExecutionOrder,
  ExecutionOrderRequestPayload,
  ExecutionOrderStatus,
  ExecutionPosition,
  ExecutionStatus,
  FibLevels,
  FlattenPositionsRequestPayload,
  GeminiConfluenceAssessment,
  PrivateStreamStatus,
  ReconciliationStatus,
  ScannerSettings,
  ScannerSignal,
  ScannerStatus,
  SignalDirection,
  StrategyVersion,
  StreamStatus,
  SymbolTicker,
  TelemetrySnapshot,
  V3SymbolProfile,
  WalkForwardFold,
  WalkForwardFoldMetrics,
  WalkForwardPeriodPlateauStat,
  WalkForwardRequestPayload,
  WalkForwardSensitivityCell,
  WalkForwardSuiteResult,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/+$/, "") || "";

const API_KEY = process.env.NEXT_PUBLIC_API_KEY || "";

type AnyRecord = Record<string, unknown>;

function buildHeaders(extra?: HeadersInit): HeadersInit {
  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  if (API_KEY) {
    headers["X-API-Key"] = API_KEY;
  }
  if (extra && typeof extra === "object" && !Array.isArray(extra)) {
    Object.assign(headers, extra);
  }
  return headers;
}

async function fetchJson<T>(
  path: string,
  init?: RequestInit,
  timeoutMs = 1800
): Promise<T | null> {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: buildHeaders(init?.headers),
      signal: controller.signal,
      cache: "no-store",
    });
    clearTimeout(timer);
    if (!response.ok) return null;
    return (await response.json()) as T;
  } catch {
    return null;
  }
}

function asNum(value: unknown, fallback: number): number {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return fallback;
}

function asBool(value: unknown, fallback: boolean): boolean {
  if (typeof value === "boolean") return value;
  return fallback;
}

function asStr(value: unknown, fallback: string): string {
  return typeof value === "string" && value.length > 0 ? value : fallback;
}

function normalizeDirection(value: unknown, fallback: SignalDirection): SignalDirection {
  const upper = typeof value === "string" ? value.toUpperCase() : "";
  if (upper === "SHORT") return "SHORT";
  if (upper === "LONG") return "LONG";
  return fallback;
}

function normalizeFibLevels(
  raw: unknown,
  fallback: FibLevels
): FibLevels {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as AnyRecord;
  return {
    "0.0": asNum(obj["0.0"] ?? obj["0"], fallback["0.0"]),
    "0.382": asNum(obj["0.382"], fallback["0.382"]),
    "0.500": asNum(obj["0.500"] ?? obj["0.5"], fallback["0.500"]),
    "0.618": asNum(obj["0.618"], fallback["0.618"]),
    "0.786": asNum(obj["0.786"], fallback["0.786"]),
    "1.000": asNum(obj["1.000"] ?? obj["1.0"] ?? obj["1"], fallback["1.000"]),
    "1.272": asNum(obj["1.272"], fallback["1.272"]),
  };
}

function normalizeSignal(
  raw: AnyRecord,
  idx: number,
  fallbackFib: FibLevels
): ScannerSignal {
  const direction = normalizeDirection(raw.direction, "LONG");
  const patternRaw = asStr(
    raw.pattern,
    direction === "SHORT" ? "LL-LH-LL" : "HH-LH-HH"
  );
  const pattern: "HH-LH-HH" | "LL-LH-LL" =
    patternRaw === "LL-LH-LL" ? "LL-LH-LL" : "HH-LH-HH";

  const createdAt = asStr(raw.created_at ?? raw.time, "14:00:00");
  const timeMatch = createdAt.match(/(\d{2}:\d{2}:\d{2})/);
  const time = timeMatch ? timeMatch[1] : createdAt.slice(0, 8);

  return {
    id: String(raw.id ?? `sig-live-${idx}`),
    time,
    symbol: asStr(raw.symbol, "BTCUSDT").toUpperCase(),
    period: asStr(raw.period, "15m"),
    direction,
    pattern,
    price: asNum(raw.price, 0),
    stopLoss: asNum(raw.stopLoss ?? raw.stop_loss, 0),
    takeProfit: asNum(raw.takeProfit ?? raw.take_profit, 0),
    rrRatio: asNum(raw.rrRatio ?? raw.risk_reward, 1.5),
    volume24h: asNum(raw.volume24h ?? raw.volume, 0),
    chainValidated: asBool(raw.chainValidated ?? raw.chain_validated, true),
    confluenceScore: asNum(raw.confluenceScore ?? raw.confluence_score, 85),
    fibLevels: normalizeFibLevels(raw.fibLevels ?? raw.fib_levels, fallbackFib),
  };
}

function normalizeStrategyVersion(
  value: unknown,
  fallback: StrategyVersion
): StrategyVersion {
  if (value === "v1" || value === "v2" || value === "v3") return value;
  return fallback;
}

function normalizeSettings(
  raw: AnyRecord | null,
  fallback: ScannerSettings
): ScannerSettings {
  if (!raw) return fallback;
  const strategyVersion = normalizeStrategyVersion(
    raw.strategy_version ?? raw.strategyVersion,
    fallback.strategy_version
  );

  return {
    parity: asStr(raw.parity, fallback.parity),
    min_leverage: asNum(raw.min_leverage, fallback.min_leverage),
    min_volume: asNum(raw.min_volume, fallback.min_volume),
    max_volume: asNum(raw.max_volume, fallback.max_volume),
    zigzag_period: asNum(raw.zigzag_period, fallback.zigzag_period),
    period_1: asStr(raw.period_1, fallback.period_1),
    period_2: asStr(raw.period_2, fallback.period_2),
    wait_time: asNum(raw.wait_time, fallback.wait_time),
    telegram_alerts_enabled: asBool(
      raw.telegram_alerts_enabled,
      fallback.telegram_alerts_enabled
    ),
    non_repainting_confirmation: asBool(
      raw.non_repainting_confirmation,
      fallback.non_repainting_confirmation
    ),
    mtf_enabled: asBool(raw.mtf_enabled, fallback.mtf_enabled),
    ws_trigger_enabled: asBool(
      raw.ws_trigger_enabled,
      fallback.ws_trigger_enabled
    ),
    trailing_stop_enabled: asBool(
      raw.trailing_stop_enabled,
      fallback.trailing_stop_enabled
    ),
    strategy_version: strategyVersion,
  };
}

function normalizeStreamStatus(
  raw: AnyRecord | null,
  fallback: StreamStatus,
  telemetryRaw?: AnyRecord | null
): StreamStatus {
  if (!raw) return fallback;

  let state: StreamStatus["state"] = fallback.state;
  if (
    raw.state === "CONNECTED" ||
    raw.state === "RECONNECTING" ||
    raw.state === "DISCONNECTED"
  ) {
    state = raw.state;
  } else if (typeof raw.connected === "boolean") {
    state = raw.connected ? "CONNECTED" : "DISCONNECTED";
  }

  const topics = Array.isArray(raw.subscribedTopics)
    ? (raw.subscribedTopics as string[])
    : Array.isArray(raw.topics)
    ? (raw.topics as string[])
    : fallback.subscribedTopics;

  let wsTriggeredFallback = fallback.wsTriggeredScans;
  if (telemetryRaw && Array.isArray(telemetryRaw.metrics)) {
    const wsMetric = (telemetryRaw.metrics as AnyRecord[]).find(
      (m) => m.name === "scanner_ws_triggered_scans_total"
    );
    if (wsMetric && typeof wsMetric.value === "number") {
      wsTriggeredFallback = wsMetric.value;
    }
  }

  return {
    endpoint: asStr(raw.endpoint ?? raw.ws_url, fallback.endpoint),
    protocol: asStr(raw.protocol, fallback.protocol),
    state,
    heartbeatIntervalSec: asNum(
      raw.heartbeatIntervalSec ?? raw.heartbeat_interval_sec,
      fallback.heartbeatIntervalSec
    ),
    lastPongAgoSec: asNum(
      raw.lastPongAgoSec ?? raw.last_pong_ago_sec,
      fallback.lastPongAgoSec
    ),
    pongRttMs: asNum(raw.pongRttMs ?? raw.pong_rtt_ms, fallback.pongRttMs),
    reconnects24h: asNum(
      raw.reconnects24h ?? raw.reconnects_24h,
      fallback.reconnects24h
    ),
    subscribedTopics: topics,
    rateLimitHeadroomPct: asNum(
      raw.rateLimitHeadroomPct ?? raw.rate_limit_headroom_pct,
      fallback.rateLimitHeadroomPct
    ),
    confirmedBarsReceived: asNum(
      raw.confirmedBarsReceived ??
        raw.confirmed_bars_received ??
        raw.messages_received,
      fallback.confirmedBarsReceived
    ),
    wsTriggeredScans: asNum(
      raw.wsTriggeredScans ?? raw.ws_triggered_scans,
      wsTriggeredFallback
    ),
    warmedBarsTotal: asNum(
      raw.warmedBarsTotal ?? raw.warmed_bars_total,
      fallback.warmedBarsTotal
    ),
  };
}

export async function fetchControlPlaneSnapshot(): Promise<ControlPlaneSnapshot> {
  const [statusRaw, signalsRaw, settingsRaw, streamRaw, telemetryRaw] =
    await Promise.all([
      fetchJson<Partial<ScannerStatus> & AnyRecord>("/api/v1/status"),
      fetchJson<{ signals?: AnyRecord[] } | AnyRecord[]>("/api/v1/signals"),
      fetchJson<AnyRecord>("/api/v1/settings"),
      fetchJson<AnyRecord>("/api/v1/streams/status"),
      fetchJson<Partial<TelemetrySnapshot> & AnyRecord>("/api/v1/telemetry"),
    ]);

  const anyLive = [statusRaw, signalsRaw, settingsRaw, streamRaw, telemetryRaw].some(
    (entry) =>
      entry &&
      typeof entry === "object" &&
      (!("dataSource" in entry) ||
        (entry as { dataSource?: string }).dataSource !== "snapshot")
  );

  const fallback = INITIAL_CONTROL_PLANE_SNAPSHOT;

  const status: ScannerStatus = statusRaw
    ? {
        status:
          statusRaw.status === "running" ||
          statusRaw.status === "waiting" ||
          statusRaw.status === "stopped"
            ? statusRaw.status
            : fallback.status.status,
        totalSymbols: asNum(
          statusRaw.totalSymbols ?? statusRaw.total_symbols,
          fallback.status.totalSymbols
        ),
        scannedSymbols: asNum(
          statusRaw.scannedSymbols ?? statusRaw.scanned_symbols,
          fallback.status.scannedSymbols
        ),
        activeSignals24h: asNum(
          statusRaw.activeSignals24h ?? statusRaw.found_signals,
          fallback.status.activeSignals24h
        ),
        avgRrRatio: asNum(
          statusRaw.avgRrRatio ?? statusRaw.avg_rr_ratio,
          fallback.status.avgRrRatio
        ),
        backtestProfitFactor: asNum(
          statusRaw.backtestProfitFactor ?? statusRaw.backtest_profit_factor,
          fallback.status.backtestProfitFactor
        ),
        scanCycleLatencyMs: asNum(
          statusRaw.scanCycleLatencyMs ?? statusRaw.scan_cycle_latency_ms,
          fallback.status.scanCycleLatencyMs
        ),
        currentSymbol: asStr(
          statusRaw.currentSymbol ?? statusRaw.current_symbol,
          fallback.status.currentSymbol
        ),
        currentPeriod: asStr(
          statusRaw.currentPeriod ?? statusRaw.current_period,
          fallback.status.currentPeriod
        ),
        lastScanAt: asStr(
          statusRaw.lastScanAt ?? statusRaw.last_scan_at,
          fallback.status.lastScanAt
        ),
      }
    : fallback.status;

  const rawSignalList = Array.isArray(signalsRaw)
    ? signalsRaw
    : signalsRaw && Array.isArray(signalsRaw.signals)
    ? signalsRaw.signals
    : null;

  const signals: ScannerSignal[] =
    rawSignalList && rawSignalList.length > 0
      ? rawSignalList.map((entry, idx) =>
          normalizeSignal(
            entry,
            idx,
            fallback.signals[idx % fallback.signals.length].fibLevels
          )
        )
      : fallback.signals;

  const settings = normalizeSettings(settingsRaw, fallback.settings);
  const stream = normalizeStreamStatus(streamRaw, fallback.stream, telemetryRaw);
  const telemetry: TelemetrySnapshot = telemetryRaw
    ? { ...fallback.telemetry, ...telemetryRaw }
    : fallback.telemetry;

  return {
    dataSource: anyLive ? "live" : "snapshot",
    status,
    signals,
    settings,
    stream,
    telemetry,
  };
}

export async function updateScannerSettings(
  next: ScannerSettings
): Promise<{ ok: boolean; settings: ScannerSettings; live: boolean }> {
  const response = await fetchJson<AnyRecord>("/api/v1/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(next),
  });

  if (response) {
    const isLive = response.dataSource !== "snapshot";
    return {
      ok: true,
      settings: normalizeSettings(response, next),
      live: isLive,
    };
  }
  return { ok: true, settings: next, live: false };
}

function normalizeGeminiEvaluation(
  raw: AnyRecord,
  payload: EvaluateSignalRequestPayload
): GeminiConfluenceAssessment {
  const symbol = asStr(raw.symbol, payload.symbol).toUpperCase();
  const direction = normalizeDirection(
    raw.direction,
    payload.direction ?? "LONG"
  );
  const pattern = asStr(
    raw.pattern,
    payload.pattern || (direction === "SHORT" ? "LL-LH-LL" : "HH-LH-HH")
  );
  const fallbackRef =
    GEMINI_CONFLUENCE_BY_SYMBOL[symbol as SymbolTicker] ??
    GEMINI_CONFLUENCE_BY_SYMBOL.BTCUSDT;

  const rawConf = asNum(raw.confidence, fallbackRef.confidence / 100);
  const confidence =
    rawConf <= 1.0 ? Math.round(rawConf * 100) : Math.round(rawConf);

  const verdictRaw = String(
    raw.structuralVerdict ?? raw.structural_verdict ?? "CONFIRMED"
  ).toUpperCase();
  const structuralVerdict: GeminiConfluenceAssessment["structuralVerdict"] =
    verdictRaw === "REJECTED"
      ? "REJECTED"
      : verdictRaw === "WATCH"
      ? "WATCH"
      : "CONFIRMED";

  const dataSource: "live" | "snapshot" =
    raw.dataSource === "snapshot" ? "snapshot" : "live";
  const mode: GeminiConfluenceAssessment["mode"] =
    raw.mode === "live" && dataSource === "live"
      ? "live"
      : "deterministic_fallback";

  const chainSteps = Array.isArray(raw.chainSteps ?? raw.chain_steps)
    ? ((raw.chainSteps ?? raw.chain_steps) as GeminiConfluenceAssessment["chainSteps"])
    : fallbackRef.chainSteps;

  return {
    symbol,
    model: asStr(raw.model, "gemini-3.8-flash"),
    evaluatedAt: asStr(
      raw.evaluatedAt ?? raw.evaluated_at,
      `${new Date().toISOString().slice(11, 19)} UTC`
    ),
    direction,
    pattern,
    confidence,
    structuralVerdict,
    mode,
    dataSource,
    mtfAligned: asBool(
      raw.mtfAligned ?? raw.mtf_aligned,
      payload.mtf_aligned ?? true
    ),
    htfPeriod: asStr(raw.htfPeriod ?? raw.htf_period, payload.htf_period ?? "1h"),
    chainSteps,
    summary: asStr(raw.summary, fallbackRef.summary),
    riskNote: asStr(raw.riskNote ?? raw.risk_note, fallbackRef.riskNote),
  };
}

export async function evaluateSignalWithGemini(
  payload: EvaluateSignalRequestPayload
): Promise<GeminiConfluenceAssessment> {
  const response = await fetchJson<AnyRecord>(
    "/api/v1/ai/evaluate",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    15000
  );

  if (response) {
    return normalizeGeminiEvaluation(response, payload);
  }
  return buildDeterministicGeminiEvaluation(payload);
}

function formatEpochToUtc(epochMs: unknown, fallbackLabel: string): string {
  if (typeof epochMs === "number" && Number.isFinite(epochMs)) {
    const ms = epochMs > 1e11 ? epochMs : epochMs * 1000;
    const d = new Date(ms);
    if (!Number.isNaN(d.getTime())) {
      return d.toISOString().slice(0, 16).replace("T", " ");
    }
  }
  return fallbackLabel;
}

function normalizeBacktestResponse(
  raw: AnyRecord,
  payload: BacktestRequestPayload
): BacktestSummary {
  const dataSource: "live" | "snapshot" =
    raw.dataSource === "snapshot" ? "snapshot" : "live";
  const symbol = asStr(raw.symbol, payload.symbol).toUpperCase();
  const strategyVersion = normalizeStrategyVersion(
    raw.strategyVersion ?? raw.strategy_version,
    payload.strategy_version
  );
  const mtfEnabled = asBool(
    raw.mtfEnabled ?? raw.mtf_enabled,
    payload.mtf_enabled
  );
  const trailingStop = asBool(
    raw.trailingStop ?? raw.trailing_stop ?? raw.trailing_stop_enabled,
    payload.trailing_stop_enabled
  );
  const confirmationLagBars = asNum(
    raw.confirmationLagBars ?? raw.zigzag_period,
    payload.zigzag_period
  );
  const feeBps = asNum(raw.feeBps ?? raw.fee_bps, payload.fee_bps);
  const slippageBps = asNum(
    raw.slippageBps ?? raw.slippage_bps,
    payload.slippage_bps ?? 2.0
  );

  // Normalize equityCurve (can be number[] from FastAPI or BacktestEquityPoint[] from offline snapshot)
  const rawCurve = Array.isArray(raw.equityCurve ?? raw.equity_curve)
    ? ((raw.equityCurve ?? raw.equity_curve) as unknown[])
    : [];

  let equityCurve: BacktestEquityPoint[] = [];
  if (rawCurve.length > 0 && typeof rawCurve[0] === "number") {
    let peak = rawCurve[0] as number;
    const nums = rawCurve as number[];
    // Downsample gently only if very dense, keeping first and last points intact
    const step = nums.length > 160 ? Math.ceil(nums.length / 120) : 1;
    for (let i = 0; i < nums.length; i++) {
      const val = Number(nums[i]);
      if (val > peak) peak = val;
      if (i % step === 0 || i === nums.length - 1) {
        const dd = peak > 0 ? Number((((val - peak) / peak) * 100).toFixed(2)) : 0;
        equityCurve.push({
          tradeIndex: i,
          date: `Bar ${i + 1}`,
          nonRepaintingEquity: Number(val.toFixed(2)),
          drawdownPct: dd,
        });
      }
    }
  } else if (rawCurve.length > 0 && typeof rawCurve[0] === "object") {
    equityCurve = (rawCurve as AnyRecord[]).map((pt, i) => ({
      tradeIndex: asNum(pt.tradeIndex ?? pt.trade_index, i),
      date: asStr(pt.date, `Bar ${i + 1}`),
      nonRepaintingEquity: asNum(
        pt.nonRepaintingEquity ?? pt.non_repainting_equity ?? pt.equity,
        10000
      ),
      drawdownPct: asNum(pt.drawdownPct ?? pt.drawdown_pct, 0),
      naiveEquity:
        pt.naiveEquity !== undefined || pt.naive_equity !== undefined
          ? asNum(pt.naiveEquity ?? pt.naive_equity, 10000)
          : undefined,
    }));
  }

  const rawTrades = Array.isArray(raw.trades) ? (raw.trades as AnyRecord[]) : [];
  const trades: BacktestTradeRecord[] = rawTrades.map((tr, i) => {
    const direction = normalizeDirection(tr.direction, "LONG");
    const entryPrice = asNum(tr.entryPrice ?? tr.entry_price, 0);
    const exitPrice = asNum(tr.exitPrice ?? tr.exit_price, 0);
    const stopLoss = asNum(tr.stop_loss ?? tr.stopLoss, entryPrice);
    const qty = asNum(tr.qty, 0);
    const netPnlUsd = asNum(tr.netPnlUsd ?? tr.net_pnl, 0);
    const netPnlPct = asNum(tr.netPnlPct ?? tr.pnl_pct, 0);

    let rMultiple = tr.rMultiple ?? tr.r_multiple;
    if (typeof rMultiple !== "number") {
      const initialRiskUsd = Math.abs(entryPrice - stopLoss) * qty;
      if (initialRiskUsd > 1e-6) {
        rMultiple = Number((netPnlUsd / initialRiskUsd).toFixed(2));
      } else {
        rMultiple = netPnlUsd >= 0 ? 1.5 : -1.0;
      }
    }

    const entryBar = asNum(tr.entry_bar, confirmationLagBars);
    const pivotB = asNum(tr.pivot_b_idx, 0);
    const lag = asNum(
      tr.confirmationLagBars,
      Math.max(confirmationLagBars, entryBar - pivotB)
    );

    return {
      id: String(tr.id ?? `bt-live-${i + 1}`),
      closedAt: asStr(
        tr.closedAt,
        formatEpochToUtc(tr.exit_timestamp, `Bar ${asNum(tr.exit_bar, i + 1)}`)
      ),
      symbol: asStr(tr.symbol, symbol),
      direction,
      pattern: asStr(
        tr.pattern,
        direction === "SHORT" ? "LL-LH-LL" : "HH-LH-HH"
      ),
      entryPrice,
      exitPrice,
      confirmationLagBars: lag,
      rMultiple: Number(Number(rMultiple).toFixed(2)),
      netPnlUsd: Number(netPnlUsd.toFixed(2)),
      netPnlPct: Number(netPnlPct.toFixed(2)),
      outcome:
        tr.outcome === "WIN" || tr.outcome === "LOSS"
          ? tr.outcome
          : netPnlUsd > 0
          ? "WIN"
          : "LOSS",
      exitReason:
        typeof tr.exit_reason === "string"
          ? tr.exit_reason
          : typeof tr.exitReason === "string"
          ? tr.exitReason
          : undefined,
    };
  });

  const totalTrades = asNum(raw.totalTrades ?? raw.total_trades, trades.length);
  const winningTrades = asNum(
    raw.winningTrades ?? raw.winning_trades,
    trades.filter((t) => t.outcome === "WIN").length
  );
  const losingTrades = asNum(
    raw.losingTrades ?? raw.losing_trades,
    Math.max(0, totalTrades - winningTrades)
  );
  const overallWinRate = asNum(
    raw.overallWinRate ?? raw.win_rate_pct,
    totalTrades > 0 ? Number(((winningTrades / totalTrades) * 100).toFixed(1)) : 0
  );

  const longTrades = trades.filter((t) => t.direction === "LONG");
  const shortTrades = trades.filter((t) => t.direction === "SHORT");
  const computedLongWr =
    longTrades.length > 0
      ? Number(
          (
            (longTrades.filter((t) => t.outcome === "WIN").length /
              longTrades.length) *
            100
          ).toFixed(1)
        )
      : overallWinRate;
  const computedShortWr =
    shortTrades.length > 0
      ? Number(
          (
            (shortTrades.filter((t) => t.outcome === "WIN").length /
              shortTrades.length) *
            100
          ).toFixed(1)
        )
      : overallWinRate;

  const rawDd = asNum(raw.maxDrawdownPct ?? raw.max_drawdown_pct, 0);
  const maxDrawdownPct = rawDd > 0 ? -rawDd : rawDd;

  return {
    symbol,
    strategyVersion,
    mtfEnabled,
    trailingStop,
    dataSource,
    windowLabel: asStr(
      raw.windowLabel,
      `${symbol} · ${asStr(raw.period, payload.period ?? "15m")} · ${strategyVersion.toUpperCase()}${
        mtfEnabled ? " + 1h MTF" : ""
      }`
    ),
    confirmationLagBars,
    feeBps,
    slippageBps,
    totalTrades,
    winningTrades,
    losingTrades,
    longWinRate: asNum(raw.longWinRate, computedLongWr),
    shortWinRate: asNum(raw.shortWinRate, computedShortWr),
    overallWinRate,
    profitFactor: asNum(raw.profitFactor ?? raw.profit_factor, 0),
    sharpeRatio: asNum(raw.sharpeRatio ?? raw.sharpe_ratio, 0),
    maxDrawdownPct,
    netReturnPct: asNum(raw.netReturnPct ?? raw.total_return_pct, 0),
    totalFees: asNum(raw.totalFees ?? raw.total_fees, 0),
    equityCurve,
    trades,
  };
}

export async function runBacktest(
  payload: BacktestRequestPayload
): Promise<BacktestSummary> {
  const response = await fetchJson<AnyRecord>(
    "/api/v1/backtest",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        symbol: payload.symbol,
        period: payload.period ?? "15m",
        htf_period: payload.mtf_enabled ? payload.htf_period ?? "1h" : null,
        zigzag_period: payload.zigzag_period,
        fee_bps: payload.fee_bps,
        slippage_bps: payload.slippage_bps ?? 2.0,
        strategy_version: payload.strategy_version,
        mtf_enabled: payload.mtf_enabled,
        trailing_stop_enabled: payload.trailing_stop_enabled,
        candle_count: payload.candle_count ?? 300,
        use_synthetic: payload.use_synthetic ?? true,
      }),
    },
    15000
  );

  if (response) {
    return normalizeBacktestResponse(response, payload);
  }
  return buildDeterministicBacktest(payload);
}

function normalizeSensitivityCell(raw: AnyRecord): WalkForwardSensitivityCell {
  return {
    zigzagPeriod: asNum(raw.zigzagPeriod ?? raw.zigzag_period, 10),
    feeBps: asNum(raw.feeBps ?? raw.fee_bps, 5.5),
    totalReturnPct: asNum(raw.totalReturnPct ?? raw.total_return_pct, 0),
    sharpeRatio: asNum(raw.sharpeRatio ?? raw.sharpe_ratio, 0),
    profitFactor: asNum(raw.profitFactor ?? raw.profit_factor, 0),
    maxDrawdownPct: asNum(raw.maxDrawdownPct ?? raw.max_drawdown_pct, 0),
    winRatePct: asNum(raw.winRatePct ?? raw.win_rate_pct, 0),
    totalTrades: asNum(raw.totalTrades ?? raw.total_trades, 0),
    finalEquity: asNum(raw.finalEquity ?? raw.final_equity, 10000),
    totalFees: asNum(raw.totalFees ?? raw.total_fees, 0),
  };
}

function normalizeFoldMetrics(raw: AnyRecord | undefined): WalkForwardFoldMetrics {
  const src = raw ?? {};
  return {
    totalReturnPct: asNum(src.totalReturnPct ?? src.total_return_pct, 0),
    sharpeRatio: asNum(src.sharpeRatio ?? src.sharpe_ratio, 0),
    maxDrawdownPct: asNum(src.maxDrawdownPct ?? src.max_drawdown_pct, 0),
    profitFactor: asNum(src.profitFactor ?? src.profit_factor, 0),
    winRatePct: asNum(src.winRatePct ?? src.win_rate_pct, 0),
    totalTrades: asNum(src.totalTrades ?? src.total_trades, 0),
  };
}

function normalizeWalkForwardResponse(
  raw: AnyRecord,
  payload: WalkForwardRequestPayload
): WalkForwardSuiteResult {
  const dataSource: "live" | "snapshot" =
    raw.dataSource === "snapshot" ? "snapshot" : "live";

  // Check if already normalized (offline fallback) vs FastAPI nested snake_case
  const matrixRaw = (raw.sensitivity_matrix ?? raw) as AnyRecord;
  const wfRaw = (raw.walk_forward ?? raw) as AnyRecord;
  const plateauRaw = (matrixRaw.plateau_summary ?? raw.plateauSummary ?? {}) as AnyRecord;
  const oosRaw = (raw.oos_summary ?? wfRaw.oos_summary ?? raw.oosSummary ?? {}) as AnyRecord;

  const rawCells = Array.isArray(matrixRaw.cells)
    ? (matrixRaw.cells as AnyRecord[])
    : [];
  const cells = rawCells.map(normalizeSensitivityCell);

  const zigzagPeriods = Array.isArray(matrixRaw.zigzag_periods ?? raw.zigzagPeriods)
    ? ((matrixRaw.zigzag_periods ?? raw.zigzagPeriods) as number[])
    : Array.from(new Set(cells.map((c) => c.zigzagPeriod))).sort((a, b) => a - b);

  const feeBpsGrid = Array.isArray(matrixRaw.fee_bps_grid ?? raw.feeBpsGrid)
    ? ((matrixRaw.fee_bps_grid ?? raw.feeBpsGrid) as number[])
    : Array.from(new Set(cells.map((c) => c.feeBps))).sort((a, b) => a - b);

  const bestCellRaw = (matrixRaw.best_cell ?? raw.bestCell) as AnyRecord | undefined;
  const bestCell = bestCellRaw
    ? normalizeSensitivityCell(bestCellRaw)
    : cells[0] ?? buildDeterministicWalkForward(payload).bestCell;

  const rawByPeriod = Array.isArray(
    plateauRaw.by_zigzag_period ?? plateauRaw.byZigzagPeriod
  )
    ? ((plateauRaw.by_zigzag_period ?? plateauRaw.byZigzagPeriod) as AnyRecord[])
    : [];
  const byZigzagPeriod: WalkForwardPeriodPlateauStat[] = rawByPeriod.map((p) => ({
    zigzagPeriod: asNum(p.zigzagPeriod ?? p.zigzag_period, 10),
    meanReturnPct: asNum(p.meanReturnPct ?? p.mean_return_pct, 0),
    meanSharpeRatio: asNum(p.meanSharpeRatio ?? p.mean_sharpe_ratio, 0),
    meanMaxDrawdownPct: asNum(
      p.meanMaxDrawdownPct ?? p.mean_max_drawdown_pct,
      0
    ),
    meanTrades: asNum(p.meanTrades ?? p.mean_trades, 0),
    positiveFeeCells: asNum(p.positiveFeeCells ?? p.positive_fee_cells, 0),
    totalFeeCells: asNum(p.totalFeeCells ?? p.total_fee_cells, feeBpsGrid.length),
    plateauScore: asNum(p.plateauScore ?? p.plateau_score, 0),
  }));

  const rawFolds = Array.isArray(wfRaw.folds ?? raw.folds)
    ? ((wfRaw.folds ?? raw.folds) as AnyRecord[])
    : [];
  const folds: WalkForwardFold[] = rawFolds.map((f, idx) => {
    const isRangeRaw = (f.isRange ?? f.is_range ?? [0, 0]) as [number, number];
    const oosRangeRaw = (f.oosRange ?? f.oos_range ?? [0, 0]) as [number, number];
    return {
      foldIndex: asNum(f.foldIndex ?? f.fold_index, idx),
      isRange: [Number(isRangeRaw[0] ?? 0), Number(isRangeRaw[1] ?? 0)],
      oosRange: [Number(oosRangeRaw[0] ?? 0), Number(oosRangeRaw[1] ?? 0)],
      isBars: asNum(f.isBars ?? f.is_bars, 0),
      oosBars: asNum(f.oosBars ?? f.oos_bars, 0),
      selectedZigzagPeriod: asNum(
        f.selectedZigzagPeriod ?? f.selected_zigzag_period,
        10
      ),
      isMetrics: normalizeFoldMetrics(
        (f.isMetrics ?? f.is_metrics) as AnyRecord | undefined
      ),
      oosMetrics: normalizeFoldMetrics(
        (f.oosMetrics ?? f.oos_metrics) as AnyRecord | undefined
      ),
    };
  });

  const recommendedZigzagPeriod = asNum(
    raw.recommendedZigzagPeriod ??
      raw.recommended_zigzag_period ??
      matrixRaw.recommended_zigzag_period,
    10
  );

  return {
    symbol: asStr(raw.symbol, payload.symbol).toUpperCase(),
    strategyVersion: normalizeStrategyVersion(
      raw.strategyVersion ?? raw.strategy_version,
      payload.strategy_version
    ),
    mtfEnabled: asBool(raw.mtfEnabled ?? raw.mtf_enabled, payload.mtf_enabled),
    trailingStop: asBool(
      raw.trailingStop ?? raw.trailing_stop ?? raw.trailing_stop_enabled,
      payload.trailing_stop_enabled
    ),
    dataSource,
    recommendedZigzagPeriod,
    stabilityRatio: asNum(raw.stabilityRatio ?? raw.stability_ratio, 1.0),
    zigzagPeriods,
    feeBpsGrid,
    cells,
    bestCell,
    plateauSummary: {
      bestPlateauPeriod: asNum(
        plateauRaw.bestPlateauPeriod ?? plateauRaw.best_plateau_period,
        recommendedZigzagPeriod
      ),
      profitableCells: asNum(
        plateauRaw.profitableCells ?? plateauRaw.profitable_cells,
        cells.filter((c) => c.totalReturnPct > 0).length
      ),
      totalCells: asNum(
        plateauRaw.totalCells ?? plateauRaw.total_cells,
        cells.length
      ),
      profitableCellRatio: asNum(
        plateauRaw.profitableCellRatio ?? plateauRaw.profitable_cell_ratio,
        0
      ),
      byZigzagPeriod,
    },
    folds,
    oosSummary: {
      initialCapital: asNum(
        oosRaw.initialCapital ?? oosRaw.initial_capital,
        10000
      ),
      finalEquity: asNum(oosRaw.finalEquity ?? oosRaw.final_equity, 10000),
      totalReturnPct: asNum(
        oosRaw.totalReturnPct ?? oosRaw.total_return_pct,
        0
      ),
      totalTrades: asNum(oosRaw.totalTrades ?? oosRaw.total_trades, 0),
      winningTrades: asNum(oosRaw.winningTrades ?? oosRaw.winning_trades, 0),
      losingTrades: asNum(oosRaw.losingTrades ?? oosRaw.losing_trades, 0),
      winRatePct: asNum(oosRaw.winRatePct ?? oosRaw.win_rate_pct, 0),
      maxDrawdownPct: asNum(
        oosRaw.maxDrawdownPct ?? oosRaw.max_drawdown_pct,
        0
      ),
      profitFactor: asNum(oosRaw.profitFactor ?? oosRaw.profit_factor, 0),
      sharpeRatio: asNum(oosRaw.sharpeRatio ?? oosRaw.sharpe_ratio, 0),
      totalFees: asNum(oosRaw.totalFees ?? oosRaw.total_fees, 0),
      nFolds: asNum(oosRaw.nFolds ?? oosRaw.n_folds, folds.length),
      foldsPositiveOos: asNum(
        oosRaw.foldsPositiveOos ?? oosRaw.folds_positive_oos,
        folds.filter((f) => f.oosMetrics.totalReturnPct > 0).length
      ),
      selectedZigzagPeriods: Array.isArray(
        oosRaw.selectedZigzagPeriods ?? oosRaw.selected_zigzag_periods
      )
        ? ((oosRaw.selectedZigzagPeriods ??
            oosRaw.selected_zigzag_periods) as number[])
        : folds.map((f) => f.selectedZigzagPeriod),
    },
  };
}

export async function runWalkForwardMatrix(
  payload: WalkForwardRequestPayload
): Promise<WalkForwardSuiteResult> {
  const response = await fetchJson<AnyRecord>(
    "/api/v1/backtest/walk-forward",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        symbol: payload.symbol,
        period: payload.period ?? "15m",
        htf_period: payload.mtf_enabled ? payload.htf_period ?? "1h" : null,
        zigzag_period: payload.zigzag_period ?? 10,
        zigzag_candidates: payload.zigzag_candidates ?? [5, 8, 10, 13, 17, 21],
        fee_bps: payload.fee_bps ?? 5.5,
        slippage_bps: payload.slippage_bps ?? 2.0,
        strategy_version: payload.strategy_version,
        mtf_enabled: payload.mtf_enabled,
        trailing_stop_enabled: payload.trailing_stop_enabled,
        candle_count: payload.candle_count ?? 600,
        n_splits: payload.n_splits ?? 4,
        use_synthetic: payload.use_synthetic ?? true,
      }),
    },
    15000
  );

  if (response) {
    return normalizeWalkForwardResponse(response, payload);
  }
  return buildDeterministicWalkForward(payload);
}

function normalizeOrderStatus(value: unknown): ExecutionOrderStatus {
  const upper = typeof value === "string" ? value.trim().toUpperCase() : "";
  if (upper === "NEW" || upper === "PENDING") return "NEW";
  if (upper === "OPEN" || upper === "SUBMITTED" || upper === "PARTIAL") {
    return "OPEN";
  }
  if (upper === "FILLED" || upper === "CLOSED") return "FILLED";
  if (upper === "CANCELED" || upper === "CANCELLED" || upper === "REJECTED") {
    return "CANCELED";
  }
  return "OPEN";
}

function normalizeExchangeProfile(raw: AnyRecord): ExecutionExchangeProfile {
  return {
    exchange: asStr(raw.exchange, "bybit").toLowerCase(),
    displayName: asStr(raw.displayName ?? raw.display_name, "Bybit"),
    featured: asBool(raw.featured, true),
    swapCcxtId:
      typeof (raw.swapCcxtId ?? raw.swap_ccxt_id) === "string"
        ? String(raw.swapCcxtId ?? raw.swap_ccxt_id)
        : null,
    spotCcxtId:
      typeof (raw.spotCcxtId ?? raw.spot_ccxt_id) === "string"
        ? String(raw.spotCcxtId ?? raw.spot_ccxt_id)
        : null,
    supportsSwap: asBool(raw.supportsSwap ?? raw.supports_swap, true),
    supportsSpot: asBool(raw.supportsSpot ?? raw.supports_spot, true),
    requiresPassword: asBool(raw.requiresPassword ?? raw.requires_password, false),
    credentialsConfigured: asBool(
      raw.credentialsConfigured ?? raw.credentials_configured,
      false
    ),
    sandboxConfigured: asBool(
      raw.sandboxConfigured ?? raw.sandbox_configured,
      false
    ),
    defaultQuote: asStr(raw.defaultQuote ?? raw.default_quote, "USDT"),
  };
}

function normalizeExecutionOrder(raw: AnyRecord): ExecutionOrder {
  const direction = normalizeDirection(raw.direction, "LONG");
  const marketRaw = String(raw.marketType ?? raw.market_type ?? "swap").toLowerCase();
  const marketType: ExecutionMarketType = marketRaw === "spot" ? "spot" : "swap";
  const modeRaw = String(raw.mode ?? "paper").toLowerCase();
  const mode: ExecutionMode = modeRaw === "live" ? "live" : "paper";
  const sideRaw = String(raw.side ?? (direction === "LONG" ? "buy" : "sell")).toLowerCase();
  const side: "buy" | "sell" = sideRaw === "sell" ? "sell" : "buy";
  const orderTypeRaw = String(raw.orderType ?? raw.order_type ?? "market").toLowerCase();
  const orderType: "market" | "limit" = orderTypeRaw === "limit" ? "limit" : "market";

  const entryRaw = raw.entryPrice ?? raw.entry_price;
  const execRaw = raw.executedPrice ?? raw.executed_price;
  const notionalRaw = raw.notionalUsd ?? raw.notional_usd;
  const slRaw = raw.stopLoss ?? raw.stop_loss;
  const tpRaw = raw.takeProfit ?? raw.take_profit;
  const levRaw = raw.leverage;

  return {
    clientOrderId: asStr(raw.clientOrderId ?? raw.client_order_id, `bsb-${Date.now()}`),
    exchangeOrderId:
      typeof (raw.exchangeOrderId ?? raw.exchange_order_id) === "string"
        ? String(raw.exchangeOrderId ?? raw.exchange_order_id)
        : null,
    exchange: asStr(raw.exchange, "bybit").toLowerCase(),
    ccxtExchangeId: asStr(raw.ccxtExchangeId ?? raw.ccxt_exchange_id, "bybit"),
    marketType,
    mode,
    symbol: asStr(raw.symbol, "BTCUSDT").toUpperCase(),
    ccxtSymbol: asStr(raw.ccxtSymbol ?? raw.ccxt_symbol, "BTC/USDT:USDT"),
    direction,
    side,
    orderType,
    status: normalizeOrderStatus(raw.status),
    quantity: asNum(raw.quantity, 0),
    entryPrice: entryRaw != null ? asNum(entryRaw, 0) : null,
    executedPrice: execRaw != null ? asNum(execRaw, 0) : null,
    notionalUsd: notionalRaw != null ? asNum(notionalRaw, 0) : null,
    stopLoss: slRaw != null ? asNum(slRaw, 0) : null,
    takeProfit: tpRaw != null ? asNum(tpRaw, 0) : null,
    leverage: levRaw != null ? asNum(levRaw, 1) : null,
    slOrderId:
      typeof (raw.slOrderId ?? raw.sl_order_id) === "string"
        ? String(raw.slOrderId ?? raw.sl_order_id)
        : null,
    tpOrderId:
      typeof (raw.tpOrderId ?? raw.tp_order_id) === "string"
        ? String(raw.tpOrderId ?? raw.tp_order_id)
        : null,
    idempotentReplay: asBool(raw.idempotentReplay ?? raw.idempotent_replay, false),
    message: typeof raw.message === "string" ? raw.message : null,
    createdAt: asStr(raw.createdAt ?? raw.created_at, new Date().toISOString()),
  };
}

function normalizeExecutionPosition(raw: AnyRecord): ExecutionPosition {
  const direction = normalizeDirection(raw.direction, "LONG");
  const marketRaw = String(raw.marketType ?? raw.market_type ?? "swap").toLowerCase();
  const marketType: ExecutionMarketType = marketRaw === "spot" ? "spot" : "swap";
  const modeRaw = String(raw.mode ?? "paper").toLowerCase();
  const mode: ExecutionMode = modeRaw === "live" ? "live" : "paper";
  const slRaw = raw.stopLoss ?? raw.stop_loss;
  const tpRaw = raw.takeProfit ?? raw.take_profit;
  const levRaw = raw.leverage;

  return {
    positionKey: asStr(
      raw.positionKey ?? raw.position_key,
      `${mode}:${asStr(raw.exchange, "bybit")}:${marketType}:${asStr(raw.symbol, "BTCUSDT")}:${direction}`
    ),
    exchange: asStr(raw.exchange, "bybit").toLowerCase(),
    ccxtExchangeId: asStr(raw.ccxtExchangeId ?? raw.ccxt_exchange_id, "bybit"),
    marketType,
    mode,
    symbol: asStr(raw.symbol, "BTCUSDT").toUpperCase(),
    ccxtSymbol: asStr(raw.ccxtSymbol ?? raw.ccxt_symbol, "BTC/USDT:USDT"),
    direction,
    status: raw.status === "CLOSED" ? "CLOSED" : "OPEN",
    quantity: asNum(raw.quantity, 0),
    entryPrice: asNum(raw.entryPrice ?? raw.entry_price, 0),
    notionalUsd: asNum(raw.notionalUsd ?? raw.notional_usd, 0),
    unrealizedPnlUsd: asNum(raw.unrealizedPnlUsd ?? raw.unrealized_pnl_usd, 0),
    stopLoss: slRaw != null ? asNum(slRaw, 0) : null,
    takeProfit: tpRaw != null ? asNum(tpRaw, 0) : null,
    leverage: levRaw != null ? asNum(levRaw, 1) : null,
    clientOrderId:
      typeof (raw.clientOrderId ?? raw.client_order_id) === "string"
        ? String(raw.clientOrderId ?? raw.client_order_id)
        : null,
    openedAt: asStr(
      raw.openedAt ?? raw.opened_at ?? raw.created_at,
      new Date().toISOString()
    ),
  };
}

export async function fetchExecutionSnapshot(): Promise<ExecutionStatus> {
  const response = await fetchJson<AnyRecord>("/api/v1/execution/status");
  const fallback = INITIAL_EXECUTION_STATUS;
  if (!response) {
    return fallback;
  }

  const dataSource: "live" | "snapshot" =
    response.dataSource === "snapshot" ? "snapshot" : "live";
  const modeRaw = String(
    response.executionMode ?? response.execution_mode ?? fallback.executionMode
  ).toLowerCase();
  const executionMode: ExecutionMode = modeRaw === "live" ? "live" : "paper";
  const marketRaw = String(
    response.defaultMarketType ??
      response.default_market_type ??
      fallback.defaultMarketType
  ).toLowerCase();
  const defaultMarketType: ExecutionMarketType =
    marketRaw === "spot" ? "spot" : "swap";

  const rawFeatured = Array.isArray(
    response.featuredExchanges ?? response.featured_exchanges
  )
    ? ((response.featuredExchanges ?? response.featured_exchanges) as AnyRecord[])
    : null;
  const featuredExchanges =
    rawFeatured && rawFeatured.length > 0
      ? rawFeatured.map(normalizeExchangeProfile)
      : fallback.featuredExchanges;

  const rawPositions = Array.isArray(
    response.openPositions ?? response.open_positions
  )
    ? ((response.openPositions ?? response.open_positions) as AnyRecord[])
    : null;
  const openPositions = rawPositions
    ? rawPositions.map(normalizeExecutionPosition)
    : fallback.openPositions;

  const rawOrders = Array.isArray(
    response.recentOrders ?? response.recent_orders
  )
    ? ((response.recentOrders ?? response.recent_orders) as AnyRecord[])
    : null;
  const recentOrders = rawOrders
    ? rawOrders.map(normalizeExecutionOrder)
    : fallback.recentOrders;

  return {
    dataSource,
    executionMode,
    liveTradingConfirmed: asBool(
      response.liveTradingConfirmed ?? response.live_trading_confirmed,
      fallback.liveTradingConfirmed
    ),
    defaultExchange: asStr(
      response.defaultExchange ?? response.default_exchange,
      fallback.defaultExchange
    ).toLowerCase(),
    defaultMarketType,
    openPositionsCount: asNum(
      response.openPositionsCount ?? response.open_positions_count,
      openPositions.length
    ),
    dailyRealizedPnlUsd: asNum(
      response.dailyRealizedPnlUsd ?? response.daily_realized_pnl_usd,
      fallback.dailyRealizedPnlUsd
    ),
    maxOpenPositions: asNum(
      response.maxOpenPositions ?? response.max_open_positions,
      fallback.maxOpenPositions
    ),
    maxNotionalUsd: asNum(
      response.maxNotionalUsd ?? response.max_notional_usd,
      fallback.maxNotionalUsd
    ),
    maxRiskPerTradePct: asNum(
      response.maxRiskPerTradePct ?? response.max_risk_per_trade_pct,
      fallback.maxRiskPerTradePct
    ),
    maxDailyLossUsd: asNum(
      response.maxDailyLossUsd ?? response.max_daily_loss_usd,
      fallback.maxDailyLossUsd
    ),
    circuitBreakerTripped: asBool(
      response.circuitBreakerTripped ?? response.circuit_breaker_tripped,
      fallback.circuitBreakerTripped
    ),
    totalCcxtExchanges: asNum(
      response.totalCcxtExchanges ?? response.supported_ccxt_exchanges_count,
      fallback.totalCcxtExchanges
    ),
    featuredExchanges,
    openPositions,
    recentOrders,
  };
}

export async function submitExecutionOrder(
  payload: ExecutionOrderRequestPayload
): Promise<ExecutionOrder> {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 6000);
    const response = await fetch(`${API_BASE}/api/v1/execution/orders`, {
      method: "POST",
      headers: buildHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
      signal: controller.signal,
      cache: "no-store",
    });
    clearTimeout(timer);

    if (response.ok) {
      const data = (await response.json()) as AnyRecord;
      return normalizeExecutionOrder(data);
    }

    if (response.status >= 400 && response.status < 500) {
      const errBody = (await response.json().catch(() => null)) as AnyRecord | null;
      const detail =
        (errBody && (errBody.detail || errBody.error || errBody.message)) ||
        `Order rejected (HTTP ${response.status})`;
      throw new Error(String(detail));
    }
  } catch (err) {
    if (err instanceof Error && !err.name.includes("Abort")) {
      // Re-throw explicit 4xx validation/risk rejections
      if (
        err.message.includes("rejected") ||
        err.message.includes("exceeds") ||
        err.message.includes("blocked") ||
        err.message.includes("must be") ||
        err.message.includes("Maximum")
      ) {
        throw err;
      }
    }
  }

  return buildDeterministicExecutionOrder(payload);
}

export async function cancelExecutionOrder(
  clientOrderId: string
): Promise<ExecutionOrder> {
  const response = await fetchJson<AnyRecord>(
    `/api/v1/execution/orders/${encodeURIComponent(clientOrderId)}/cancel`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    }
  );

  if (response) {
    return normalizeExecutionOrder(response);
  }
  return cancelOfflineExecutionOrder(clientOrderId);
}

export async function flattenExecutionPositions(
  payload: FlattenPositionsRequestPayload = {}
): Promise<{
  closedCount: number;
  closedPositions: ExecutionPosition[];
  dataSource: "live" | "snapshot";
}> {
  const response = await fetchJson<AnyRecord>("/api/v1/execution/flatten", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (response) {
    const rawClosed = Array.isArray(
      response.closedPositions ?? response.closed_positions ?? response.closed
    )
      ? ((response.closedPositions ??
          response.closed_positions ??
          response.closed) as AnyRecord[])
      : [];
    const closedPositions = rawClosed.map(normalizeExecutionPosition);
    return {
      closedCount: asNum(
        response.closedCount ?? response.closed_count,
        closedPositions.length
      ),
      closedPositions,
      dataSource: response.dataSource === "snapshot" ? "snapshot" : "live",
    };
  }

  const closedPositions = flattenOfflineExecutionPositions(payload);
  return {
    closedCount: closedPositions.length,
    closedPositions,
    dataSource: "snapshot",
  };
}

function normalizePrivateStreamStatus(raw: AnyRecord | null): PrivateStreamStatus {
  const fallback = INITIAL_PRIVATE_STREAM_STATUS;
  if (!raw) return fallback;

  let state: PrivateStreamStatus["state"] = fallback.state;
  if (
    raw.state === "CONNECTED" ||
    raw.state === "RECONNECTING" ||
    raw.state === "DISCONNECTED"
  ) {
    state = raw.state;
  } else if (typeof raw.connected === "boolean") {
    state = raw.connected ? "CONNECTED" : "DISCONNECTED";
  }

  const topics = Array.isArray(raw.subscribedTopics ?? raw.topics)
    ? ((raw.subscribedTopics ?? raw.topics) as string[])
    : fallback.subscribedTopics;

  return {
    dataSource: raw.dataSource === "snapshot" ? "snapshot" : "live",
    connected: asBool(raw.connected, fallback.connected),
    authenticated: asBool(raw.authenticated, fallback.authenticated),
    credentialsConfigured: asBool(
      raw.credentialsConfigured ?? raw.credentials_configured,
      fallback.credentialsConfigured
    ),
    testnet: asBool(raw.testnet, fallback.testnet),
    state,
    endpoint: asStr(raw.endpoint ?? raw.ws_url, fallback.endpoint),
    protocol: asStr(raw.protocol, fallback.protocol),
    subscribedTopics: topics,
    heartbeatIntervalSec: asNum(
      raw.heartbeatIntervalSec ?? raw.heartbeat_interval_sec,
      fallback.heartbeatIntervalSec
    ),
    lastPongAgoSec: asNum(
      raw.lastPongAgoSec ?? raw.last_pong_ago_sec,
      fallback.lastPongAgoSec
    ),
    pongRttMs: asNum(raw.pongRttMs ?? raw.pong_rtt_ms, fallback.pongRttMs),
    reconnects: asNum(raw.reconnects, fallback.reconnects),
    messagesReceived: asNum(
      raw.messagesReceived ?? raw.messages_received,
      fallback.messagesReceived
    ),
    eventsPublished: asNum(
      raw.eventsPublished ?? raw.events_published,
      fallback.eventsPublished
    ),
    fillsReceived: asNum(
      raw.fillsReceived ?? raw.fills_received,
      fallback.fillsReceived
    ),
    stopsTriggered: asNum(
      raw.stopsTriggered ?? raw.stops_triggered,
      fallback.stopsTriggered
    ),
    updatesReceived: asNum(
      raw.updatesReceived ?? raw.updates_received,
      fallback.updatesReceived
    ),
    dedupDropped: asNum(
      raw.dedupDropped ?? raw.dedup_dropped,
      fallback.dedupDropped
    ),
    ordersMatched: asNum(
      raw.ordersMatched ?? raw.orders_matched,
      fallback.ordersMatched
    ),
    lastMessageAt:
      typeof (raw.lastMessageAt ?? raw.last_message_at) === "string"
        ? String(raw.lastMessageAt ?? raw.last_message_at)
        : null,
    lastError:
      typeof (raw.lastError ?? raw.last_error) === "string"
        ? String(raw.lastError ?? raw.last_error)
        : null,
  };
}

export async function fetchPrivateStreamStatus(): Promise<PrivateStreamStatus> {
  const response = await fetchJson<AnyRecord>("/api/v1/execution/private-stream");
  return normalizePrivateStreamStatus(response);
}

export async function controlPrivateStream(
  action: "start" | "stop" | "status"
): Promise<PrivateStreamStatus> {
  const response = await fetchJson<AnyRecord>(
    `/api/v1/execution/private-stream/${encodeURIComponent(action)}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    }
  );
  return normalizePrivateStreamStatus(response);
}

function normalizeReconciliationStatus(raw: AnyRecord | null): ReconciliationStatus {
  const fallback = getOfflineReconciliationStatus();
  if (!raw) return fallback;
  const totals =
    raw.totals && typeof raw.totals === "object"
      ? (raw.totals as AnyRecord)
      : raw.counts && typeof raw.counts === "object"
      ? (raw.counts as AnyRecord)
      : raw;
  return {
    dataSource: raw.dataSource === "snapshot" ? "snapshot" : "live",
    status: asStr(raw.status, "ok"),
    running: asBool(raw.running, fallback.running),
    intervalSeconds: asNum(
      raw.intervalSeconds ?? raw.interval_seconds,
      fallback.intervalSeconds
    ),
    lastRunAt:
      typeof (raw.lastRunAt ?? raw.last_run_at ?? raw.checked_at) === "string"
        ? String(raw.lastRunAt ?? raw.last_run_at ?? raw.checked_at)
        : fallback.lastRunAt,
    totalRuns: asNum(
      raw.totalRuns ?? raw.total_runs ?? raw.runs_total,
      fallback.totalRuns
    ),
    matched: asNum(
      raw.matched ?? totals.matched ?? totals.MATCHED,
      fallback.matched
    ),
    externalFills: asNum(
      raw.externalFills ??
        raw.external_fills ??
        totals.external_fills ??
        totals.EXTERNAL_FILL,
      fallback.externalFills
    ),
    orphanCanceled: asNum(
      raw.orphanCanceled ??
        raw.orphan_canceled ??
        totals.orphan_canceled ??
        totals.ORPHAN_CANCELED,
      fallback.orphanCanceled
    ),
    driftHealed: asNum(
      raw.driftHealed ??
        raw.drift_healed ??
        totals.drift_healed ??
        totals.DRIFT_HEALED,
      fallback.driftHealed
    ),
    lastError:
      typeof (raw.lastError ?? raw.last_error) === "string"
        ? String(raw.lastError ?? raw.last_error)
        : null,
  };
}

export async function fetchReconciliationStatus(): Promise<ReconciliationStatus> {
  const response = await fetchJson<AnyRecord>("/api/v1/execution/reconcile/status");
  if (!response) return getOfflineReconciliationStatus();
  return normalizeReconciliationStatus(response);
}

export async function triggerExecutionReconcile(): Promise<ReconciliationStatus> {
  const response = await fetchJson<AnyRecord>(
    "/api/v1/execution/reconcile",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    },
    6000
  );
  if (!response) return runOfflineReconciliation();
  return normalizeReconciliationStatus(response);
}

function normalizeV3Profile(raw: AnyRecord): V3SymbolProfile {
  return {
    symbol: asStr(raw.symbol, "BTCUSDT").toUpperCase(),
    chandelierAtrMult: asNum(
      raw.chandelierAtrMult ?? raw.chandelier_atr_mult,
      3.0
    ),
    breakevenR: asNum(raw.breakevenR ?? raw.breakeven_r, 1.25),
    trailingEntryOffsetPct: asNum(
      raw.trailingEntryOffsetPct ?? raw.trailing_entry_offset_pct,
      0.003
    ),
    source: asStr(raw.source, "default"),
  };
}

export async function fetchV3SymbolProfiles(): Promise<V3SymbolProfile[]> {
  const response = await fetchJson<AnyRecord>("/api/v1/strategy/v3-profiles");
  if (!response) {
    return getOfflineV3Profiles();
  }
  const rawList = Array.isArray(response.profiles)
    ? (response.profiles as AnyRecord[])
    : Array.isArray(response)
    ? (response as unknown as AnyRecord[])
    : null;
  if (!rawList || rawList.length === 0) {
    return getOfflineV3Profiles();
  }
  return rawList
    .map(normalizeV3Profile)
    .filter((profile) => profile.symbol !== "DEFAULT");
}

export async function updateV3SymbolProfile(
  symbol: string,
  patch: Partial<V3SymbolProfile>
): Promise<V3SymbolProfile> {
  const snakePayload: Record<string, unknown> = {};
  if (patch.breakevenR !== undefined) snakePayload.breakeven_r = patch.breakevenR;
  if (patch.chandelierAtrMult !== undefined) {
    snakePayload.chandelier_atr_mult = patch.chandelierAtrMult;
  }
  if (patch.trailingEntryOffsetPct !== undefined) {
    snakePayload.trailing_entry_offset_pct = patch.trailingEntryOffsetPct;
  }

  const response = await fetchJson<AnyRecord>(
    `/api/v1/strategy/v3-profiles/${encodeURIComponent(symbol.trim().toUpperCase())}`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(snakePayload),
    }
  );
  if (response && response.profile && typeof response.profile === "object") {
    return normalizeV3Profile(response.profile as AnyRecord);
  }
  if (response && typeof response.symbol === "string") {
    return normalizeV3Profile(response);
  }
  return updateOfflineV3Profile(symbol, patch);
}
