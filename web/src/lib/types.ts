export type ViewId = "scanner" | "inspector" | "backtest" | "telemetry";

export type SymbolTicker = "BTCUSDT" | "ETHUSDT" | "SOLUSDT";

export type SignalDirection = "LONG" | "SHORT";

export type ZigZagLabel = "HH" | "LH" | "LL" | "HL";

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

export interface GeminiConfluenceAssessment {
  symbol: SymbolTicker;
  model: "gemini-3.8-flash";
  evaluatedAt: string;
  direction: SignalDirection;
  pattern: "HH-LH-HH" | "LL-LH-LL";
  confidence: number;
  structuralVerdict: "CONFIRMED" | "WATCH" | "REJECTED";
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
  naiveEquity: number;
}

export interface BacktestTradeRecord {
  id: string;
  closedAt: string;
  symbol: string;
  direction: SignalDirection;
  pattern: "HH-LH-HH" | "LL-LH-LL";
  entryPrice: number;
  exitPrice: number;
  confirmationLagBars: number;
  rMultiple: number;
  netPnlUsd: number;
  netPnlPct: number;
  outcome: "WIN" | "LOSS";
}

export interface BacktestSummary {
  windowLabel: string;
  confirmationLagBars: number;
  feeBps: number;
  slippageBps: number;
  totalTrades: number;
  longWinRate: number;
  shortWinRate: number;
  overallWinRate: number;
  profitFactor: number;
  maxDrawdownPct: number;
  netReturnPct: number;
  equityCurve: BacktestEquityPoint[];
  trades: BacktestTradeRecord[];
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
