import type {
  BacktestEquityPoint,
  BacktestRequestPayload,
  BacktestSummary,
  BacktestTradeRecord,
  ControlPlaneSnapshot,
  EvaluateSignalRequestPayload,
  ExecutionExchangeProfile,
  ExecutionMarketType,
  ExecutionOrder,
  ExecutionOrderRequestPayload,
  ExecutionPosition,
  ExecutionStatus,
  ExecutionStreamEvent,
  FlattenPositionsRequestPayload,
  GeminiConfluenceAssessment,
  InspectorSnapshot,
  PrivateStreamStatus,
  ReconciliationStatus,
  ScannerSignal,
  StrategyVersion,
  SymbolTicker,
  V3SymbolProfile,
  WalkForwardFold,
  WalkForwardPeriodPlateauStat,
  WalkForwardRequestPayload,
  WalkForwardSensitivityCell,
  WalkForwardSuiteResult,
} from "./types";

export const SUPPORTED_SYMBOLS: SymbolTicker[] = [
  "BTCUSDT",
  "ETHUSDT",
  "SOLUSDT",
];

export const INITIAL_SIGNALS: ScannerSignal[] = [
  {
    id: "sig-btc-01",
    time: "14:32:18",
    symbol: "BTCUSDT",
    period: "15m",
    direction: "LONG",
    pattern: "HH-LH-HH",
    price: 96420.5,
    stopLoss: 94810.0,
    takeProfit: 99380.0,
    rrRatio: 1.84,
    volume24h: 4_820_000_000,
    chainValidated: true,
    confluenceScore: 91,
    fibLevels: {
      "0.0": 97120.0,
      "0.382": 96385.4,
      "0.500": 96158.5,
      "0.618": 95931.6,
      "0.786": 95608.5,
      "1.000": 95197.0,
      "1.272": 94674.0,
    },
  },
  {
    id: "sig-eth-02",
    time: "14:28:04",
    symbol: "ETHUSDT",
    period: "15m",
    direction: "SHORT",
    pattern: "LL-LH-LL",
    price: 3418.2,
    stopLoss: 3492.8,
    takeProfit: 3272.5,
    rrRatio: 1.95,
    volume24h: 2_310_000_000,
    chainValidated: true,
    confluenceScore: 87,
    fibLevels: {
      "0.0": 3384.0,
      "0.382": 3421.4,
      "0.500": 3433.0,
      "0.618": 3444.6,
      "0.786": 3461.1,
      "1.000": 3482.0,
      "1.272": 3508.7,
    },
  },
  {
    id: "sig-sol-03",
    time: "14:19:45",
    symbol: "SOLUSDT",
    period: "1h",
    direction: "LONG",
    pattern: "HH-LH-HH",
    price: 214.85,
    stopLoss: 205.6,
    takeProfit: 233.4,
    rrRatio: 2.01,
    volume24h: 1_190_000_000,
    chainValidated: true,
    confluenceScore: 89,
    fibLevels: {
      "0.0": 218.9,
      "0.382": 214.42,
      "0.500": 213.04,
      "0.618": 211.65,
      "0.786": 209.68,
      "1.000": 207.18,
      "1.272": 203.99,
    },
  },
  {
    id: "sig-avax-04",
    time: "14:11:09",
    symbol: "AVAXUSDT",
    period: "15m",
    direction: "LONG",
    pattern: "HH-LH-HH",
    price: 42.64,
    stopLoss: 41.05,
    takeProfit: 45.7,
    rrRatio: 1.92,
    volume24h: 412_000_000,
    chainValidated: true,
    confluenceScore: 84,
    fibLevels: {
      "0.0": 43.4,
      "0.382": 42.59,
      "0.500": 42.34,
      "0.618": 42.09,
      "0.786": 41.74,
      "1.000": 41.28,
      "1.272": 40.7,
    },
  },
  {
    id: "sig-link-05",
    time: "13:57:52",
    symbol: "LINKUSDT",
    period: "1h",
    direction: "SHORT",
    pattern: "LL-LH-LL",
    price: 21.84,
    stopLoss: 22.61,
    takeProfit: 20.48,
    rrRatio: 1.77,
    volume24h: 325_000_000,
    chainValidated: true,
    confluenceScore: 82,
    fibLevels: {
      "0.0": 21.4,
      "0.382": 21.81,
      "0.500": 21.94,
      "0.618": 22.07,
      "0.786": 22.25,
      "1.000": 22.48,
      "1.272": 22.77,
    },
  },
  {
    id: "sig-sui-06",
    time: "13:44:12",
    symbol: "SUIUSDT",
    period: "15m",
    direction: "LONG",
    pattern: "HH-LH-HH",
    price: 3.924,
    stopLoss: 3.745,
    takeProfit: 4.245,
    rrRatio: 1.79,
    volume24h: 518_000_000,
    chainValidated: false,
    confluenceScore: 71,
    fibLevels: {
      "0.0": 4.02,
      "0.382": 3.928,
      "0.500": 3.9,
      "0.618": 3.871,
      "0.786": 3.831,
      "1.000": 3.779,
      "1.272": 3.713,
    },
  },
  {
    id: "sig-doge-07",
    time: "13:26:39",
    symbol: "DOGEUSDT",
    period: "15m",
    direction: "SHORT",
    pattern: "LL-LH-LL",
    price: 0.3682,
    stopLoss: 0.3814,
    takeProfit: 0.3452,
    rrRatio: 1.74,
    volume24h: 890_000_000,
    chainValidated: true,
    confluenceScore: 80,
    fibLevels: {
      "0.0": 0.3612,
      "0.382": 0.3676,
      "0.500": 0.3696,
      "0.618": 0.3716,
      "0.786": 0.3744,
      "1.000": 0.378,
      "1.272": 0.3826,
    },
  },
];

export const GEMINI_CONFLUENCE_BY_SYMBOL: Record<
  SymbolTicker,
  GeminiConfluenceAssessment
> = {
  BTCUSDT: {
    symbol: "BTCUSDT",
    model: "gemini-3.8-flash",
    evaluatedAt: "14:32:19 UTC",
    direction: "LONG",
    pattern: "HH-LH-HH",
    confidence: 91,
    structuralVerdict: "CONFIRMED",
    mode: "deterministic_fallback",
    dataSource: "snapshot",
    mtfAligned: true,
    htfPeriod: "1h",
    chainSteps: [
      {
        step: "Step 1",
        mustTouch: "0.382",
        mustNotTouch: "0.01",
        passed: true,
        note: "Pullback tagged $96,385.40 without invalidating swing B.",
      },
      {
        step: "Step 2",
        mustTouch: "0.500",
        mustNotTouch: "0.236",
        passed: true,
        note: "Mid-range acceptance held cleanly above 0.236.",
      },
      {
        step: "Step 3",
        mustTouch: "0.618",
        mustNotTouch: "0.382",
        passed: true,
        note: "Golden pocket bid absorbed sell pressure at $95,931.60.",
      },
      {
        step: "Step 4",
        mustTouch: "0.786",
        mustNotTouch: "0.618",
        passed: true,
        note: "Deep wick respected $95,608.50 before expansion.",
      },
      {
        step: "Step 5",
        mustTouch: "1.000",
        mustNotTouch: null,
        passed: true,
        note: "X-point origin verified at $95,197.00 with 2.02% swing depth.",
      },
    ],
    summary:
      "Sequential 5-step AxB Fibonacci chain completed without overlap. Linear perpetual turnover ($4.82B/24h) confirms institutional participation above the 0.382 reclaim.",
    riskNote:
      "Invalidation hard-pinned below Fib 1.272 ($94,674.00); confirmation lag locked at zigzag_period=10 closed bars.",
  },
  ETHUSDT: {
    symbol: "ETHUSDT",
    model: "gemini-3.8-flash",
    evaluatedAt: "14:28:06 UTC",
    direction: "SHORT",
    pattern: "LL-LH-LL",
    confidence: 87,
    structuralVerdict: "CONFIRMED",
    mode: "deterministic_fallback",
    dataSource: "snapshot",
    mtfAligned: true,
    htfPeriod: "1h",
    chainSteps: [
      {
        step: "Step 1",
        mustTouch: "0.382",
        mustNotTouch: "0.01",
        passed: true,
        note: "Relief bounce rejected at $3,421.40 away from LL origin.",
      },
      {
        step: "Step 2",
        mustTouch: "0.500",
        mustNotTouch: "0.236",
        passed: true,
        note: "Lower-high rotation capped cleanly at equilibrium.",
      },
      {
        step: "Step 3",
        mustTouch: "0.618",
        mustNotTouch: "0.382",
        passed: true,
        note: "Supply absorption recorded at $3,444.60.",
      },
      {
        step: "Step 4",
        mustTouch: "0.786",
        mustNotTouch: "0.618",
        passed: true,
        note: "Retrace exhaust wick stopped shy of prior LH.",
      },
      {
        step: "Step 5",
        mustTouch: "1.000",
        mustNotTouch: null,
        passed: true,
        note: "X-point swing high verified at $3,482.00 (2.90% span).",
      },
    ],
    summary:
      "Bearish LL-LH-LL distribution structure intact on 15m linear perpetuals. Sequential retest respects every non-overlapping Fibonacci band.",
    riskNote:
      "Watch BTCUSDT 15m correlation; squeeze risk triggers if 15m candle closes above $3,492.80.",
  },
  SOLUSDT: {
    symbol: "SOLUSDT",
    model: "gemini-3.8-flash",
    evaluatedAt: "14:19:47 UTC",
    direction: "LONG",
    pattern: "HH-LH-HH",
    confidence: 89,
    structuralVerdict: "CONFIRMED",
    mode: "deterministic_fallback",
    dataSource: "snapshot",
    mtfAligned: true,
    htfPeriod: "1h",
    chainSteps: [
      {
        step: "Step 1",
        mustTouch: "0.382",
        mustNotTouch: "0.01",
        passed: true,
        note: "Clean reclaim of $214.42 on elevated 1h spot-perp basis.",
      },
      {
        step: "Step 2",
        mustTouch: "0.500",
        mustNotTouch: "0.236",
        passed: true,
        note: "Equilibrium support held across 3 consecutive bars.",
      },
      {
        step: "Step 3",
        mustTouch: "0.618",
        mustNotTouch: "0.382",
        passed: true,
        note: "Bid stack filled at $211.65 without upper band re-touch.",
      },
      {
        step: "Step 4",
        mustTouch: "0.786",
        mustNotTouch: "0.618",
        passed: true,
        note: "Higher-low base confirmed at $209.68.",
      },
      {
        step: "Step 5",
        mustTouch: "1.000",
        mustNotTouch: null,
        passed: true,
        note: "Origin X anchored at $207.18 (5.66% impulse leg).",
      },
    ],
    summary:
      "1h HH-LH-HH continuation leg exhibits 2.01 R:R toward upper liquidity band. Chain validation passed all 5 sequential steps.",
    riskNote:
      "Keep position sizing bounded by Fib 1.272 stop at $203.99 (-4.25% from mark).",
  },
};

export const INSPECTOR_SNAPSHOTS: Record<SymbolTicker, InspectorSnapshot> = {
  BTCUSDT: {
    symbol: "BTCUSDT",
    timeframe: "15m",
    direction: "LONG",
    pattern: "HH-LH-HH",
    markPrice: 96420.5,
    anchorA: 96740.0,
    anchorX: 95197.0,
    anchorB: 97120.0,
    zigzagPeriod: 10,
    fibLevels: INITIAL_SIGNALS[0].fibLevels,
    series: [
      { bar: 1, time: "10:00", close: 95680, high: 95820, low: 95490, zigzagPrice: null, zigzagLabel: null },
      { bar: 2, time: "10:15", close: 96140, high: 96280, low: 95640, zigzagPrice: null, zigzagLabel: null },
      { bar: 3, time: "10:30", close: 96620, high: 96740, low: 96080, zigzagPrice: 96740, zigzagLabel: "HH" },
      { bar: 4, time: "10:45", close: 96290, high: 96580, low: 96120, zigzagPrice: null, zigzagLabel: null },
      { bar: 5, time: "11:00", close: 95890, high: 96210, low: 95710, zigzagPrice: null, zigzagLabel: null },
      { bar: 6, time: "11:15", close: 95480, high: 95860, low: 95320, zigzagPrice: null, zigzagLabel: null },
      { bar: 7, time: "11:30", close: 95310, high: 95540, low: 95197, zigzagPrice: 95197, zigzagLabel: "LH" },
      { bar: 8, time: "11:45", close: 95640, high: 95790, low: 95280, zigzagPrice: null, zigzagLabel: null },
      { bar: 9, time: "12:00", close: 95980, high: 96110, low: 95590, zigzagPrice: null, zigzagLabel: null },
      { bar: 10, time: "12:15", close: 96210, high: 96390, low: 95880, zigzagPrice: null, zigzagLabel: null },
      { bar: 11, time: "12:30", close: 96680, high: 96840, low: 96190, zigzagPrice: null, zigzagLabel: null },
      { bar: 12, time: "12:45", close: 96990, high: 97120, low: 96640, zigzagPrice: 97120, zigzagLabel: "HH" },
      { bar: 13, time: "13:00", close: 96780, high: 97050, low: 96580, zigzagPrice: null, zigzagLabel: null },
      { bar: 14, time: "13:15", close: 96440, high: 96740, low: 96320, zigzagPrice: null, zigzagLabel: null },
      { bar: 15, time: "13:30", close: 96150, high: 96410, low: 95940, zigzagPrice: null, zigzagLabel: null },
      { bar: 16, time: "13:45", close: 95910, high: 96180, low: 95780, zigzagPrice: null, zigzagLabel: null },
      { bar: 17, time: "14:00", close: 96080, high: 96240, low: 95610, zigzagPrice: null, zigzagLabel: null },
      { bar: 18, time: "14:15", close: 96290, high: 96410, low: 95990, zigzagPrice: null, zigzagLabel: null },
      { bar: 19, time: "14:30", close: 96420.5, high: 96520, low: 96240, zigzagPrice: null, zigzagLabel: null },
    ],
  },
  ETHUSDT: {
    symbol: "ETHUSDT",
    timeframe: "15m",
    direction: "SHORT",
    pattern: "LL-LH-LL",
    markPrice: 3418.2,
    anchorA: 3402.0,
    anchorX: 3482.0,
    anchorB: 3384.0,
    zigzagPeriod: 10,
    fibLevels: INITIAL_SIGNALS[1].fibLevels,
    series: [
      { bar: 1, time: "10:00", close: 3448, high: 3456, low: 3432, zigzagPrice: null, zigzagLabel: null },
      { bar: 2, time: "10:15", close: 3421, high: 3442, low: 3410, zigzagPrice: null, zigzagLabel: null },
      { bar: 3, time: "10:30", close: 3406, high: 3425, low: 3402, zigzagPrice: 3402, zigzagLabel: "LL" },
      { bar: 4, time: "10:45", close: 3428, high: 3436, low: 3408, zigzagPrice: null, zigzagLabel: null },
      { bar: 5, time: "11:00", close: 3452, high: 3461, low: 3424, zigzagPrice: null, zigzagLabel: null },
      { bar: 6, time: "11:15", close: 3474, high: 3482, low: 3449, zigzagPrice: 3482, zigzagLabel: "LH" },
      { bar: 7, time: "11:30", close: 3460, high: 3478, low: 3451, zigzagPrice: null, zigzagLabel: null },
      { bar: 8, time: "11:45", close: 3439, high: 3462, low: 3432, zigzagPrice: null, zigzagLabel: null },
      { bar: 9, time: "12:00", close: 3416, high: 3440, low: 3409, zigzagPrice: null, zigzagLabel: null },
      { bar: 10, time: "12:15", close: 3392, high: 3418, low: 3384, zigzagPrice: 3384, zigzagLabel: "LL" },
      { bar: 11, time: "12:30", close: 3404, high: 3412, low: 3389, zigzagPrice: null, zigzagLabel: null },
      { bar: 12, time: "12:45", close: 3422, high: 3429, low: 3399, zigzagPrice: null, zigzagLabel: null },
      { bar: 13, time: "13:00", close: 3441, high: 3448, low: 3418, zigzagPrice: null, zigzagLabel: null },
      { bar: 14, time: "13:15", close: 3455, high: 3462, low: 3436, zigzagPrice: null, zigzagLabel: null },
      { bar: 15, time: "13:30", close: 3438, high: 3458, low: 3431, zigzagPrice: null, zigzagLabel: null },
      { bar: 16, time: "13:45", close: 3429, high: 3442, low: 3420, zigzagPrice: null, zigzagLabel: null },
      { bar: 17, time: "14:00", close: 3424, high: 3435, low: 3414, zigzagPrice: null, zigzagLabel: null },
      { bar: 18, time: "14:15", close: 3419, high: 3428, low: 3412, zigzagPrice: null, zigzagLabel: null },
      { bar: 19, time: "14:30", close: 3418.2, high: 3425, low: 3410, zigzagPrice: null, zigzagLabel: null },
    ],
  },
  SOLUSDT: {
    symbol: "SOLUSDT",
    timeframe: "1h",
    direction: "LONG",
    pattern: "HH-LH-HH",
    markPrice: 214.85,
    anchorA: 215.4,
    anchorX: 207.18,
    anchorB: 218.9,
    zigzagPeriod: 10,
    fibLevels: INITIAL_SIGNALS[2].fibLevels,
    series: [
      { bar: 1, time: "01:00", close: 210.4, high: 211.2, low: 209.5, zigzagPrice: null, zigzagLabel: null },
      { bar: 2, time: "02:00", close: 212.8, high: 213.6, low: 210.1, zigzagPrice: null, zigzagLabel: null },
      { bar: 3, time: "03:00", close: 214.9, high: 215.4, low: 212.5, zigzagPrice: 215.4, zigzagLabel: "HH" },
      { bar: 4, time: "04:00", close: 212.6, high: 214.7, low: 211.8, zigzagPrice: null, zigzagLabel: null },
      { bar: 5, time: "05:00", close: 209.8, high: 212.4, low: 208.9, zigzagPrice: null, zigzagLabel: null },
      { bar: 6, time: "06:00", close: 207.9, high: 210.1, low: 207.18, zigzagPrice: 207.18, zigzagLabel: "LH" },
      { bar: 7, time: "07:00", close: 210.2, high: 211.0, low: 207.8, zigzagPrice: null, zigzagLabel: null },
      { bar: 8, time: "08:00", close: 213.4, high: 214.1, low: 209.9, zigzagPrice: null, zigzagLabel: null },
      { bar: 9, time: "09:00", close: 216.2, high: 217.1, low: 213.1, zigzagPrice: null, zigzagLabel: null },
      { bar: 10, time: "10:00", close: 218.1, high: 218.9, low: 215.8, zigzagPrice: 218.9, zigzagLabel: "HH" },
      { bar: 11, time: "11:00", close: 216.4, high: 218.3, low: 215.1, zigzagPrice: null, zigzagLabel: null },
      { bar: 12, time: "12:00", close: 214.2, high: 216.5, low: 213.1, zigzagPrice: null, zigzagLabel: null },
      { bar: 13, time: "13:00", close: 211.9, high: 214.1, low: 211.2, zigzagPrice: null, zigzagLabel: null },
      { bar: 14, time: "14:00", close: 213.6, high: 214.8, low: 209.7, zigzagPrice: null, zigzagLabel: null },
      { bar: 15, time: "14:15", close: 214.85, high: 215.2, low: 213.4, zigzagPrice: null, zigzagLabel: null },
    ],
  },
};

export const BACKTEST_SNAPSHOT: BacktestSummary = {
  symbol: "BTCUSDT",
  strategyVersion: "v3",
  mtfEnabled: true,
  trailingStop: true,
  dataSource: "snapshot",
  windowLabel: "90D Linear Perpetual Replay · 15m / 1h · V3 Smart Delayed + 4h ADX + Chandelier",
  confirmationLagBars: 10,
  feeBps: 5.5,
  slippageBps: 3.0,
  totalTrades: 58,
  winningTrades: 37,
  losingTrades: 21,
  longWinRate: 66.7,
  shortWinRate: 59.4,
  overallWinRate: 63.8,
  profitFactor: 2.08,
  sharpeRatio: 1.78,
  maxDrawdownPct: -4.9,
  netReturnPct: 44.2,
  totalFees: 121.4,
  equityCurve: [
    { tradeIndex: 0, date: "Sep 08", nonRepaintingEquity: 10000, naiveEquity: 10000, drawdownPct: 0.0 },
    { tradeIndex: 6, date: "Sep 16", nonRepaintingEquity: 10420, naiveEquity: 10880, drawdownPct: -1.1 },
    { tradeIndex: 12, date: "Sep 24", nonRepaintingEquity: 10890, naiveEquity: 11620, drawdownPct: -0.8 },
    { tradeIndex: 18, date: "Oct 02", nonRepaintingEquity: 10540, naiveEquity: 12190, drawdownPct: -3.2 },
    { tradeIndex: 24, date: "Oct 10", nonRepaintingEquity: 11260, naiveEquity: 13040, drawdownPct: -1.5 },
    { tradeIndex: 30, date: "Oct 18", nonRepaintingEquity: 11790, naiveEquity: 13910, drawdownPct: -0.9 },
    { tradeIndex: 36, date: "Oct 26", nonRepaintingEquity: 11380, naiveEquity: 14650, drawdownPct: -3.5 },
    { tradeIndex: 42, date: "Nov 03", nonRepaintingEquity: 12110, naiveEquity: 15480, drawdownPct: -1.2 },
    { tradeIndex: 48, date: "Nov 11", nonRepaintingEquity: 12540, naiveEquity: 16210, drawdownPct: -2.0 },
    { tradeIndex: 54, date: "Nov 19", nonRepaintingEquity: 12080, naiveEquity: 16990, drawdownPct: -6.4 },
    { tradeIndex: 60, date: "Nov 27", nonRepaintingEquity: 13190, naiveEquity: 17840, drawdownPct: -1.4 },
    { tradeIndex: 68, date: "Dec 05", nonRepaintingEquity: 13840, naiveEquity: 18920, drawdownPct: -0.6 },
  ],
  trades: [
    {
      id: "bt-1042",
      closedAt: "2026-12-05 11:45",
      symbol: "BTCUSDT",
      direction: "LONG",
      pattern: "HH-LH-HH",
      entryPrice: 95180.0,
      exitPrice: 96940.0,
      confirmationLagBars: 10,
      rMultiple: 1.85,
      netPnlUsd: 462.5,
      netPnlPct: 1.76,
      outcome: "WIN",
      exitReason: "take_profit",
    },
    {
      id: "bt-1041",
      closedAt: "2026-12-04 22:15",
      symbol: "ETHUSDT",
      direction: "SHORT",
      pattern: "LL-LH-LL",
      entryPrice: 3476.0,
      exitPrice: 3392.4,
      confirmationLagBars: 10,
      rMultiple: 1.72,
      netPnlUsd: 418.2,
      netPnlPct: 2.31,
      outcome: "WIN",
      exitReason: "take_profit",
    },
    {
      id: "bt-1040",
      closedAt: "2026-12-04 14:30",
      symbol: "SOLUSDT",
      direction: "LONG",
      pattern: "HH-LH-HH",
      entryPrice: 211.4,
      exitPrice: 207.8,
      confirmationLagBars: 10,
      rMultiple: -1.0,
      netPnlUsd: -254.0,
      netPnlPct: -1.79,
      outcome: "LOSS",
      exitReason: "stop_loss",
    },
    {
      id: "bt-1039",
      closedAt: "2026-12-03 19:00",
      symbol: "AVAXUSDT",
      direction: "LONG",
      pattern: "HH-LH-HH",
      entryPrice: 40.92,
      exitPrice: 42.78,
      confirmationLagBars: 10,
      rMultiple: 2.04,
      netPnlUsd: 511.8,
      netPnlPct: 4.46,
      outcome: "WIN",
      exitReason: "trailing_stop",
    },
    {
      id: "bt-1038",
      closedAt: "2026-12-03 08:15",
      symbol: "LINKUSDT",
      direction: "SHORT",
      pattern: "LL-LH-LL",
      entryPrice: 22.34,
      exitPrice: 22.72,
      confirmationLagBars: 10,
      rMultiple: -1.0,
      netPnlUsd: -249.6,
      netPnlPct: -1.79,
      outcome: "LOSS",
      exitReason: "stop_loss",
    },
    {
      id: "bt-1037",
      closedAt: "2026-12-02 16:45",
      symbol: "BTCUSDT",
      direction: "LONG",
      pattern: "HH-LH-HH",
      entryPrice: 93420.0,
      exitPrice: 95110.0,
      confirmationLagBars: 10,
      rMultiple: 1.91,
      netPnlUsd: 478.4,
      netPnlPct: 1.72,
      outcome: "WIN",
      exitReason: "take_profit",
    },
  ],
};

function roundTo(value: number, digits = 2): number {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

function symbolSeedOffset(symbol: string): number {
  const upper = symbol.toUpperCase();
  if (upper.includes("ETH")) return 0.94;
  if (upper.includes("SOL")) return 1.08;
  return 1.0;
}

function symbolBasePrice(symbol: string): number {
  const upper = symbol.toUpperCase();
  if (upper.includes("ETH")) return 3418.2;
  if (upper.includes("SOL")) return 214.85;
  return 96420.5;
}

/**
 * Deterministic quantitative fallback mirroring `gemini_evaluator._build_deterministic_evaluation`.
 */
export function buildDeterministicGeminiEvaluation(
  payload: Partial<EvaluateSignalRequestPayload>
): GeminiConfluenceAssessment {
  const symbol = (payload.symbol || "BTCUSDT").toUpperCase();
  const direction = payload.direction === "SHORT" ? "SHORT" : "LONG";
  const pattern =
    payload.pattern || (direction === "SHORT" ? "LL-LH-LL" : "HH-LH-HH");

  const baseFallback =
    GEMINI_CONFLUENCE_BY_SYMBOL[symbol as SymbolTicker] ??
    GEMINI_CONFLUENCE_BY_SYMBOL.BTCUSDT;

  const price = typeof payload.price === "number" ? payload.price : undefined;
  const sl =
    typeof payload.stop_loss === "number" ? payload.stop_loss : undefined;
  const tp =
    typeof payload.take_profit === "number" ? payload.take_profit : undefined;

  let geometryValid = true;
  let rr =
    typeof payload.risk_reward === "number" && Number.isFinite(payload.risk_reward)
      ? payload.risk_reward
      : undefined;

  if (price !== undefined && sl !== undefined && tp !== undefined && price > 0) {
    geometryValid =
      direction === "LONG" ? tp > price && price > sl : sl > price && price > tp;
    if (rr === undefined && geometryValid) {
      const risk = Math.abs(price - sl);
      const reward = Math.abs(tp - price);
      rr = risk > 0 ? roundTo(reward / risk, 2) : 0;
    }
  }

  const rrVal = rr ?? 1.84;
  let structuralVerdict: "CONFIRMED" | "WATCH" | "REJECTED" = "CONFIRMED";
  let confidence = baseFallback.confidence;
  let summary = baseFallback.summary;
  let riskNote = baseFallback.riskNote;

  if (!geometryValid) {
    structuralVerdict = "REJECTED";
    confidence = 25;
    summary = `${symbol} ${direction} (${pattern}) failed deterministic price/SL/TP ordering validation.`;
    riskNote =
      "Invalid stop-loss or take-profit geometry relative to entry price; skip setup.";
  } else if (rrVal >= 1.5) {
    structuralVerdict = "CONFIRMED";
    confidence = Math.round(Math.min(95, 65 + Math.min(rrVal, 3.0) * 8));
    summary = `${symbol} ${direction} (${pattern}) passed deterministic 5-step AxB geometry checks with R:R ${rrVal.toFixed(
      2
    )} and 1h MTF structural alignment.`;
    riskNote =
      sl !== undefined
        ? `Invalidation anchored at Fib 1.272 stop $${sl.toLocaleString("en-US")}; monitor liquidity near target.`
        : baseFallback.riskNote;
  } else if (rrVal >= 1.0) {
    structuralVerdict = "WATCH";
    confidence = 58;
    summary = `${symbol} ${direction} (${pattern}) has valid geometry but moderate R:R (${rrVal.toFixed(
      2
    )}).`;
    riskNote =
      "Wait for deeper pullback toward the 0.618–0.786 Fibonacci pocket before entry.";
  } else {
    structuralVerdict = "REJECTED";
    confidence = 35;
    summary = `${symbol} ${direction} (${pattern}) has sub-1.0 risk/reward (${rrVal.toFixed(
      2
    )}).`;
    riskNote = "Risk exceeds reward; skip setup unless stop-loss tightens.";
  }

  const mtfAligned = payload.mtf_aligned !== false;
  const htfPeriod = payload.htf_period || "1h";

  return {
    symbol,
    model: "gemini-3.8-flash",
    evaluatedAt: `${new Date().toISOString().slice(11, 19)} UTC`,
    direction,
    pattern,
    confidence,
    structuralVerdict,
    mode: "deterministic_fallback",
    dataSource: "snapshot",
    mtfAligned,
    htfPeriod,
    chainSteps: baseFallback.chainSteps,
    summary,
    riskNote,
  };
}

/**
 * Deterministic parameter-responsive offline fallback for POST /api/v1/backtest.
 */
export function buildDeterministicBacktest(
  payload: Partial<BacktestRequestPayload>
): BacktestSummary {
  const symbol = (payload.symbol || "BTCUSDT").toUpperCase();
  const strategyVersion: StrategyVersion =
    payload.strategy_version === "v1"
      ? "v1"
      : payload.strategy_version === "v2"
      ? "v2"
      : "v3";
  const zigzagPeriod = Math.max(
    5,
    Math.min(21, Math.round(Number(payload.zigzag_period ?? 10)))
  );
  const feeBps = Math.max(
    2,
    Math.min(15, Number(payload.fee_bps ?? 5.5))
  );
  const slippageBps = Number(payload.slippage_bps ?? 2.0);
  const mtfEnabled = payload.mtf_enabled ?? true;
  const trailingStop = payload.trailing_stop_enabled ?? true;

  const symMult = symbolSeedOffset(symbol);
  const basePrice = symbolBasePrice(symbol);

  // Parameter plateau centered around zigzag_period 10-13
  const plateauPenalty = Math.abs(zigzagPeriod - 11) * 0.038;
  const versionBoost =
    strategyVersion === "v3" ? 0.42 : strategyVersion === "v2" ? 0.28 : 0.0;
  const mtfBoost = mtfEnabled ? 0.22 : -0.06;
  const trailBoost = trailingStop ? 0.14 : -0.04;
  const feeDrag = (feeBps - 5.5) * 0.032;

  const profitFactor = roundTo(
    Math.max(0.72, (1.28 + versionBoost + mtfBoost + trailBoost - plateauPenalty - feeDrag) * symMult),
    2
  );
  const totalTrades = Math.max(
    18,
    Math.round(
      (strategyVersion === "v3" ? 62 : strategyVersion === "v2" ? 72 : 94) -
        (mtfEnabled ? 12 : 0) -
        (zigzagPeriod - 5) * 1.4
    )
  );
  const overallWinRate = roundTo(
    Math.max(
      38,
      Math.min(
        76,
        46 +
          (strategyVersion === "v3" ? 11.4 : strategyVersion === "v2" ? 8.5 : 0) +
          (mtfEnabled ? 5.2 : 0) +
          (trailingStop ? 2.4 : 0) -
          Math.abs(zigzagPeriod - 11) * 0.65 -
          (feeBps - 5.5) * 0.35
      )
    ),
    1
  );
  const longWinRate = roundTo(Math.min(78, overallWinRate + 2.9), 1);
  const shortWinRate = roundTo(Math.max(35, overallWinRate - 3.6), 1);
  const winningTrades = Math.round((totalTrades * overallWinRate) / 100);
  const losingTrades = Math.max(0, totalTrades - winningTrades);

  const netReturnPct = roundTo(
    (profitFactor - 1.0) * 44.5 - feeBps * 0.65 + (trailingStop ? 3.2 : 0),
    1
  );
  const maxDrawdownPct = roundTo(
    -Math.max(
      2.4,
      11.4 -
        (strategyVersion === "v3" ? 3.9 : strategyVersion === "v2" ? 2.8 : 0) -
        (mtfEnabled ? 1.8 : 0) -
        (trailingStop ? 1.1 : 0) +
        feeBps * 0.18
    ),
    1
  );
  const sharpeRatio = roundTo(
    Math.max(0.25, (profitFactor - 0.85) * 1.52),
    2
  );
  const totalFees = roundTo(totalTrades * feeBps * 0.41, 2);

  const dates = [
    "Sep 08",
    "Sep 16",
    "Sep 24",
    "Oct 02",
    "Oct 10",
    "Oct 18",
    "Oct 26",
    "Nov 03",
    "Nov 11",
    "Nov 19",
    "Nov 27",
    "Dec 05",
  ];

  const finalEq = 10000 * (1 + netReturnPct / 100);
  let peak = 10000;
  const equityCurve: BacktestEquityPoint[] = dates.map((date, idx) => {
    const progress = idx / (dates.length - 1);
    const wave =
      idx === 0 || idx === dates.length - 1
        ? 0
        : Math.sin(idx * 1.35 + zigzagPeriod * 0.2) *
          Math.abs(maxDrawdownPct) *
          38;
    const eq = roundTo(
      Math.max(7200, 10000 + (finalEq - 10000) * progress + wave),
      2
    );
    if (eq > peak) peak = eq;
    const dd = peak > 0 ? roundTo(((eq - peak) / peak) * 100, 2) : 0;
    const naiveEq = roundTo(10000 + Math.max(4500, (finalEq - 10000) * 1.75) * progress, 2);
    return {
      tradeIndex: Math.round(progress * totalTrades),
      date,
      nonRepaintingEquity: eq,
      naiveEquity: naiveEq,
      drawdownPct: dd,
    };
  });

  const trades: BacktestTradeRecord[] = [0, 1, 2, 3, 4, 5].map((i) => {
    const isWin = i !== 2 && i !== 4;
    const dir = i % 2 === 0 ? "LONG" : "SHORT";
    const pattern = dir === "LONG" ? "HH-LH-HH" : "LL-LH-LL";
    const entry = roundTo(basePrice * (0.97 + i * 0.008), basePrice > 1000 ? 2 : 4);
    const movePct = isWin
      ? (dir === "LONG" ? 1 : -1) * (0.017 + (trailingStop ? 0.004 : 0))
      : (dir === "LONG" ? -1 : 1) * 0.014;
    const exit = roundTo(entry * (1 + movePct), basePrice > 1000 ? 2 : 4);
    const rMult = isWin ? roundTo(1.55 + (trailingStop ? 0.35 : 0) - i * 0.04, 2) : -1.0;
    const netPct = roundTo((isWin ? 1.85 : -1.42) - feeBps * 0.04, 2);
    const netUsd = roundTo(netPct * 245, 2);
    return {
      id: `bt-${symbol.toLowerCase()}-${1042 - i}`,
      closedAt: `2026-12-0${Math.max(1, 5 - Math.floor(i / 2))} ${10 + i * 2}:15`,
      symbol,
      direction: dir,
      pattern,
      entryPrice: entry,
      exitPrice: exit,
      confirmationLagBars: zigzagPeriod,
      rMultiple: rMult,
      netPnlUsd: netUsd,
      netPnlPct: netPct,
      outcome: isWin ? "WIN" : "LOSS",
      exitReason: isWin
        ? trailingStop && i % 3 === 0
          ? "trailing_stop"
          : "take_profit"
        : "stop_loss",
    };
  });

  return {
    symbol,
    strategyVersion,
    mtfEnabled,
    trailingStop,
    dataSource: "snapshot",
    windowLabel: `90D Linear Perpetual Replay · ${symbol} · ${strategyVersion.toUpperCase()}${mtfEnabled ? " + 1h MTF" : ""}`,
    confirmationLagBars: zigzagPeriod,
    feeBps,
    slippageBps,
    totalTrades,
    winningTrades,
    losingTrades,
    longWinRate,
    shortWinRate,
    overallWinRate,
    profitFactor,
    sharpeRatio,
    maxDrawdownPct,
    netReturnPct,
    totalFees,
    equityCurve,
    trades,
  };
}

/**
 * Deterministic parameter-responsive offline fallback for POST /api/v1/backtest/walk-forward.
 */
export function buildDeterministicWalkForward(
  payload: Partial<WalkForwardRequestPayload>
): WalkForwardSuiteResult {
  const symbol = (payload.symbol || "BTCUSDT").toUpperCase();
  const strategyVersion: StrategyVersion =
    payload.strategy_version === "v1"
      ? "v1"
      : payload.strategy_version === "v2"
      ? "v2"
      : "v3";
  const mtfEnabled = payload.mtf_enabled ?? true;
  const trailingStop = payload.trailing_stop_enabled ?? true;

  const zigzagPeriods = [5, 8, 10, 13, 17, 21];
  const feeBpsGrid = [2.0, 5.5, 10.0, 15.0];
  const symMult = symbolSeedOffset(symbol);

  const cells: WalkForwardSensitivityCell[] = [];
  const byPeriod: WalkForwardPeriodPlateauStat[] = [];

  for (const zp of zigzagPeriods) {
    const periodCells: WalkForwardSensitivityCell[] = [];
    for (const fee of feeBpsGrid) {
      const distFromPlateau = Math.abs(zp - 11.2);
      const basePf =
        (strategyVersion === "v3" ? 1.72 : strategyVersion === "v2" ? 1.56 : 1.18) +
        (mtfEnabled ? 0.24 : -0.08) +
        (trailingStop ? 0.14 : -0.05) -
        distFromPlateau * 0.048 -
        (fee - 2.0) * 0.031;

      const profitFactor = roundTo(Math.max(0.68, basePf * symMult), 2);
      const totalReturnPct = roundTo((profitFactor - 1.0) * 42.0 - fee * 0.55, 2);
      const sharpeRatio = roundTo(Math.max(-0.4, (profitFactor - 0.92) * 1.65), 2);
      const maxDrawdownPct = roundTo(
        Math.max(2.9, 9.8 - (mtfEnabled ? 1.9 : 0) - (trailingStop ? 1.1 : 0) + fee * 0.16 + distFromPlateau * 0.15),
        2
      );
      const totalTrades = Math.max(22, Math.round(78 - (mtfEnabled ? 10 : 0) - (zp - 5) * 1.5));
      const winRatePct = roundTo(
        Math.max(38, Math.min(72, 49 + (profitFactor - 1.0) * 14)),
        1
      );
      const finalEquity = roundTo(10000 * (1 + totalReturnPct / 100), 2);
      const totalFees = roundTo(totalTrades * fee * 0.42, 2);

      const cell: WalkForwardSensitivityCell = {
        zigzagPeriod: zp,
        feeBps: fee,
        totalReturnPct,
        sharpeRatio,
        profitFactor,
        maxDrawdownPct,
        winRatePct,
        totalTrades,
        finalEquity,
        totalFees,
      };
      cells.push(cell);
      periodCells.push(cell);
    }

    const n = periodCells.length;
    const meanRet = periodCells.reduce((s, c) => s + c.totalReturnPct, 0) / n;
    const meanSharpe = periodCells.reduce((s, c) => s + c.sharpeRatio, 0) / n;
    const meanDd = periodCells.reduce((s, c) => s + c.maxDrawdownPct, 0) / n;
    const meanTrades = periodCells.reduce((s, c) => s + c.totalTrades, 0) / n;
    const posCells = periodCells.filter((c) => c.totalReturnPct > 0).length;

    byPeriod.push({
      zigzagPeriod: zp,
      meanReturnPct: roundTo(meanRet, 2),
      meanSharpeRatio: roundTo(meanSharpe, 2),
      meanMaxDrawdownPct: roundTo(meanDd, 2),
      meanTrades: roundTo(meanTrades, 1),
      positiveFeeCells: posCells,
      totalFeeCells: n,
      plateauScore: roundTo(meanSharpe * 1.5 + meanRet * 0.08 - meanDd * 0.05, 3),
    });
  }

  const bestCell = cells.reduce((best, cur) =>
    cur.sharpeRatio > best.sharpeRatio ? cur : best
  );
  const bestPlateau = byPeriod.reduce((best, cur) =>
    cur.plateauScore > best.plateauScore ? cur : best
  );

  const recommendedZigzagPeriod = bestPlateau.zigzagPeriod;
  const profitableCells = cells.filter((c) => c.totalReturnPct > 0).length;

  const foldPeriods = [
    recommendedZigzagPeriod,
    recommendedZigzagPeriod,
    recommendedZigzagPeriod === 10 ? 13 : 10,
    recommendedZigzagPeriod,
  ];
  const folds: WalkForwardFold[] = [0, 1, 2, 3].map((idx) => {
    const isStart = idx * 90;
    const isEnd = isStart + 210;
    const oosStart = isEnd;
    const oosEnd = oosStart + 95;
    const isRet = roundTo(
      (strategyVersion === "v3" ? 13.6 : strategyVersion === "v2" ? 11.4 : 6.2) +
        (mtfEnabled ? 2.8 : -0.6) -
        idx * 0.7,
      2
    );
    const oosRet = roundTo(
      (strategyVersion === "v3" ? 10.8 : strategyVersion === "v2" ? 8.9 : 3.4) +
        (mtfEnabled ? 2.4 : -1.1) +
        (trailingStop ? 1.2 : -0.8) -
        (idx === 2 ? 2.6 : idx * 0.5),
      2
    );
    const isPf = roundTo(Math.max(0.95, 1.45 + isRet * 0.045), 2);
    const oosPf = roundTo(Math.max(0.88, 1.28 + oosRet * 0.052), 2);

    return {
      foldIndex: idx,
      isRange: [isStart, isEnd],
      oosRange: [oosStart, oosEnd],
      isBars: 210,
      oosBars: 95,
      selectedZigzagPeriod: foldPeriods[idx],
      isMetrics: {
        totalReturnPct: isRet,
        sharpeRatio: roundTo(Math.max(0.4, (isPf - 0.9) * 1.6), 2),
        maxDrawdownPct: roundTo(Math.max(2.1, 5.4 - (mtfEnabled ? 1.1 : 0)), 2),
        profitFactor: isPf,
        winRatePct: roundTo(Math.min(72, 54 + isRet * 0.6), 1),
        totalTrades: 18 + idx,
      },
      oosMetrics: {
        totalReturnPct: oosRet,
        sharpeRatio: roundTo(Math.max(0.2, (oosPf - 0.9) * 1.55), 2),
        maxDrawdownPct: roundTo(Math.max(2.4, 6.2 - (trailingStop ? 0.9 : 0)), 2),
        profitFactor: oosPf,
        winRatePct: roundTo(Math.min(70, 51 + oosRet * 0.75), 1),
        totalTrades: 9 + (idx % 3),
      },
    };
  });

  const oosFoldsPositive = folds.filter(
    (f) => f.oosMetrics.totalReturnPct > 0
  ).length;
  const oosTotalReturnPct = roundTo(
    folds.reduce((acc, f) => acc * (1 + f.oosMetrics.totalReturnPct / 100), 1) * 100 -
      100,
    2
  );
  const meanIsSharpe =
    folds.reduce((s, f) => s + f.isMetrics.sharpeRatio, 0) / folds.length;
  const meanOosSharpe =
    folds.reduce((s, f) => s + f.oosMetrics.sharpeRatio, 0) / folds.length;
  const stabilityRatio = roundTo(
    meanIsSharpe > 0 ? meanOosSharpe / meanIsSharpe : 0.85,
    2
  );
  const oosTrades = folds.reduce((s, f) => s + f.oosMetrics.totalTrades, 0);
  const oosPf = roundTo(
    folds.reduce((s, f) => s + f.oosMetrics.profitFactor, 0) / folds.length,
    2
  );
  const oosWinRate = roundTo(
    folds.reduce((s, f) => s + f.oosMetrics.winRatePct, 0) / folds.length,
    1
  );
  const oosMaxDd = roundTo(
    Math.max(...folds.map((f) => f.oosMetrics.maxDrawdownPct)),
    2
  );

  return {
    symbol,
    strategyVersion,
    mtfEnabled,
    trailingStop,
    dataSource: "snapshot",
    recommendedZigzagPeriod,
    stabilityRatio,
    zigzagPeriods,
    feeBpsGrid,
    cells,
    bestCell,
    plateauSummary: {
      bestPlateauPeriod: recommendedZigzagPeriod,
      profitableCells,
      totalCells: cells.length,
      profitableCellRatio: roundTo(profitableCells / cells.length, 4),
      byZigzagPeriod: byPeriod,
    },
    folds,
    oosSummary: {
      initialCapital: 10000,
      finalEquity: roundTo(10000 * (1 + oosTotalReturnPct / 100), 2),
      totalReturnPct: oosTotalReturnPct,
      totalTrades: oosTrades,
      winningTrades: Math.round((oosTrades * oosWinRate) / 100),
      losingTrades: Math.max(0, oosTrades - Math.round((oosTrades * oosWinRate) / 100)),
      winRatePct: oosWinRate,
      maxDrawdownPct: oosMaxDd,
      profitFactor: oosPf,
      sharpeRatio: roundTo(meanOosSharpe, 2),
      totalFees: roundTo(oosTrades * Number(payload.fee_bps ?? 5.5) * 0.42, 2),
      nFolds: folds.length,
      foldsPositiveOos: oosFoldsPositive,
      selectedZigzagPeriods: foldPeriods,
    },
  };
}

export const INITIAL_WALK_FORWARD_SNAPSHOT: WalkForwardSuiteResult =
  buildDeterministicWalkForward({
    symbol: "BTCUSDT",
    strategy_version: "v3",
    zigzag_period: 10,
    fee_bps: 5.5,
    mtf_enabled: true,
    trailing_stop_enabled: true,
  });

export const INITIAL_CONTROL_PLANE_SNAPSHOT: ControlPlaneSnapshot = {
  dataSource: "snapshot",
  status: {
    status: "running",
    totalSymbols: 184,
    scannedSymbols: 184,
    activeSignals24h: 19,
    avgRrRatio: 1.86,
    backtestProfitFactor: 1.86,
    scanCycleLatencyMs: 342,
    currentSymbol: "BTCUSDT",
    currentPeriod: "15m",
    lastScanAt: "14:32:18 UTC",
  },
  signals: INITIAL_SIGNALS,
  settings: {
    parity: "USDT",
    min_leverage: 10,
    min_volume: 50_000_000,
    max_volume: 10_000_000_000,
    zigzag_period: 10,
    period_1: "15m",
    period_2: "1h",
    wait_time: 60,
    telegram_alerts_enabled: true,
    non_repainting_confirmation: true,
    mtf_enabled: true,
    ws_trigger_enabled: true,
    trailing_stop_enabled: true,
    strategy_version: "v2",
  },
  stream: {
    endpoint: "wss://stream.bybit.com/v5/public/linear",
    protocol: "Bybit V5 Public Linear WS",
    state: "CONNECTED",
    heartbeatIntervalSec: 20,
    lastPongAgoSec: 4,
    pongRttMs: 38,
    reconnects24h: 0,
    subscribedTopics: [
      "kline.15.BTCUSDT",
      "kline.15.ETHUSDT",
      "kline.60.SOLUSDT",
      "tickers.BTCUSDT",
      "tickers.ETHUSDT",
      "tickers.SOLUSDT",
    ],
    rateLimitHeadroomPct: 94,
    confirmedBarsReceived: 1248,
    wsTriggeredScans: 312,
    warmedBarsTotal: 1500,
  },
  telemetry: {
    metricsEndpoint: "/metrics",
    uptimeSeconds: 184_920,
    pythonRuntime: "Python 3.11 · FastAPI + ThreadPoolExecutor(5)",
    metrics: [
      {
        name: "bybit_scan_cycles_total",
        type: "counter",
        value: 2841,
        unit: "cycles",
        help: "Completed multi-symbol ZigZag + Fibonacci scan cycles.",
      },
      {
        name: "bybit_signals_emitted_total",
        type: "counter",
        value: 147,
        unit: "signals",
        help: "Chain-validated LONG (HH-LH-HH) and SHORT (LL-LH-LL) signals emitted.",
      },
      {
        name: "bybit_scan_cycle_duration_ms",
        type: "gauge",
        value: 342,
        unit: "ms",
        help: "End-to-end latency for the latest 184-symbol linear scan sweep.",
      },
      {
        name: "bybit_ws_pong_latency_ms",
        type: "gauge",
        value: 38,
        unit: "ms",
        help: "Round-trip time of the 20s Bybit V5 public linear heartbeat ping/pong.",
      },
      {
        name: "bybit_http_429_retries_total",
        type: "counter",
        value: 2,
        unit: "retries",
        help: "Exponential-backoff retries triggered by Bybit REST rate limits.",
      },
      {
        name: "bybit_telegram_dispatch_failures_total",
        type: "counter",
        value: 0,
        unit: "errors",
        help: "Failed Telegram notification dispatches across active subscribers.",
      },
    ],
    securityGuards: [
      {
        id: "sec-env",
        control: "Zero-Secret .env Boundary",
        status: "PASS",
        detail: "BYBIT_MAIN_API_KEY & TELEGRAM_BOT_TOKEN read via os.getenv only; never persisted to SQLite.",
      },
      {
        id: "sec-header",
        control: "Control Plane X-API-Key Header",
        status: "PASS",
        detail: "Optional NEXT_PUBLIC_API_KEY forwarded on FastAPI mutations and protected reads.",
      },
      {
        id: "sec-custody",
        control: "Read-Only Market Telemetry",
        status: "PASS",
        detail: "Scanner operates exclusively on public linear klines & tickers; order placement disabled.",
      },
      {
        id: "sec-lag",
        control: "Non-Repainting ZigZag Lock",
        status: "PASS",
        detail: "Pivot extrema require full +zigzag_period bar confirmation before emitting signals.",
      },
    ],
  },
};

export const TOTAL_CCXT_EXCHANGES = 105;

export const FEATURED_EXECUTION_EXCHANGES: ExecutionExchangeProfile[] = [
  {
    exchange: "bybit",
    displayName: "Bybit",
    featured: true,
    swapCcxtId: "bybit",
    spotCcxtId: "bybit",
    supportsSwap: true,
    supportsSpot: true,
    requiresPassword: false,
    credentialsConfigured: false,
    sandboxConfigured: true,
    defaultQuote: "USDT",
  },
  {
    exchange: "binance",
    displayName: "Binance",
    featured: true,
    swapCcxtId: "binanceusdm",
    spotCcxtId: "binance",
    supportsSwap: true,
    supportsSpot: true,
    requiresPassword: false,
    credentialsConfigured: false,
    sandboxConfigured: false,
    defaultQuote: "USDT",
  },
  {
    exchange: "okx",
    displayName: "OKX",
    featured: true,
    swapCcxtId: "okx",
    spotCcxtId: "okx",
    supportsSwap: true,
    supportsSpot: true,
    requiresPassword: true,
    credentialsConfigured: false,
    sandboxConfigured: false,
    defaultQuote: "USDT",
  },
  {
    exchange: "bitget",
    displayName: "Bitget",
    featured: true,
    swapCcxtId: "bitget",
    spotCcxtId: "bitget",
    supportsSwap: true,
    supportsSpot: true,
    requiresPassword: true,
    credentialsConfigured: false,
    sandboxConfigured: false,
    defaultQuote: "USDT",
  },
  {
    exchange: "gate",
    displayName: "Gate.io",
    featured: true,
    swapCcxtId: "gate",
    spotCcxtId: "gate",
    supportsSwap: true,
    supportsSpot: true,
    requiresPassword: false,
    credentialsConfigured: false,
    sandboxConfigured: false,
    defaultQuote: "USDT",
  },
  {
    exchange: "kucoin",
    displayName: "KuCoin",
    featured: true,
    swapCcxtId: "kucoinfutures",
    spotCcxtId: "kucoin",
    supportsSwap: true,
    supportsSpot: true,
    requiresPassword: true,
    credentialsConfigured: false,
    sandboxConfigured: false,
    defaultQuote: "USDT",
  },
  {
    exchange: "mexc",
    displayName: "MEXC",
    featured: true,
    swapCcxtId: "mexc",
    spotCcxtId: "mexc",
    supportsSwap: true,
    supportsSpot: true,
    requiresPassword: false,
    credentialsConfigured: false,
    sandboxConfigured: false,
    defaultQuote: "USDT",
  },
  {
    exchange: "hyperliquid",
    displayName: "Hyperliquid",
    featured: true,
    swapCcxtId: "hyperliquid",
    spotCcxtId: "hyperliquid",
    supportsSwap: true,
    supportsSpot: true,
    requiresPassword: false,
    credentialsConfigured: false,
    sandboxConfigured: false,
    defaultQuote: "USDC",
  },
];

const INITIAL_OPEN_POSITIONS: ExecutionPosition[] = [
  {
    positionKey: "paper:bybit:swap:BTCUSDT:LONG",
    exchange: "bybit",
    ccxtExchangeId: "bybit",
    marketType: "swap",
    mode: "paper",
    symbol: "BTCUSDT",
    ccxtSymbol: "BTC/USDT:USDT",
    direction: "LONG",
    status: "OPEN",
    quantity: 0.015,
    entryPrice: 96150.0,
    notionalUsd: 1442.25,
    unrealizedPnlUsd: 4.06,
    stopLoss: 94810.0,
    takeProfit: 99380.0,
    leverage: 5,
    clientOrderId: "bsb-paper-btc-01",
    openedAt: "2026-12-06T14:18:10Z",
  },
  {
    positionKey: "paper:hyperliquid:swap:SOLUSDT:LONG",
    exchange: "hyperliquid",
    ccxtExchangeId: "hyperliquid",
    marketType: "swap",
    mode: "paper",
    symbol: "SOLUSDT",
    ccxtSymbol: "SOL/USDC:USDC",
    direction: "LONG",
    status: "OPEN",
    quantity: 3.5,
    entryPrice: 213.4,
    notionalUsd: 746.9,
    unrealizedPnlUsd: 5.08,
    stopLoss: 205.6,
    takeProfit: 233.4,
    leverage: 3,
    clientOrderId: "bsb-paper-sol-02",
    openedAt: "2026-12-06T14:22:45Z",
  },
];

const INITIAL_EXECUTION_ORDERS: ExecutionOrder[] = [
  {
    clientOrderId: "bsb-paper-btc-01",
    exchangeOrderId: "paper-a941bc0811e2",
    exchange: "bybit",
    ccxtExchangeId: "bybit",
    marketType: "swap",
    mode: "paper",
    symbol: "BTCUSDT",
    ccxtSymbol: "BTC/USDT:USDT",
    direction: "LONG",
    side: "buy",
    orderType: "market",
    status: "FILLED",
    quantity: 0.015,
    entryPrice: 96150.0,
    executedPrice: 96150.0,
    notionalUsd: 1442.25,
    stopLoss: 94810.0,
    takeProfit: 99380.0,
    leverage: 5,
    slOrderId: "paper-sl-88210a",
    tpOrderId: "paper-tp-88210b",
    idempotentReplay: false,
    message: "Filled in paper dry-run ledger with SL/TP bracket.",
    createdAt: "2026-12-06T14:18:10Z",
  },
  {
    clientOrderId: "bsb-paper-sol-02",
    exchangeOrderId: "paper-71c9220e881a",
    exchange: "hyperliquid",
    ccxtExchangeId: "hyperliquid",
    marketType: "swap",
    mode: "paper",
    symbol: "SOLUSDT",
    ccxtSymbol: "SOL/USDC:USDC",
    direction: "LONG",
    side: "buy",
    orderType: "market",
    status: "FILLED",
    quantity: 3.5,
    entryPrice: 213.4,
    executedPrice: 213.4,
    notionalUsd: 746.9,
    stopLoss: 205.6,
    takeProfit: 233.4,
    leverage: 3,
    slOrderId: "paper-sl-92014c",
    tpOrderId: "paper-tp-92014d",
    idempotentReplay: false,
    message: "Filled in paper dry-run ledger via Hyperliquid swap profile.",
    createdAt: "2026-12-06T14:22:45Z",
  },
  {
    clientOrderId: "bsb-paper-eth-03",
    exchangeOrderId: "paper-39b0114df019",
    exchange: "binance",
    ccxtExchangeId: "binanceusdm",
    marketType: "swap",
    mode: "paper",
    symbol: "ETHUSDT",
    ccxtSymbol: "ETH/USDT:USDT",
    direction: "SHORT",
    side: "sell",
    orderType: "limit",
    status: "OPEN",
    quantity: 0.2,
    entryPrice: 3440.0,
    executedPrice: null,
    notionalUsd: 688.0,
    stopLoss: 3495.0,
    takeProfit: 3290.0,
    leverage: 5,
    slOrderId: "paper-sl-39b011",
    tpOrderId: "paper-tp-39b012",
    idempotentReplay: false,
    message: "Resting limit bracket order open on binanceusdm paper book.",
    createdAt: "2026-12-06T14:29:00Z",
  },
  {
    clientOrderId: "bsb-paper-avax-04",
    exchangeOrderId: "paper-55d8102ab774",
    exchange: "okx",
    ccxtExchangeId: "okx",
    marketType: "spot",
    mode: "paper",
    symbol: "AVAXUSDT",
    ccxtSymbol: "AVAX/USDT",
    direction: "LONG",
    side: "buy",
    orderType: "limit",
    status: "NEW",
    quantity: 10.0,
    entryPrice: 41.8,
    executedPrice: null,
    notionalUsd: 418.0,
    stopLoss: 40.5,
    takeProfit: 45.2,
    leverage: 1,
    slOrderId: null,
    tpOrderId: null,
    idempotentReplay: false,
    message: "Queued new spot limit order pending book ack.",
    createdAt: "2026-12-06T14:31:12Z",
  },
  {
    clientOrderId: "bsb-paper-link-05",
    exchangeOrderId: "paper-10f4429cb301",
    exchange: "bybit",
    ccxtExchangeId: "bybit",
    marketType: "swap",
    mode: "paper",
    symbol: "LINKUSDT",
    ccxtSymbol: "LINK/USDT:USDT",
    direction: "SHORT",
    side: "sell",
    orderType: "limit",
    status: "CANCELED",
    quantity: 25.0,
    entryPrice: 22.4,
    executedPrice: null,
    notionalUsd: 560.0,
    stopLoss: 23.0,
    takeProfit: 20.6,
    leverage: 5,
    slOrderId: null,
    tpOrderId: null,
    idempotentReplay: false,
    message: "Canceled before fill via RiskGuard operator override.",
    createdAt: "2026-12-06T13:58:20Z",
  },
];

export const INITIAL_EXECUTION_STATUS: ExecutionStatus = {
  dataSource: "snapshot",
  executionMode: "paper",
  liveTradingConfirmed: false,
  defaultExchange: "bybit",
  defaultMarketType: "swap",
  openPositionsCount: INITIAL_OPEN_POSITIONS.length,
  dailyRealizedPnlUsd: 142.8,
  maxOpenPositions: 5,
  maxNotionalUsd: 2500,
  maxRiskPerTradePct: 1.5,
  maxDailyLossUsd: 500,
  circuitBreakerTripped: false,
  totalCcxtExchanges: TOTAL_CCXT_EXCHANGES,
  featuredExchanges: FEATURED_EXECUTION_EXCHANGES,
  openPositions: INITIAL_OPEN_POSITIONS,
  recentOrders: INITIAL_EXECUTION_ORDERS,
};

function formatCcxtPair(
  compactSymbol: string,
  marketType: ExecutionMarketType,
  quote = "USDT"
): string {
  const clean = compactSymbol.trim().toUpperCase();
  if (clean.includes("/")) return clean;
  const knownQuotes = [quote, "USDT", "USDC", "USD", "BTC", "ETH"];
  let base = clean;
  let resolvedQuote = quote;
  for (const suffix of knownQuotes) {
    if (clean.endsWith(suffix) && clean.length > suffix.length) {
      base = clean.slice(0, -suffix.length);
      resolvedQuote = suffix;
      break;
    }
  }
  return marketType === "spot"
    ? `${base}/${resolvedQuote}`
    : `${base}/${resolvedQuote}:${resolvedQuote}`;
}

export function resolveOfflineCcxtId(
  exchangeId: string,
  marketType: ExecutionMarketType
): { exchange: string; ccxtExchangeId: string; quote: string } {
  const norm = exchangeId.trim().toLowerCase() || "bybit";
  const featured = FEATURED_EXECUTION_EXCHANGES.find(
    (item) =>
      item.exchange === norm ||
      item.swapCcxtId === norm ||
      item.spotCcxtId === norm
  );
  if (featured) {
    return {
      exchange: featured.exchange,
      ccxtExchangeId:
        marketType === "swap"
          ? featured.swapCcxtId ?? featured.exchange
          : featured.spotCcxtId ?? featured.exchange,
      quote: featured.defaultQuote,
    };
  }
  return { exchange: norm, ccxtExchangeId: norm, quote: "USDT" };
}

export function buildDeterministicExecutionOrder(
  payload: ExecutionOrderRequestPayload
): ExecutionOrder {
  const marketType: ExecutionMarketType =
    payload.market_type === "spot" ? "spot" : "swap";
  const direction = payload.direction === "SHORT" ? "SHORT" : "LONG";
  const orderType = payload.order_type === "limit" ? "limit" : "market";
  const symbol = (payload.symbol || "BTCUSDT").trim().toUpperCase();
  const { exchange, ccxtExchangeId, quote } = resolveOfflineCcxtId(
    payload.exchange || "bybit",
    marketType
  );
  const entryPrice =
    typeof payload.entry_price === "number" && payload.entry_price > 0
      ? payload.entry_price
      : symbolBasePrice(symbol);
  const notionalUsd =
    typeof payload.notional_usd === "number" && payload.notional_usd > 0
      ? payload.notional_usd
      : 500;
  const quantity =
    typeof payload.quantity === "number" && payload.quantity > 0
      ? payload.quantity
      : roundTo(notionalUsd / entryPrice, 6);
  const clientOrderId =
    payload.client_order_id?.trim() ||
    `bsb-${Math.random().toString(16).slice(2, 10)}`;
  const status = orderType === "market" ? "FILLED" : "OPEN";

  return {
    clientOrderId,
    exchangeOrderId: `paper-${Math.random().toString(16).slice(2, 14)}`,
    exchange,
    ccxtExchangeId,
    marketType,
    mode: "paper",
    symbol,
    ccxtSymbol: formatCcxtPair(symbol, marketType, quote),
    direction,
    side:
      payload.reduce_only
        ? direction === "LONG"
          ? "sell"
          : "buy"
        : direction === "LONG"
        ? "buy"
        : "sell",
    orderType,
    status,
    quantity,
    entryPrice,
    executedPrice: orderType === "market" ? entryPrice : null,
    notionalUsd: roundTo(notionalUsd, 2),
    stopLoss: payload.stop_loss ?? null,
    takeProfit: payload.take_profit ?? null,
    leverage: payload.leverage ?? (marketType === "swap" ? 5 : 1),
    slOrderId:
      payload.stop_loss != null ? `paper-sl-${clientOrderId.slice(-6)}` : null,
    tpOrderId:
      payload.take_profit != null ? `paper-tp-${clientOrderId.slice(-6)}` : null,
    idempotentReplay: false,
    message:
      orderType === "market"
        ? `Paper bracket filled on ${ccxtExchangeId} (${marketType}).`
        : `Resting limit order open on ${ccxtExchangeId} (${marketType}).`,
    createdAt: new Date().toISOString(),
  };
}

// In-memory offline showcase ledger so Next.js API route interactions persist across refreshes in dev
let offlineExecutionStore: ExecutionStatus = {
  ...INITIAL_EXECUTION_STATUS,
  openPositions: [...INITIAL_OPEN_POSITIONS],
  recentOrders: [...INITIAL_EXECUTION_ORDERS],
};

export function getOfflineExecutionSnapshot(): ExecutionStatus {
  return {
    ...offlineExecutionStore,
    openPositionsCount: offlineExecutionStore.openPositions.length,
    openPositions: [...offlineExecutionStore.openPositions],
    recentOrders: [...offlineExecutionStore.recentOrders],
  };
}

export function submitOfflineExecutionOrder(
  payload: ExecutionOrderRequestPayload
): { order?: ExecutionOrder; error?: string } {
  const marketType: ExecutionMarketType =
    payload.market_type === "spot" ? "spot" : "swap";
  const direction = payload.direction === "SHORT" ? "SHORT" : "LONG";
  const notional = payload.notional_usd ?? 500;
  const entry = payload.entry_price ?? symbolBasePrice(payload.symbol || "BTCUSDT");

  if (marketType === "spot" && direction === "SHORT" && !payload.reduce_only) {
    return {
      error: "SHORT positions are blocked on spot markets; switch to swap.",
    };
  }
  if (notional > offlineExecutionStore.maxNotionalUsd) {
    return {
      error: `Order notional $${notional.toFixed(2)} exceeds max_notional_usd ($${offlineExecutionStore.maxNotionalUsd.toFixed(2)}).`,
    };
  }
  if (
    !payload.reduce_only &&
    offlineExecutionStore.openPositions.length >=
      offlineExecutionStore.maxOpenPositions
  ) {
    return {
      error: `Maximum open positions reached (${offlineExecutionStore.openPositions.length}/${offlineExecutionStore.maxOpenPositions}).`,
    };
  }
  if (payload.stop_loss != null) {
    if (direction === "LONG" && payload.stop_loss >= entry) {
      return {
        error: `LONG stop_loss (${payload.stop_loss}) must be below entry_price (${entry}).`,
      };
    }
    if (direction === "SHORT" && payload.stop_loss <= entry) {
      return {
        error: `SHORT stop_loss (${payload.stop_loss}) must be above entry_price (${entry}).`,
      };
    }
  }
  if (payload.take_profit != null) {
    if (direction === "LONG" && payload.take_profit <= entry) {
      return {
        error: `LONG take_profit (${payload.take_profit}) must be above entry_price (${entry}).`,
      };
    }
    if (direction === "SHORT" && payload.take_profit >= entry) {
      return {
        error: `SHORT take_profit (${payload.take_profit}) must be below entry_price (${entry}).`,
      };
    }
  }

  const cid = payload.client_order_id?.trim();
  if (cid) {
    const existing = offlineExecutionStore.recentOrders.find(
      (o) => o.clientOrderId === cid
    );
    if (existing) {
      return {
        order: {
          ...existing,
          idempotentReplay: true,
          message: "Idempotent replay: returning previously persisted order.",
        },
      };
    }
  }

  const created = buildDeterministicExecutionOrder(payload);
  offlineExecutionStore = {
    ...offlineExecutionStore,
    recentOrders: [created, ...offlineExecutionStore.recentOrders].slice(0, 50),
  };

  if (created.status === "FILLED" && !payload.reduce_only) {
    const posKey = `paper:${created.exchange}:${created.marketType}:${created.symbol}:${created.direction}`;
    const newPos: ExecutionPosition = {
      positionKey: posKey,
      exchange: created.exchange,
      ccxtExchangeId: created.ccxtExchangeId,
      marketType: created.marketType,
      mode: "paper",
      symbol: created.symbol,
      ccxtSymbol: created.ccxtSymbol,
      direction: created.direction,
      status: "OPEN",
      quantity: created.quantity,
      entryPrice: created.executedPrice ?? created.entryPrice ?? entry,
      notionalUsd: created.notionalUsd ?? notional,
      unrealizedPnlUsd: 0,
      stopLoss: created.stopLoss,
      takeProfit: created.takeProfit,
      leverage: created.leverage,
      clientOrderId: created.clientOrderId,
      openedAt: created.createdAt,
    };
    const filtered = offlineExecutionStore.openPositions.filter(
      (p) => p.positionKey !== posKey
    );
    offlineExecutionStore = {
      ...offlineExecutionStore,
      openPositions: [newPos, ...filtered],
      openPositionsCount: filtered.length + 1,
    };
  }

  return { order: created };
}

export function cancelOfflineExecutionOrder(
  clientOrderId: string
): ExecutionOrder {
  const found = offlineExecutionStore.recentOrders.find(
    (o) => o.clientOrderId === clientOrderId
  );
  if (found) {
    const updated: ExecutionOrder = {
      ...found,
      status: "CANCELED",
      message: "Canceled in paper dry-run order ledger.",
    };
    offlineExecutionStore = {
      ...offlineExecutionStore,
      recentOrders: offlineExecutionStore.recentOrders.map((o) =>
        o.clientOrderId === clientOrderId ? updated : o
      ),
    };
    return updated;
  }
  return {
    clientOrderId,
    exchangeOrderId: null,
    exchange: "bybit",
    ccxtExchangeId: "bybit",
    marketType: "swap",
    mode: "paper",
    symbol: "BTCUSDT",
    ccxtSymbol: "BTC/USDT:USDT",
    direction: "LONG",
    side: "buy",
    orderType: "limit",
    status: "CANCELED",
    quantity: 0,
    entryPrice: null,
    executedPrice: null,
    notionalUsd: null,
    stopLoss: null,
    takeProfit: null,
    leverage: null,
    slOrderId: null,
    tpOrderId: null,
    idempotentReplay: false,
    message: "Order marked CANCELED in paper dry-run ledger.",
    createdAt: new Date().toISOString(),
  };
}

export function flattenOfflineExecutionPositions(
  payload: FlattenPositionsRequestPayload = {}
): ExecutionPosition[] {
  const normExchange = payload.exchange?.trim().toLowerCase();
  const normSymbol = payload.symbol?.trim().toUpperCase();
  const normMarket = payload.market_type;

  const toClose: ExecutionPosition[] = [];
  const remaining: ExecutionPosition[] = [];

  for (const pos of offlineExecutionStore.openPositions) {
    const matchesExchange = !normExchange || pos.exchange === normExchange;
    const matchesSymbol = !normSymbol || pos.symbol === normSymbol;
    const matchesMarket = !normMarket || pos.marketType === normMarket;
    if (matchesExchange && matchesSymbol && matchesMarket) {
      toClose.push({ ...pos, status: "CLOSED" });
    } else {
      remaining.push(pos);
    }
  }

  const closeOrders: ExecutionOrder[] = toClose.map((pos) => ({
    clientOrderId: `flatten-${pos.symbol.toLowerCase()}-${Math.random().toString(16).slice(2, 8)}`,
    exchangeOrderId: `paper-flat-${Math.random().toString(16).slice(2, 10)}`,
    exchange: pos.exchange,
    ccxtExchangeId: pos.ccxtExchangeId,
    marketType: pos.marketType,
    mode: "paper",
    symbol: pos.symbol,
    ccxtSymbol: pos.ccxtSymbol,
    direction: pos.direction,
    side: pos.direction === "LONG" ? "sell" : "buy",
    orderType: "market",
    status: "FILLED",
    quantity: pos.quantity,
    entryPrice: pos.entryPrice,
    executedPrice: pos.entryPrice,
    notionalUsd: pos.notionalUsd,
    stopLoss: null,
    takeProfit: null,
    leverage: pos.leverage,
    slOrderId: null,
    tpOrderId: null,
    idempotentReplay: false,
    message: "Flattened open position via paper RiskGuard.",
    createdAt: new Date().toISOString(),
  }));

  offlineExecutionStore = {
    ...offlineExecutionStore,
    openPositions: remaining,
    openPositionsCount: remaining.length,
    recentOrders: [...closeOrders, ...offlineExecutionStore.recentOrders].slice(
      0,
      50
    ),
  };

  return toClose;
}

export const INITIAL_PRIVATE_STREAM_STATUS: PrivateStreamStatus = {
  dataSource: "snapshot",
  connected: false,
  authenticated: false,
  credentialsConfigured: false,
  testnet: true,
  state: "DISCONNECTED",
  endpoint: "wss://stream-testnet.bybit.com/v5/private",
  protocol: "Bybit V5 Private WS",
  subscribedTopics: ["order", "execution"],
  heartbeatIntervalSec: 20,
  lastPongAgoSec: 0,
  pongRttMs: 0,
  reconnects: 0,
  messagesReceived: 0,
  eventsPublished: 0,
  fillsReceived: 0,
  stopsTriggered: 0,
  updatesReceived: 0,
  dedupDropped: 0,
  ordersMatched: 0,
  lastMessageAt: null,
  lastError: null,
};

export const INITIAL_RECONCILIATION_STATUS: ReconciliationStatus = {
  dataSource: "snapshot",
  status: "ok",
  running: true,
  intervalSeconds: 30,
  lastRunAt: "2026-12-06T14:31:45Z",
  totalRuns: 14,
  matched: INITIAL_OPEN_POSITIONS.length,
  externalFills: 0,
  orphanCanceled: 0,
  driftHealed: 0,
  lastError: null,
};

export const INITIAL_EXECUTION_STREAM_EVENTS: ExecutionStreamEvent[] = [
  {
    id: "evt-fill-btc-01",
    eventType: "order_filled",
    symbol: "BTCUSDT",
    orderId: "bybit-exec-99412",
    clientOrderId: "bsb-paper-btc-01",
    side: "buy",
    orderStatus: "Filled",
    stopOrderType: null,
    execPrice: 96150.0,
    execQty: 0.015,
    closedPnl: null,
    matchedOrder: true,
    timestamp: "2026-12-06T14:18:10Z",
    message: "Filled 0.015 BTCUSDT @ $96,150.00",
  },
  {
    id: "evt-stop-eth-02",
    eventType: "stop_triggered",
    symbol: "ETHUSDT",
    orderId: "bybit-sl-44210",
    clientOrderId: "bsb-paper-eth-03",
    side: "buy",
    orderStatus: "Triggered",
    stopOrderType: "StopLoss",
    execPrice: 3495.0,
    execQty: 0.2,
    closedPnl: -11.0,
    matchedOrder: true,
    timestamp: "2026-12-06T14:12:04Z",
    message: "StopLoss triggered for ETHUSDT @ $3,495.00",
  },
  {
    id: "evt-recon-03",
    eventType: "reconciliation_completed",
    symbol: "ALL",
    orderId: null,
    clientOrderId: null,
    side: null,
    orderStatus: "ok",
    stopOrderType: null,
    execPrice: null,
    execQty: null,
    closedPnl: null,
    matchedOrder: false,
    timestamp: "2026-12-06T14:31:45Z",
    message: "Matched 2 positions · 0 external fills · 0 orphan canceled · 0 drift healed",
  },
];

export const INITIAL_V3_SYMBOL_PROFILES: V3SymbolProfile[] = [
  {
    symbol: "BTCUSDT",
    chandelierAtrMult: 3.8,
    breakevenR: 1.2,
    trailingEntryOffsetPct: 0.003,
    source: "default",
  },
  {
    symbol: "ETHUSDT",
    chandelierAtrMult: 2.5,
    breakevenR: 1.5,
    trailingEntryOffsetPct: 0.002,
    source: "default",
  },
  {
    symbol: "SOLUSDT",
    chandelierAtrMult: 3.2,
    breakevenR: 1.2,
    trailingEntryOffsetPct: 0.005,
    source: "default",
  },
];

let offlineReconciliationState: ReconciliationStatus = {
  ...INITIAL_RECONCILIATION_STATUS,
};

let offlineV3Profiles: V3SymbolProfile[] = INITIAL_V3_SYMBOL_PROFILES.map((p) => ({
  ...p,
}));

export function getOfflineReconciliationStatus(): ReconciliationStatus {
  return {
    ...offlineReconciliationState,
    matched: offlineExecutionStore.openPositions.length,
  };
}

export function runOfflineReconciliation(): ReconciliationStatus {
  offlineReconciliationState = {
    ...offlineReconciliationState,
    dataSource: "snapshot",
    status: "ok",
    lastRunAt: new Date().toISOString(),
    totalRuns: offlineReconciliationState.totalRuns + 1,
    matched: offlineExecutionStore.openPositions.length,
    externalFills: 0,
    orphanCanceled: 0,
    driftHealed: 0,
    lastError: null,
  };
  return { ...offlineReconciliationState };
}

export function getOfflineV3Profiles(): V3SymbolProfile[] {
  return offlineV3Profiles.map((p) => ({ ...p }));
}

export function updateOfflineV3Profile(
  symbol: string,
  patch: Partial<V3SymbolProfile>
): V3SymbolProfile {
  const clean = symbol.trim().toUpperCase();
  const idx = offlineV3Profiles.findIndex((p) => p.symbol === clean);
  const base =
    idx >= 0
      ? offlineV3Profiles[idx]
      : {
          ...INITIAL_V3_SYMBOL_PROFILES[0],
          symbol: clean,
        };
  const updated: V3SymbolProfile = {
    ...base,
    ...patch,
    symbol: clean,
    source: "sqlite",
  };
  if (idx >= 0) {
    offlineV3Profiles[idx] = updated;
  } else {
    offlineV3Profiles = [...offlineV3Profiles, updated];
  }
  return updated;
}
