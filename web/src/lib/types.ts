export type ViewId = "scanner" | "inspector" | "backtest" | "telemetry";

export type SymbolTicker = "BTCUSDT" | "ETHUSDT" | "SOLUSDT";

export type SignalDirection = "LONG" | "SHORT";

export type ZigZagLabel = "HH" | "LH" | "LL" | "HL";

export type StrategyVersion = "v1" | "v2";

export type EvaluationSourceMode = "live" | "deterministic_fallback";

export interface FibLevels {
  "0.0": number;
  "0.382": number;
  "0.500": number;
  "0.618": number;
  "0.786": number;
  "1.000": number;
  "1.272": number;
}

export interface ScannerSignal {
  id: string;
  time: string;
  symbol: string;
  period: string;
  direction: SignalDirection;
  pattern: "HH-LH-HH" | "LL-LH-LL";
  price: number;
  stopLoss: number;
  takeProfit: number;
  rrRatio: number;
  volume24h: number;
  chainValidated: boolean;
  confluenceScore: number;
  fibLevels: FibLevels;
}

export interface EvaluateSignalRequestPayload {
  symbol: string;
  direction?: SignalDirection;
  period?: string;
  price?: number;
  stop_loss?: number;
  take_profit?: number;
  risk_reward?: number;
  pattern?: string;
  reason?: string;
  fib_levels?: Partial<FibLevels> | Record<string, number>;
  mtf_aligned?: boolean;
  htf_period?: string;
}

export interface GeminiConfluenceAssessment {
  symbol: string;
  model: string;
  evaluatedAt: string;
  direction: SignalDirection;
  pattern: string;
  confidence: number;
  structuralVerdict: "CONFIRMED" | "WATCH" | "REJECTED";
  mode: EvaluationSourceMode;
  dataSource: "live" | "snapshot";
  mtfAligned: boolean;
  htfPeriod?: string;
  chainSteps: {
    step: string;
    mustTouch: string;
    mustNotTouch: string | null;
    passed: boolean;
    note: string;
  }[];
  summary: string;
  riskNote: string;
}

export interface InspectorCandlePoint {
  bar: number;
  time: string;
  close: number;
  high: number;
  low: number;
  zigzagPrice: number | null;
  zigzagLabel: ZigZagLabel | null;
}

export interface InspectorSnapshot {
  symbol: SymbolTicker;
  timeframe: string;
  direction: SignalDirection;
  pattern: "HH-LH-HH" | "LL-LH-LL";
  markPrice: number;
  anchorA: number;
  anchorX: number;
  anchorB: number;
  zigzagPeriod: number;
  fibLevels: FibLevels;
  series: InspectorCandlePoint[];
}

export interface BacktestEquityPoint {
  tradeIndex: number;
  date: string;
  nonRepaintingEquity: number;
  drawdownPct: number;
  naiveEquity?: number;
}

export interface BacktestTradeRecord {
  id: string;
  closedAt: string;
  symbol: string;
  direction: SignalDirection;
  pattern: string;
  entryPrice: number;
  exitPrice: number;
  confirmationLagBars: number;
  rMultiple: number;
  netPnlUsd: number;
  netPnlPct: number;
  outcome: "WIN" | "LOSS";
  exitReason?: string;
}

export interface BacktestRequestPayload {
  symbol: string;
  period?: string;
  htf_period?: string | null;
  zigzag_period: number;
  fee_bps: number;
  slippage_bps?: number;
  strategy_version: StrategyVersion;
  mtf_enabled: boolean;
  trailing_stop_enabled: boolean;
  candle_count?: number;
  use_synthetic?: boolean;
}

export interface BacktestSummary {
  symbol: string;
  strategyVersion: StrategyVersion;
  mtfEnabled: boolean;
  trailingStop: boolean;
  dataSource: "live" | "snapshot";
  windowLabel: string;
  confirmationLagBars: number;
  feeBps: number;
  slippageBps: number;
  totalTrades: number;
  winningTrades: number;
  losingTrades: number;
  longWinRate: number;
  shortWinRate: number;
  overallWinRate: number;
  profitFactor: number;
  sharpeRatio: number;
  maxDrawdownPct: number;
  netReturnPct: number;
  totalFees: number;
  equityCurve: BacktestEquityPoint[];
  trades: BacktestTradeRecord[];
}

export interface WalkForwardRequestPayload {
  symbol: string;
  period?: string;
  htf_period?: string | null;
  zigzag_period?: number;
  zigzag_candidates?: number[];
  fee_bps?: number;
  slippage_bps?: number;
  strategy_version: StrategyVersion;
  mtf_enabled: boolean;
  trailing_stop_enabled: boolean;
  candle_count?: number;
  n_splits?: number;
  use_synthetic?: boolean;
}

export interface WalkForwardSensitivityCell {
  zigzagPeriod: number;
  feeBps: number;
  totalReturnPct: number;
  sharpeRatio: number;
  profitFactor: number;
  maxDrawdownPct: number;
  winRatePct: number;
  totalTrades: number;
  finalEquity: number;
  totalFees: number;
}

export interface WalkForwardPeriodPlateauStat {
  zigzagPeriod: number;
  meanReturnPct: number;
  meanSharpeRatio: number;
  meanMaxDrawdownPct: number;
  meanTrades: number;
  positiveFeeCells: number;
  totalFeeCells: number;
  plateauScore: number;
}

export interface WalkForwardFoldMetrics {
  totalReturnPct: number;
  sharpeRatio: number;
  maxDrawdownPct: number;
  profitFactor: number;
  winRatePct: number;
  totalTrades: number;
}

export interface WalkForwardFold {
  foldIndex: number;
  isRange: [number, number];
  oosRange: [number, number];
  isBars: number;
  oosBars: number;
  selectedZigzagPeriod: number;
  isMetrics: WalkForwardFoldMetrics;
  oosMetrics: WalkForwardFoldMetrics;
}

export interface WalkForwardOosSummary {
  initialCapital: number;
  finalEquity: number;
  totalReturnPct: number;
  totalTrades: number;
  winningTrades: number;
  losingTrades: number;
  winRatePct: number;
  maxDrawdownPct: number;
  profitFactor: number;
  sharpeRatio: number;
  totalFees: number;
  nFolds: number;
  foldsPositiveOos: number;
  selectedZigzagPeriods: number[];
}

export interface WalkForwardSuiteResult {
  symbol: string;
  strategyVersion: StrategyVersion;
  mtfEnabled: boolean;
  trailingStop: boolean;
  dataSource: "live" | "snapshot";
  recommendedZigzagPeriod: number;
  stabilityRatio: number;
  zigzagPeriods: number[];
  feeBpsGrid: number[];
  cells: WalkForwardSensitivityCell[];
  bestCell: WalkForwardSensitivityCell;
  plateauSummary: {
    bestPlateauPeriod: number;
    profitableCells: number;
    totalCells: number;
    profitableCellRatio: number;
    byZigzagPeriod: WalkForwardPeriodPlateauStat[];
  };
  folds: WalkForwardFold[];
  oosSummary: WalkForwardOosSummary;
}

export interface ScannerStatus {
  status: "running" | "waiting" | "stopped";
  totalSymbols: number;
  scannedSymbols: number;
  activeSignals24h: number;
  avgRrRatio: number;
  backtestProfitFactor: number;
  scanCycleLatencyMs: number;
  currentSymbol: string;
  currentPeriod: string;
  lastScanAt: string;
}

export interface ScannerSettings {
  parity: string;
  min_leverage: number;
  min_volume: number;
  max_volume: number;
  zigzag_period: number;
  period_1: string;
  period_2: string;
  wait_time: number;
  telegram_alerts_enabled: boolean;
  non_repainting_confirmation: boolean;
  mtf_enabled: boolean;
  ws_trigger_enabled: boolean;
  trailing_stop_enabled: boolean;
  strategy_version: StrategyVersion;
}

export interface StreamStatus {
  endpoint: string;
  protocol: string;
  state: "CONNECTED" | "RECONNECTING" | "DISCONNECTED";
  heartbeatIntervalSec: number;
  lastPongAgoSec: number;
  pongRttMs: number;
  reconnects24h: number;
  subscribedTopics: string[];
  rateLimitHeadroomPct: number;
  confirmedBarsReceived: number;
  wsTriggeredScans: number;
}

export interface PrometheusMetricRow {
  name: string;
  type: "counter" | "gauge" | "histogram";
  value: number;
  unit: string;
  help: string;
}

export interface SecurityGuardCheck {
  id: string;
  control: string;
  status: "PASS" | "WARN";
  detail: string;
}

export interface TelemetrySnapshot {
  metricsEndpoint: string;
  uptimeSeconds: number;
  pythonRuntime: string;
  metrics: PrometheusMetricRow[];
  securityGuards: SecurityGuardCheck[];
}

export interface ControlPlaneSnapshot {
  dataSource: "live" | "snapshot";
  status: ScannerStatus;
  signals: ScannerSignal[];
  settings: ScannerSettings;
  stream: StreamStatus;
  telemetry: TelemetrySnapshot;
}
