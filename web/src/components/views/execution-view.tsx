"use client";

import * as React from "react";
import {
  Activity,
  AlertTriangle,
  ArrowLeftRight,
  CheckCircle2,
  KeyRound,
  Layers,
  Loader2,
  Lock,
  Radio,
  RefreshCw,
  Save,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  XCircle,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  cancelExecutionOrder,
  controlPrivateStream,
  fetchExecutionSnapshot,
  fetchPrivateStreamStatus,
  fetchReconciliationStatus,
  fetchV3SymbolProfiles,
  flattenExecutionPositions,
  submitExecutionOrder,
  triggerExecutionReconcile,
  updateV3SymbolProfile,
} from "@/lib/api-client";
import {
  INITIAL_EXECUTION_STATUS,
  INITIAL_EXECUTION_STREAM_EVENTS,
  INITIAL_PRIVATE_STREAM_STATUS,
  INITIAL_RECONCILIATION_STATUS,
  INITIAL_V3_SYMBOL_PROFILES,
} from "@/lib/demo-data";
import type {
  ExecutionMarketType,
  ExecutionOrder,
  ExecutionOrderStatus,
  ExecutionPosition,
  ExecutionStatus,
  ExecutionStreamEvent,
  ExecutionStreamEventType,
  PrivateStreamStatus,
  ReconciliationStatus,
  RoutedSignalDraft,
  SignalDirection,
  V3SymbolProfile,
} from "@/lib/types";
import { cn, formatPrice } from "@/lib/utils";

interface ExecutionViewProps {
  routedSignal?: RoutedSignalDraft | null;
  onClearRoutedSignal?: () => void;
  executionEvents?: ExecutionStreamEvent[];
  latestReconcile?: Partial<ReconciliationStatus> | null;
  onExecutionEvent?: (event: ExecutionStreamEvent) => void;
}

function generateClientOrderId(): string {
  const rand = Math.random().toString(16).slice(2, 10);
  return `bsb-${Date.now().toString(36).slice(-4)}-${rand}`;
}

function orderStatusBadgeVariant(
  status: ExecutionOrderStatus
): "long" | "short" | "warning" | "outline" {
  switch (status) {
    case "FILLED":
      return "long";
    case "OPEN":
      return "warning";
    case "NEW":
      return "outline";
    case "CANCELED":
      return "short";
  }
}

function streamEventBadgeVariant(
  eventType: ExecutionStreamEventType
): "long" | "short" | "warning" | "outline" {
  switch (eventType) {
    case "order_filled":
      return "long";
    case "stop_triggered":
      return "short";
    case "order_updated":
      return "warning";
    case "reconciliation_completed":
      return "outline";
  }
}

function streamEventLabel(eventType: ExecutionStreamEventType): string {
  switch (eventType) {
    case "order_filled":
      return "FILLED";
    case "stop_triggered":
      return "STOP";
    case "order_updated":
      return "UPDATED";
    case "reconciliation_completed":
      return "RECONCILED";
  }
}

export function ExecutionView({
  routedSignal,
  onClearRoutedSignal,
  executionEvents,
  latestReconcile,
  onExecutionEvent,
}: ExecutionViewProps) {
  const [execution, setExecution] = React.useState<ExecutionStatus>(
    INITIAL_EXECUTION_STATUS
  );
  const [loadingSnapshot, setLoadingSnapshot] = React.useState(true);
  const [privateStream, setPrivateStream] = React.useState<PrivateStreamStatus>(
    INITIAL_PRIVATE_STREAM_STATUS
  );
  const [reconciliation, setReconciliation] =
    React.useState<ReconciliationStatus>(INITIAL_RECONCILIATION_STATUS);
  const [v3Profiles, setV3Profiles] = React.useState<V3SymbolProfile[]>(
    INITIAL_V3_SYMBOL_PROFILES
  );
  const [reconciling, setReconciling] = React.useState(false);
  const [togglingPrivateWs, setTogglingPrivateWs] = React.useState(false);
  const [savingProfileSymbol, setSavingProfileSymbol] = React.useState<
    string | null
  >(null);
  const [profileNotice, setProfileNotice] = React.useState<string | null>(null);

  const [selectedExchange, setSelectedExchange] = React.useState<string>("bybit");
  const [customExchangeInput, setCustomExchangeInput] = React.useState<string>("");
  const [marketType, setMarketType] =
    React.useState<ExecutionMarketType>("swap");

  // Bracket Order Ticket form state
  const [symbol, setSymbol] = React.useState<string>("BTCUSDT");
  const [direction, setDirection] = React.useState<SignalDirection>("LONG");
  const [orderType, setOrderType] = React.useState<"market" | "limit">("market");
  const [notionalUsd, setNotionalUsd] = React.useState<string>("500");
  const [entryPrice, setEntryPrice] = React.useState<string>("96420.5");
  const [stopLoss, setStopLoss] = React.useState<string>("94810");
  const [takeProfit, setTakeProfit] = React.useState<string>("99380");
  const [clientOrderId, setClientOrderId] = React.useState<string>(() =>
    generateClientOrderId()
  );
  const [ledgerFilter, setLedgerFilter] = React.useState<
    "ALL" | ExecutionOrderStatus
  >("ALL");

  const [submitting, setSubmitting] = React.useState(false);
  const [flattening, setFlattening] = React.useState(false);
  const [cancelingId, setCancelingId] = React.useState<string | null>(null);
  const [feedback, setFeedback] = React.useState<{
    kind: "success" | "error" | "info";
    text: string;
  } | null>(null);
  const [formError, setFormError] = React.useState<string | null>(null);

  const ticketHeadingId = React.useId();
  const customExchangeId = React.useId();
  const symbolInputId = React.useId();
  const symbolDatalistId = React.useId();
  const notionalInputId = React.useId();
  const entryInputId = React.useId();
  const slInputId = React.useId();
  const tpInputId = React.useId();
  const cidInputId = React.useId();
  const ticketErrorId = React.useId();

  const refreshExecution = React.useCallback(async () => {
    const [next, nextPrivate, nextRecon] = await Promise.all([
      fetchExecutionSnapshot(),
      fetchPrivateStreamStatus(),
      fetchReconciliationStatus(),
    ]);
    setExecution(next);
    setPrivateStream(nextPrivate);
    setReconciliation(nextRecon);
    setLoadingSnapshot(false);
  }, []);

  React.useEffect(() => {
    let active = true;
    Promise.all([
      fetchExecutionSnapshot(),
      fetchPrivateStreamStatus(),
      fetchReconciliationStatus(),
      fetchV3SymbolProfiles(),
    ]).then(([next, nextPrivate, nextRecon, nextProfiles]) => {
      if (active) {
        setExecution(next);
        setPrivateStream(nextPrivate);
        setReconciliation(nextRecon);
        setV3Profiles(nextProfiles);
        setLoadingSnapshot(false);
      }
    });
    return () => {
      active = false;
    };
  }, []);

  React.useEffect(() => {
    if (!latestReconcile) return;
    setReconciliation((prev) => ({
      ...prev,
      ...latestReconcile,
    }));
  }, [latestReconcile]);

  // Pre-populate ticket when a signal is routed from ScannerView
  React.useEffect(() => {
    if (!routedSignal) return;
    setSymbol(routedSignal.symbol);
    setDirection(routedSignal.direction);
    setEntryPrice(String(routedSignal.entryPrice));
    setStopLoss(String(routedSignal.stopLoss));
    setTakeProfit(String(routedSignal.takeProfit));
    setClientOrderId(generateClientOrderId());
    setFormError(null);
    setFeedback({
      kind: "info",
      text: `Loaded ${routedSignal.symbol} ${routedSignal.direction} (${routedSignal.pattern} · ${routedSignal.period}) setup from Scanner.`,
    });
  }, [routedSignal]);

  const activeFeatured = execution.featuredExchanges.find(
    (ex) => ex.exchange === selectedExchange
  );

  const resolvedCcxtId = activeFeatured
    ? marketType === "swap"
      ? activeFeatured.swapCcxtId ?? activeFeatured.exchange
      : activeFeatured.spotCcxtId ?? activeFeatured.exchange
    : selectedExchange;

  const parsedNotional = Number(notionalUsd);
  const parsedEntry = Number(entryPrice);
  const parsedSl = Number(stopLoss);
  const parsedTp = Number(takeProfit);

  const estimatedQty =
    Number.isFinite(parsedNotional) &&
    parsedNotional > 0 &&
    Number.isFinite(parsedEntry) &&
    parsedEntry > 0
      ? parsedNotional / parsedEntry
      : null;

  const computedRr = React.useMemo(() => {
    if (
      !Number.isFinite(parsedEntry) ||
      !Number.isFinite(parsedSl) ||
      !Number.isFinite(parsedTp) ||
      parsedEntry <= 0 ||
      parsedSl <= 0 ||
      parsedTp <= 0
    ) {
      return null;
    }
    const risk = Math.abs(parsedEntry - parsedSl);
    const reward = Math.abs(parsedTp - parsedEntry);
    if (risk <= 0) return null;
    return reward / risk;
  }, [parsedEntry, parsedSl, parsedTp]);

  const spotShortBlocked = marketType === "spot" && direction === "SHORT";

  function handleApplyCustomExchange(e: React.FormEvent) {
    e.preventDefault();
    const cleaned = customExchangeInput.trim().toLowerCase();
    if (!cleaned) return;
    setSelectedExchange(cleaned);
    setFeedback({
      kind: "info",
      text: `Active CCXT execution target set to "${cleaned}" (${marketType}).`,
    });
  }

  async function handleSubmitOrder(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);
    setFeedback(null);

    const cleanSymbol = symbol.trim().toUpperCase();
    if (!cleanSymbol || !/^[A-Z0-9/:-]{3,24}$/.test(cleanSymbol)) {
      setFormError("Enter a valid symbol such as BTCUSDT or BTC/USDT:USDT.");
      return;
    }
    if (spotShortBlocked) {
      setFormError(
        "SHORT orders are blocked on Spot markets. Switch market type to Linear Futures (swap) or change side to LONG."
      );
      return;
    }
    if (!Number.isFinite(parsedNotional) || parsedNotional <= 0) {
      setFormError("Notional USD must be a positive number.");
      return;
    }
    if (orderType === "limit" && (!Number.isFinite(parsedEntry) || parsedEntry <= 0)) {
      setFormError("Limit orders require a valid positive entry price.");
      return;
    }

    setSubmitting(true);
    try {
      const result = await submitExecutionOrder({
        symbol: cleanSymbol,
        direction,
        exchange: selectedExchange,
        market_type: marketType,
        order_type: orderType,
        notional_usd: parsedNotional,
        entry_price:
          Number.isFinite(parsedEntry) && parsedEntry > 0
            ? parsedEntry
            : undefined,
        stop_loss:
          Number.isFinite(parsedSl) && parsedSl > 0 ? parsedSl : undefined,
        take_profit:
          Number.isFinite(parsedTp) && parsedTp > 0 ? parsedTp : undefined,
        client_order_id: clientOrderId.trim() || undefined,
        leverage: marketType === "swap" ? 5 : 1,
        reason: routedSignal
          ? `routed_signal:${routedSignal.pattern}`
          : "manual_ticket",
      });

      setExecution((prev) => {
        const dedupedOrders = prev.recentOrders.filter(
          (o) => o.clientOrderId !== result.clientOrderId
        );
        const nextOrders = [result, ...dedupedOrders].slice(0, 50);
        let nextPositions = prev.openPositions;
        if (result.status === "FILLED") {
          const posKey = `${result.mode}:${result.exchange}:${result.marketType}:${result.symbol}:${result.direction}`;
          const newPos: ExecutionPosition = {
            positionKey: posKey,
            exchange: result.exchange,
            ccxtExchangeId: result.ccxtExchangeId,
            marketType: result.marketType,
            mode: result.mode,
            symbol: result.symbol,
            ccxtSymbol: result.ccxtSymbol,
            direction: result.direction,
            status: "OPEN",
            quantity: result.quantity,
            entryPrice: result.executedPrice ?? result.entryPrice ?? parsedEntry,
            notionalUsd: result.notionalUsd ?? parsedNotional,
            unrealizedPnlUsd: 0,
            stopLoss: result.stopLoss,
            takeProfit: result.takeProfit,
            leverage: result.leverage,
            clientOrderId: result.clientOrderId,
            openedAt: result.createdAt,
          };
          nextPositions = [
            newPos,
            ...prev.openPositions.filter((p) => p.positionKey !== posKey),
          ];
        }
        return {
          ...prev,
          openPositions: nextPositions,
          openPositionsCount: nextPositions.length,
          recentOrders: nextOrders,
        };
      });

      setFeedback({
        kind: "success",
        text: result.idempotentReplay
          ? `Idempotent replay matched ${result.clientOrderId} (${result.status}).`
          : `Submitted ${result.symbol} ${result.direction} via ${result.ccxtExchangeId} (${result.status}).`,
      });
      if (!result.idempotentReplay) {
        setClientOrderId(generateClientOrderId());
      }
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : "Order submission failed.";
      setFormError(msg);
      setFeedback({ kind: "error", text: msg });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCancelOrder(cid: string) {
    setCancelingId(cid);
    try {
      const updated = await cancelExecutionOrder(cid);
      setExecution((prev) => ({
        ...prev,
        recentOrders: prev.recentOrders.map((o) =>
          o.clientOrderId === cid ? updated : o
        ),
      }));
      setFeedback({
        kind: "info",
        text: `Order ${cid} transitioned to CANCELED.`,
      });
    } finally {
      setCancelingId(null);
    }
  }

  async function handleFlattenPositions(targetSymbol?: string) {
    setFlattening(true);
    try {
      const res = await flattenExecutionPositions(
        targetSymbol ? { symbol: targetSymbol } : {}
      );
      await refreshExecution();
      setFeedback({
        kind: "info",
        text:
          res.closedCount > 0
            ? `Flattened ${res.closedCount} open position${
                res.closedCount === 1 ? "" : "s"
              }.`
            : "No matching open positions to flatten.",
      });
    } finally {
      setFlattening(false);
    }
  }

  async function handleReconcileNow() {
    setReconciling(true);
    try {
      const summary = await triggerExecutionReconcile();
      setReconciliation(summary);
      if (summary.dataSource === "snapshot" && onExecutionEvent) {
        onExecutionEvent({
          id: `recon-${Date.now()}`,
          eventType: "reconciliation_completed",
          symbol: "ALL",
          orderId: null,
          clientOrderId: null,
          side: null,
          orderStatus: summary.status,
          stopOrderType: null,
          execPrice: null,
          execQty: null,
          closedPnl: null,
          matchedOrder: false,
          timestamp: summary.lastRunAt || new Date().toISOString(),
          message: `Matched ${summary.matched} · ${summary.externalFills} external fills · ${summary.orphanCanceled} orphan canceled · ${summary.driftHealed} drift healed`,
        });
      }
      await refreshExecution();
      setFeedback({
        kind: "info",
        text: `Reconciliation complete: ${summary.matched} matched, ${summary.externalFills} external fills, ${summary.orphanCanceled} orphan canceled, ${summary.driftHealed} drift healed.`,
      });
    } finally {
      setReconciling(false);
    }
  }

  async function handleTogglePrivateStream() {
    setTogglingPrivateWs(true);
    try {
      const action = privateStream.connected ? "stop" : "start";
      const next = await controlPrivateStream(action);
      setPrivateStream(next);
      setFeedback({
        kind: next.lastError ? "error" : "info",
        text: next.lastError
          ? `Private WS: ${next.lastError}`
          : `Private WS ${next.state.toLowerCase()} (${next.endpoint}).`,
      });
    } finally {
      setTogglingPrivateWs(false);
    }
  }

  function updateLocalProfileField<K extends keyof V3SymbolProfile>(
    symbolKey: string,
    field: K,
    value: V3SymbolProfile[K]
  ) {
    setV3Profiles((prev) =>
      prev.map((item) =>
        item.symbol === symbolKey ? { ...item, [field]: value } : item
      )
    );
  }

  async function handleSaveV3Profile(profile: V3SymbolProfile) {
    setSavingProfileSymbol(profile.symbol);
    setProfileNotice(null);
    try {
      const updated = await updateV3SymbolProfile(profile.symbol, {
        breakevenR: profile.breakevenR,
        chandelierAtrMult: profile.chandelierAtrMult,
        trailingEntryOffsetPct: profile.trailingEntryOffsetPct,
      });
      setV3Profiles((prev) =>
        prev.map((item) => (item.symbol === updated.symbol ? updated : item))
      );
      setProfileNotice(`Saved v3 tuning profile for ${updated.symbol} (${updated.source}).`);
    } finally {
      setSavingProfileSymbol(null);
    }
  }

  const liveEvents = executionEvents ?? INITIAL_EXECUTION_STREAM_EVENTS;

  const filteredOrders = React.useMemo(() => {
    if (ledgerFilter === "ALL") return execution.recentOrders;
    return execution.recentOrders.filter((o) => o.status === ledgerFilter);
  }, [execution.recentOrders, ledgerFilter]);

  const orderCounts = React.useMemo(() => {
    const counts: Record<"ALL" | ExecutionOrderStatus, number> = {
      ALL: execution.recentOrders.length,
      NEW: 0,
      OPEN: 0,
      FILLED: 0,
      CANCELED: 0,
    };
    for (const order of execution.recentOrders) {
      counts[order.status] += 1;
    }
    return counts;
  }, [execution.recentOrders]);

  const isLiveGuarded = execution.executionMode === "live";

  return (
    <div data-testid="view-execution" className="space-y-4">
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <Card className="xl:col-span-8">
          <CardHeader className="flex flex-col gap-3 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <CardTitle className="flex items-center gap-1.5">
                <Layers className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                <span>Multi-Exchange CCXT Execution Router</span>
              </CardTitle>
              <CardDescription>
                Select one of 8 featured venues or enter any of{" "}
                {execution.totalCcxtExchanges} supported CCXT exchange identifiers.
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge
                variant={isLiveGuarded ? "short" : "long"}
                data-testid="execution-mode-badge"
              >
                {isLiveGuarded ? "LIVE GUARDED" : "PAPER DRY-RUN"}
              </Badge>
              <Badge variant="outline" className="font-mono">
                {execution.totalCcxtExchanges} CCXT Venues
              </Badge>
              <div
                role="group"
                aria-label="Market type toggle"
                className="inline-flex items-center rounded-md border border-border bg-background p-0.5"
              >
                <Button
                  size="xs"
                  variant={marketType === "swap" ? "secondary" : "ghost"}
                  data-testid="btn-market-swap"
                  onClick={() => setMarketType("swap")}
                  className={cn(
                    "h-7 px-2.5 text-[11px]",
                    marketType === "swap" && "font-semibold text-foreground"
                  )}
                >
                  swap · Linear Futures
                </Button>
                <Button
                  size="xs"
                  variant={marketType === "spot" ? "secondary" : "ghost"}
                  data-testid="btn-market-spot"
                  onClick={() => setMarketType("spot")}
                  className={cn(
                    "h-7 px-2.5 text-[11px]",
                    marketType === "spot" && "font-semibold text-foreground"
                  )}
                >
                  spot · Spot Market
                </Button>
              </div>
            </div>
          </CardHeader>

          <CardContent className="space-y-4 pt-4">
            <div
              role="radiogroup"
              aria-label="Featured execution exchanges"
              className="grid grid-cols-2 gap-2.5 sm:grid-cols-4"
            >
              {execution.featuredExchanges.map((ex) => {
                const isSelected = selectedExchange === ex.exchange;
                const ccxtTarget =
                  marketType === "swap"
                    ? ex.swapCcxtId ?? ex.exchange
                    : ex.spotCcxtId ?? ex.exchange;
                return (
                  <button
                    key={ex.exchange}
                    type="button"
                    role="radio"
                    aria-checked={isSelected}
                    data-testid={`exchange-card-${ex.exchange}`}
                    onClick={() => setSelectedExchange(ex.exchange)}
                    className={cn(
                      "flex flex-col items-start justify-between gap-2 rounded-lg border p-3 text-left transition-colors cursor-pointer",
                      isSelected
                        ? "border-foreground/50 bg-accent text-foreground"
                        : "border-border bg-background/60 text-foreground hover:bg-muted/50"
                    )}
                  >
                    <div className="flex w-full items-center justify-between gap-1">
                      <span className="text-xs font-semibold tracking-tight">
                        {ex.displayName}
                      </span>
                      <span className="font-mono text-[10px] text-muted-foreground">
                        {ex.defaultQuote}
                      </span>
                    </div>
                    <div className="flex w-full flex-wrap items-center justify-between gap-1">
                      <span className="font-mono text-[10px] text-muted-foreground">
                        {ccxtTarget}
                      </span>
                      <div className="flex items-center gap-1">
                        {ex.requiresPassword ? (
                          <KeyRound
                            className="h-3 w-3 text-amber-500"
                            aria-label="Requires API passphrase"
                          />
                        ) : null}
                        <Badge
                          variant={ex.credentialsConfigured ? "long" : "outline"}
                          className="px-1.5 py-0 text-[10px]"
                        >
                          {ex.credentialsConfigured
                            ? ex.sandboxConfigured
                              ? "Testnet"
                              : "API Ready"
                            : "Paper"}
                        </Badge>
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>

            <form
              onSubmit={handleApplyCustomExchange}
              className="flex flex-col gap-2 rounded-md border border-border bg-background/50 p-3 sm:flex-row sm:items-end"
            >
              <div className="flex-1 space-y-1">
                <label
                  htmlFor={customExchangeId}
                  className="block text-[11px] font-medium text-muted-foreground"
                >
                  Custom CCXT Exchange ID (from {execution.totalCcxtExchanges} supported venues)
                </label>
                <input
                  id={customExchangeId}
                  name="custom_exchange_id"
                  type="text"
                  value={customExchangeInput}
                  onChange={(e) => setCustomExchangeInput(e.target.value)}
                  placeholder="e.g. kraken, deribit, coinbase, bingx"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  data-testid="input-custom-exchange"
                  className="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs text-foreground placeholder:text-muted-foreground focus-visible:outline-2 focus-visible:outline-ring"
                />
              </div>
              <div className="flex items-center gap-2">
                <Button
                  type="submit"
                  size="sm"
                  variant="secondary"
                  data-testid="btn-apply-custom-exchange"
                >
                  Use CCXT ID
                </Button>
                <Badge variant="outline" className="h-8 font-mono text-[11px]">
                  Active: {resolvedCcxtId} ({marketType})
                </Badge>
              </div>
            </form>
          </CardContent>
        </Card>

        <Card className="xl:col-span-4" data-testid="card-risk-guardrails">
          <CardHeader className="border-b border-border pb-4">
            <div className="flex items-center justify-between gap-2">
              <CardTitle className="flex items-center gap-1.5">
                {execution.circuitBreakerTripped ? (
                  <ShieldAlert className="h-4 w-4 text-rose-500" aria-hidden="true" />
                ) : (
                  <ShieldCheck className="h-4 w-4 text-emerald-500" aria-hidden="true" />
                )}
                <span>RiskGuard &amp; Safety Lock</span>
              </CardTitle>
              <Badge
                variant={execution.liveTradingConfirmed ? "warning" : "long"}
              >
                {execution.liveTradingConfirmed ? "LIVE ARMED" : "PAPER LOCKED"}
              </Badge>
            </div>
            <CardDescription>
              Pre-trade sizing limits, daily loss circuit breaker, and triple live gate.
            </CardDescription>
          </CardHeader>
          <CardContent className="pt-3">
            <div className="space-y-0 text-xs">
              <div className="flex items-center justify-between py-2">
                <span className="text-muted-foreground">max_open_positions</span>
                <span className="font-mono font-semibold tabular-nums-data">
                  {execution.openPositionsCount} / {execution.maxOpenPositions}
                </span>
              </div>
              <Separator />
              <div className="flex items-center justify-between py-2">
                <span className="text-muted-foreground">max_notional_usd</span>
                <span className="font-mono font-semibold tabular-nums-data">
                  ${execution.maxNotionalUsd.toLocaleString("en-US")}
                </span>
              </div>
              <Separator />
              <div className="flex items-center justify-between py-2">
                <span className="text-muted-foreground">max_daily_loss_usd</span>
                <span className="font-mono font-semibold tabular-nums-data">
                  ${execution.maxDailyLossUsd.toLocaleString("en-US")}
                </span>
              </div>
              <Separator />
              <div className="flex items-center justify-between py-2">
                <span className="text-muted-foreground">Daily Realized PnL</span>
                <span
                  className={cn(
                    "font-mono font-semibold tabular-nums-data",
                    execution.dailyRealizedPnlUsd >= 0
                      ? "text-emerald-600 dark:text-emerald-400"
                      : "text-rose-600 dark:text-rose-400"
                  )}
                >
                  {execution.dailyRealizedPnlUsd >= 0 ? "+" : "-"}$
                  {Math.abs(execution.dailyRealizedPnlUsd).toFixed(2)}
                </span>
              </div>
              <Separator />
              <div className="flex items-center justify-between py-2">
                <span className="text-muted-foreground">
                  LIVE_TRADING_CONFIRMED
                </span>
                <span className="inline-flex items-center gap-1 font-mono font-semibold">
                  <Lock className="h-3 w-3 text-muted-foreground" aria-hidden="true" />
                  {execution.liveTradingConfirmed ? "true" : "false"}
                </span>
              </div>
              <Separator />
              <div className="flex items-center justify-between pt-2.5 text-[11px] text-muted-foreground">
                <span>Max Risk / Trade</span>
                <span className="font-mono">
                  {execution.maxRiskPerTradePct.toFixed(2)}% equity
                </span>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex flex-col gap-2 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle id={ticketHeadingId} className="flex items-center gap-1.5">
              <ArrowLeftRight className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
              <span>Idempotent Bracket Order Ticket</span>
            </CardTitle>
            <CardDescription>
              Routes entry + protective Stop-Loss / Take-Profit brackets to{" "}
              <span className="font-mono">{resolvedCcxtId}</span> ({marketType}) with client-side deduplication.
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {routedSignal ? (
              <Badge variant="long" className="gap-1.5">
                <Sparkles className="h-3 w-3" aria-hidden="true" />
                <span>
                  Signal: {routedSignal.symbol} {routedSignal.direction}
                </span>
                {onClearRoutedSignal ? (
                  <button
                    type="button"
                    onClick={onClearRoutedSignal}
                    aria-label="Clear routed signal banner"
                    className="ml-1 underline underline-offset-2 cursor-pointer"
                  >
                    Clear
                  </button>
                ) : null}
              </Badge>
            ) : null}
            <Button
              type="button"
              size="sm"
              variant="outline"
              data-testid="btn-flatten-positions"
              disabled={flattening || execution.openPositions.length === 0}
              onClick={() => handleFlattenPositions()}
              className="text-rose-600 hover:text-rose-600 dark:text-rose-400 dark:hover:text-rose-400"
            >
              {flattening ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              <span>
                {flattening ? "Flattening..." : "Flatten Positions"}
              </span>
            </Button>
          </div>
        </CardHeader>

        <CardContent className="pt-4">
          <form
            aria-labelledby={ticketHeadingId}
            onSubmit={handleSubmitOrder}
            className="space-y-4"
            noValidate
          >
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="space-y-1">
                <label
                  htmlFor={symbolInputId}
                  className="block text-[11px] font-medium text-muted-foreground"
                >
                  Symbol <span aria-hidden="true">*</span>
                </label>
                <input
                  id={symbolInputId}
                  name="symbol"
                  list={symbolDatalistId}
                  required
                  value={symbol}
                  onChange={(e) => setSymbol(e.target.value.toUpperCase())}
                  autoCorrect="off"
                  autoCapitalize="characters"
                  spellCheck={false}
                  data-testid="input-order-symbol"
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs text-foreground focus-visible:outline-2 focus-visible:outline-ring"
                />
                <datalist id={symbolDatalistId}>
                  <option value="BTCUSDT" />
                  <option value="ETHUSDT" />
                  <option value="SOLUSDT" />
                  <option value="AVAXUSDT" />
                  <option value="LINKUSDT" />
                  <option value="SUIUSDT" />
                  <option value="DOGEUSDT" />
                </datalist>
              </div>

              <div className="space-y-1">
                <span className="block text-[11px] font-medium text-muted-foreground">
                  Side / Direction
                </span>
                <div
                  role="group"
                  aria-label="Order direction"
                  className="inline-flex h-9 w-full items-center rounded-md border border-border bg-background p-0.5"
                >
                  {(["LONG", "SHORT"] as const).map((sideOption) => (
                    <Button
                      key={sideOption}
                      type="button"
                      size="xs"
                      variant={direction === sideOption ? "secondary" : "ghost"}
                      data-testid={`btn-side-${sideOption.toLowerCase()}`}
                      onClick={() => setDirection(sideOption)}
                      className={cn(
                        "h-full flex-1 font-mono text-xs",
                        direction === sideOption &&
                          (sideOption === "LONG"
                            ? "font-semibold text-emerald-600 dark:text-emerald-400"
                            : "font-semibold text-rose-600 dark:text-rose-400")
                      )}
                    >
                      {sideOption}
                    </Button>
                  ))}
                </div>
              </div>

              <div className="space-y-1">
                <span className="block text-[11px] font-medium text-muted-foreground">
                  Order Type
                </span>
                <div
                  role="group"
                  aria-label="Order execution type"
                  className="inline-flex h-9 w-full items-center rounded-md border border-border bg-background p-0.5"
                >
                  {(["market", "limit"] as const).map((typeOption) => (
                    <Button
                      key={typeOption}
                      type="button"
                      size="xs"
                      variant={orderType === typeOption ? "secondary" : "ghost"}
                      data-testid={`btn-order-type-${typeOption}`}
                      onClick={() => setOrderType(typeOption)}
                      className={cn(
                        "h-full flex-1 font-mono text-xs uppercase",
                        orderType === typeOption && "font-semibold text-foreground"
                      )}
                    >
                      {typeOption}
                    </Button>
                  ))}
                </div>
              </div>

              <div className="space-y-1">
                <label
                  htmlFor={notionalInputId}
                  className="block text-[11px] font-medium text-muted-foreground"
                >
                  Notional (USD) <span aria-hidden="true">*</span>
                </label>
                <input
                  id={notionalInputId}
                  name="notional_usd"
                  type="number"
                  min={10}
                  max={execution.maxNotionalUsd}
                  step="any"
                  required
                  value={notionalUsd}
                  onChange={(e) => setNotionalUsd(e.target.value)}
                  data-testid="input-notional-usd"
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs text-foreground tabular-nums-data focus-visible:outline-2 focus-visible:outline-ring"
                />
              </div>

              <div className="space-y-1">
                <label
                  htmlFor={entryInputId}
                  className="block text-[11px] font-medium text-muted-foreground"
                >
                  Entry Price {orderType === "limit" ? "(Required)" : "(Mark Ref)"}
                </label>
                <input
                  id={entryInputId}
                  name="entry_price"
                  type="number"
                  min={0.000001}
                  step="any"
                  required={orderType === "limit"}
                  value={entryPrice}
                  onChange={(e) => setEntryPrice(e.target.value)}
                  data-testid="input-entry-price"
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs text-foreground tabular-nums-data focus-visible:outline-2 focus-visible:outline-ring"
                />
              </div>

              <div className="space-y-1">
                <label
                  htmlFor={slInputId}
                  className="block text-[11px] font-medium text-muted-foreground"
                >
                  Stop-Loss (Bracket)
                </label>
                <input
                  id={slInputId}
                  name="stop_loss"
                  type="number"
                  min={0.000001}
                  step="any"
                  value={stopLoss}
                  onChange={(e) => setStopLoss(e.target.value)}
                  data-testid="input-stop-loss"
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs text-foreground tabular-nums-data focus-visible:outline-2 focus-visible:outline-ring"
                />
              </div>

              <div className="space-y-1">
                <label
                  htmlFor={tpInputId}
                  className="block text-[11px] font-medium text-muted-foreground"
                >
                  Take-Profit (Bracket)
                </label>
                <input
                  id={tpInputId}
                  name="take_profit"
                  type="number"
                  min={0.000001}
                  step="any"
                  value={takeProfit}
                  onChange={(e) => setTakeProfit(e.target.value)}
                  data-testid="input-take-profit"
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs text-foreground tabular-nums-data focus-visible:outline-2 focus-visible:outline-ring"
                />
              </div>

              <div className="space-y-1">
                <label
                  htmlFor={cidInputId}
                  className="block text-[11px] font-medium text-muted-foreground"
                >
                  Idempotent clientOrderId
                </label>
                <div className="flex items-center gap-1.5">
                  <input
                    id={cidInputId}
                    name="client_order_id"
                    type="text"
                    value={clientOrderId}
                    onChange={(e) => setClientOrderId(e.target.value)}
                    autoCorrect="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    data-testid="input-client-order-id"
                    className="h-9 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs text-foreground focus-visible:outline-2 focus-visible:outline-ring"
                  />
                  <Button
                    type="button"
                    size="icon"
                    variant="outline"
                    aria-label="Generate new idempotent clientOrderId"
                    onClick={() => setClientOrderId(generateClientOrderId())}
                    className="h-9 w-9 shrink-0"
                  >
                    <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                  </Button>
                </div>
              </div>
            </div>

            {spotShortBlocked ? (
              <div
                role="alert"
                className="flex items-center gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-300"
              >
                <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>
                  SHORT direction is blocked on Spot markets by RiskGuard. Switch to{" "}
                  <strong>swap · Linear Futures</strong> or pick LONG.
                </span>
              </div>
            ) : null}

            {formError ? (
              <div
                id={ticketErrorId}
                role="alert"
                className="flex items-center gap-2 rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-700 dark:text-rose-300"
              >
                <XCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{formError}</span>
              </div>
            ) : null}

            <div className="flex flex-col gap-3 rounded-md border border-border bg-background/50 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs">
                <div>
                  <span className="text-muted-foreground">Est. Size: </span>
                  <span className="font-mono font-semibold tabular-nums-data">
                    {estimatedQty !== null ? estimatedQty.toFixed(5) : "—"}
                  </span>
                </div>
                <div>
                  <span className="text-muted-foreground">Bracket R:R: </span>
                  <span className="font-mono font-semibold tabular-nums-data">
                    {computedRr !== null ? `${computedRr.toFixed(2)}R` : "—"}
                  </span>
                </div>
                <div>
                  <span className="text-muted-foreground">Route: </span>
                  <span className="font-mono font-semibold">
                    {resolvedCcxtId} · {marketType} ·{" "}
                    {isLiveGuarded ? "live" : "paper"}
                  </span>
                </div>
              </div>

              <Button
                type="submit"
                size="sm"
                data-testid="btn-submit-order"
                aria-busy={submitting}
                disabled={submitting}
              >
                {submitting ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                    <span>Routing Order...</span>
                  </>
                ) : (
                  <span>Submit Bracket Order</span>
                )}
              </Button>
            </div>

            {feedback && !formError ? (
              <div
                role="status"
                aria-live="polite"
                className={cn(
                  "flex items-center gap-2 rounded-md border px-3 py-2 text-xs",
                  feedback.kind === "success"
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                    : feedback.kind === "error"
                    ? "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300"
                    : "border-border bg-muted/50 text-foreground"
                )}
              >
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{feedback.text}</span>
              </div>
            ) : null}
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-col gap-2 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>Open Positions ({execution.openPositions.length})</CardTitle>
            <CardDescription>
              Active {isLiveGuarded ? "live" : "paper dry-run"} exposure across CCXT swap &amp; spot venues.
            </CardDescription>
          </div>
          <Button
            type="button"
            size="xs"
            variant="outline"
            onClick={refreshExecution}
            disabled={loadingSnapshot}
          >
            <RefreshCw className="h-3 w-3" aria-hidden="true" />
            <span>Refresh Ledger</span>
          </Button>
        </CardHeader>
        <CardContent className="px-0 pb-0">
          {execution.openPositions.length === 0 ? (
            <div className="px-5 py-8 text-center text-xs text-muted-foreground">
              No open execution positions. Submit a bracket order above to open a paper or guarded live position.
            </div>
          ) : (
            <Table
              responsiveStack
              containerLabel="Open execution positions"
            >
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>Symbol</TableHead>
                  <TableHead>Venue</TableHead>
                  <TableHead>Side</TableHead>
                  <TableHead className="text-right">Qty</TableHead>
                  <TableHead className="text-right">Entry</TableHead>
                  <TableHead className="text-right">Notional</TableHead>
                  <TableHead className="text-right">SL / TP</TableHead>
                  <TableHead className="text-right">Unrealized</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {execution.openPositions.map((pos) => (
                  <TableRow key={pos.positionKey}>
                    <th
                      scope="row"
                      className="px-3 py-2.5 text-left font-medium whitespace-nowrap"
                    >
                      <div className="flex items-center gap-1.5">
                        <span>{pos.symbol}</span>
                        <span className="font-mono text-[10px] font-normal text-muted-foreground">
                          {pos.ccxtSymbol}
                        </span>
                      </div>
                    </th>
                    <TableCell data-label="Venue" className="font-mono text-[11px]">
                      {pos.ccxtExchangeId} ({pos.marketType})
                    </TableCell>
                    <TableCell data-label="Side">
                      <Badge variant={pos.direction === "LONG" ? "long" : "short"}>
                        {pos.direction}
                      </Badge>
                    </TableCell>
                    <TableCell
                      data-label="Qty"
                      className="text-right font-mono tabular-nums-data"
                    >
                      {pos.quantity.toFixed(4)}
                    </TableCell>
                    <TableCell
                      data-label="Entry"
                      className="text-right font-mono tabular-nums-data"
                    >
                      ${formatPrice(pos.entryPrice)}
                    </TableCell>
                    <TableCell
                      data-label="Notional"
                      className="text-right font-mono tabular-nums-data"
                    >
                      ${pos.notionalUsd.toFixed(2)}
                    </TableCell>
                    <TableCell
                      data-label="SL / TP"
                      className="text-right font-mono text-[11px] tabular-nums-data"
                    >
                      <span className="text-rose-600 dark:text-rose-400">
                        {pos.stopLoss != null ? `$${formatPrice(pos.stopLoss)}` : "—"}
                      </span>{" "}
                      /{" "}
                      <span className="text-emerald-600 dark:text-emerald-400">
                        {pos.takeProfit != null ? `$${formatPrice(pos.takeProfit)}` : "—"}
                      </span>
                    </TableCell>
                    <TableCell
                      data-label="Unrealized"
                      className={cn(
                        "text-right font-mono tabular-nums-data",
                        pos.unrealizedPnlUsd >= 0
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-rose-600 dark:text-rose-400"
                      )}
                    >
                      {pos.unrealizedPnlUsd >= 0 ? "+" : "-"}$
                      {Math.abs(pos.unrealizedPnlUsd).toFixed(2)}
                    </TableCell>
                    <TableCell data-label="Action" className="text-right">
                      <Button
                        type="button"
                        size="xs"
                        variant="outline"
                        disabled={flattening}
                        onClick={() => handleFlattenPositions(pos.symbol)}
                      >
                        Close
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-col gap-3 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>Order State-Machine Ledger (NEW / OPEN / FILLED / CANCELED)</CardTitle>
            <CardDescription>
              Deterministic idempotent order audit trail with protective SL/TP bracket IDs.
            </CardDescription>
          </div>
          <div
            role="group"
            aria-label="Filter order ledger by state"
            className="inline-flex flex-wrap items-center rounded-md border border-border bg-background p-0.5"
          >
            {(["ALL", "NEW", "OPEN", "FILLED", "CANCELED"] as const).map(
              (st) => (
                <Button
                  key={st}
                  type="button"
                  size="xs"
                  variant={ledgerFilter === st ? "secondary" : "ghost"}
                  onClick={() => setLedgerFilter(st)}
                  className={cn(
                    "h-7 px-2 font-mono text-[11px]",
                    ledgerFilter === st && "font-semibold text-foreground"
                  )}
                >
                  {st} ({orderCounts[st]})
                </Button>
              )
            )}
          </div>
        </CardHeader>
        <CardContent className="px-0 pb-0">
          {filteredOrders.length === 0 ? (
            <div className="px-5 py-8 text-center text-xs text-muted-foreground">
              No orders in the {ledgerFilter} state.
            </div>
          ) : (
            <Table
              responsiveStack
              containerLabel="Execution order state-machine ledger"
            >
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>Client Order ID</TableHead>
                  <TableHead>Venue</TableHead>
                  <TableHead>Symbol</TableHead>
                  <TableHead>Side / Type</TableHead>
                  <TableHead className="text-right">Notional</TableHead>
                  <TableHead className="text-right">Entry / Exec</TableHead>
                  <TableHead className="text-right">Bracket (SL / TP)</TableHead>
                  <TableHead>State</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filteredOrders.map((order: ExecutionOrder) => {
                  const canCancel =
                    order.status === "NEW" || order.status === "OPEN";
                  return (
                    <TableRow key={order.clientOrderId}>
                      <th
                        scope="row"
                        className="px-3 py-2.5 text-left font-mono text-[11px] font-medium whitespace-nowrap"
                      >
                        {order.clientOrderId}
                      </th>
                      <TableCell data-label="Venue" className="font-mono text-[11px]">
                        {order.ccxtExchangeId} · {order.marketType}
                      </TableCell>
                      <TableCell data-label="Symbol" className="font-medium">
                        {order.symbol}
                      </TableCell>
                      <TableCell data-label="Side / Type">
                        <div className="flex items-center gap-1.5">
                          <Badge
                            variant={order.direction === "LONG" ? "long" : "short"}
                          >
                            {order.direction}
                          </Badge>
                          <span className="font-mono text-[10px] uppercase text-muted-foreground">
                            {order.orderType}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell
                        data-label="Notional"
                        className="text-right font-mono tabular-nums-data"
                      >
                        {order.notionalUsd != null
                          ? `$${order.notionalUsd.toFixed(2)}`
                          : "—"}
                      </TableCell>
                      <TableCell
                        data-label="Entry / Exec"
                        className="text-right font-mono tabular-nums-data"
                      >
                        {order.executedPrice != null
                          ? `$${formatPrice(order.executedPrice)}`
                          : order.entryPrice != null
                          ? `$${formatPrice(order.entryPrice)}`
                          : "Market"}
                      </TableCell>
                      <TableCell
                        data-label="Bracket"
                        className="text-right font-mono text-[11px] tabular-nums-data"
                      >
                        <span className="text-rose-600 dark:text-rose-400">
                          {order.stopLoss != null
                            ? `$${formatPrice(order.stopLoss)}`
                            : "—"}
                        </span>{" "}
                        /{" "}
                        <span className="text-emerald-600 dark:text-emerald-400">
                          {order.takeProfit != null
                            ? `$${formatPrice(order.takeProfit)}`
                            : "—"}
                        </span>
                      </TableCell>
                      <TableCell data-label="State">
                        <Badge variant={orderStatusBadgeVariant(order.status)}>
                          {order.status}
                        </Badge>
                      </TableCell>
                      <TableCell data-label="Action" className="text-right">
                        {canCancel ? (
                          <Button
                            type="button"
                            size="xs"
                            variant="outline"
                            disabled={cancelingId === order.clientOrderId}
                            onClick={() =>
                              handleCancelOrder(order.clientOrderId)
                            }
                          >
                            {cancelingId === order.clientOrderId
                              ? "Canceling..."
                              : "Cancel"}
                          </Button>
                        ) : (
                          <span className="font-mono text-[10px] text-muted-foreground">
                            {order.idempotentReplay ? "Replay" : "Final"}
                          </span>
                        )}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <Card className="xl:col-span-6" data-testid="card-live-reconcile-stream">
          <CardHeader className="flex flex-col gap-3 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <CardTitle className="flex items-center gap-1.5">
                <Radio className="h-4 w-4 text-emerald-500" aria-hidden="true" />
                <span>Live Fill &amp; Reconciliation Stream</span>
              </CardTitle>
              <CardDescription className="font-mono text-[11px]">
                {privateStream.endpoint} · topics: {privateStream.subscribedTopics.join(", ")}
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Badge
                variant={
                  privateStream.state === "CONNECTED"
                    ? "long"
                    : privateStream.state === "RECONNECTING"
                    ? "warning"
                    : "outline"
                }
                data-testid="private-ws-status-badge"
              >
                {privateStream.state}
                {privateStream.authenticated ? " · AUTH" : ""}
              </Badge>
              <Button
                type="button"
                size="xs"
                variant="outline"
                data-testid="btn-private-ws-toggle"
                disabled={togglingPrivateWs}
                onClick={handleTogglePrivateStream}
              >
                {togglingPrivateWs ? (
                  <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                ) : (
                  <Activity className="h-3 w-3" aria-hidden="true" />
                )}
                <span>{privateStream.connected ? "Stop WS" : "Start WS"}</span>
              </Button>
              <Button
                type="button"
                size="xs"
                variant="secondary"
                data-testid="btn-reconcile-now"
                disabled={reconciling}
                onClick={handleReconcileNow}
              >
                {reconciling ? (
                  <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                ) : (
                  <RefreshCw className="h-3 w-3" aria-hidden="true" />
                )}
                <span>{reconciling ? "Reconciling..." : "Reconcile Now"}</span>
              </Button>
            </div>
          </CardHeader>

          <CardContent className="space-y-4 pt-4">
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
              <div className="rounded-md border border-border bg-background/60 p-2.5">
                <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
                  Reconcile Runs
                </div>
                <div
                  data-testid="reconcile-runs-total"
                  className="mt-1 font-mono text-sm font-semibold tabular-nums-data"
                >
                  {reconciliation.totalRuns}
                </div>
              </div>
              <div className="rounded-md border border-border bg-background/60 p-2.5">
                <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
                  Matched / Ext Fills
                </div>
                <div className="mt-1 font-mono text-sm font-semibold tabular-nums-data">
                  {reconciliation.matched} / {reconciliation.externalFills}
                </div>
              </div>
              <div className="rounded-md border border-border bg-background/60 p-2.5">
                <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
                  Orphan / Drift Healed
                </div>
                <div className="mt-1 font-mono text-sm font-semibold tabular-nums-data">
                  {reconciliation.orphanCanceled} / {reconciliation.driftHealed}
                </div>
              </div>
              <div className="rounded-md border border-border bg-background/60 p-2.5">
                <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
                  Fills / Stops
                </div>
                <div className="mt-1 font-mono text-sm font-semibold tabular-nums-data">
                  <span className="text-emerald-600 dark:text-emerald-400">
                    {privateStream.fillsReceived}
                  </span>{" "}
                  /{" "}
                  <span className="text-rose-600 dark:text-rose-400">
                    {privateStream.stopsTriggered}
                  </span>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
              <span>
                Loop:{" "}
                <strong className="font-mono text-foreground">
                  {reconciliation.running ? "ACTIVE" : "IDLE"}
                </strong>{" "}
                · Dedup Dropped:{" "}
                <strong className="font-mono text-foreground">
                  {privateStream.dedupDropped}
                </strong>
              </span>
              <span className="font-mono">
                Last Sync:{" "}
                {reconciliation.lastRunAt
                  ? reconciliation.lastRunAt.replace("T", " ").slice(0, 19)
                  : "Never"}
              </span>
            </div>

            <Separator />

            <div className="space-y-2">
              <div className="text-[11px] font-medium text-muted-foreground">
                Live Order Fills, Stop Triggers &amp; Reconciliation Feed
              </div>
              <div
                data-testid="live-fill-stop-events"
                className="max-h-64 space-y-2 overflow-y-auto pr-1"
              >
                {liveEvents.length === 0 ? (
                  <div className="rounded-md border border-dashed border-border px-3 py-6 text-center text-xs text-muted-foreground">
                    Waiting for live SSE order_filled, stop_triggered, or reconciliation_completed events.
                  </div>
                ) : (
                  liveEvents.slice(0, 12).map((evt) => (
                    <div
                      key={evt.id}
                      className="flex items-start justify-between gap-2 rounded-md border border-border bg-background/50 px-3 py-2 text-xs"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge variant={streamEventBadgeVariant(evt.eventType)}>
                            {streamEventLabel(evt.eventType)}
                          </Badge>
                          <span className="font-mono font-semibold text-foreground">
                            {evt.symbol}
                          </span>
                          {evt.clientOrderId ? (
                            <span className="truncate font-mono text-[10px] text-muted-foreground">
                              {evt.clientOrderId}
                            </span>
                          ) : null}
                        </div>
                        <div className="text-[11px] text-muted-foreground">
                          {evt.message}
                        </div>
                      </div>
                      <div className="shrink-0 text-right font-mono text-[10px] text-muted-foreground tabular-nums-data">
                        <div>{evt.timestamp.replace("T", " ").slice(11, 19)} UTC</div>
                        {evt.closedPnl !== null ? (
                          <div
                            className={cn(
                              "font-semibold",
                              evt.closedPnl >= 0
                                ? "text-emerald-600 dark:text-emerald-400"
                                : "text-rose-600 dark:text-rose-400"
                            )}
                          >
                            {evt.closedPnl >= 0 ? "+" : "-"}$
                            {Math.abs(evt.closedPnl).toFixed(2)}
                          </div>
                        ) : null}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </CardContent>
        </Card>

        <Card className="xl:col-span-6" data-testid="card-v3-profiles">
          <CardHeader className="flex flex-col gap-2 border-b border-border pb-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <CardTitle className="flex items-center gap-1.5">
                <SlidersHorizontal className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                <span>Dynamic Symbol v3 Profiles</span>
              </CardTitle>
              <CardDescription>
                Per-symbol Strategy v3 thresholds (BTCUSDT, ETHUSDT, SOLUSDT) synced with /api/v1/strategy/v3-profiles.
              </CardDescription>
            </div>
            <Badge variant="outline" className="font-mono">
              {v3Profiles.length} Profiles
            </Badge>
          </CardHeader>

          <CardContent className="px-0 pb-0">
            <Table
              responsiveStack
              containerLabel="Dynamic Symbol v3 Profiles"
            >
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>Symbol</TableHead>
                  <TableHead className="text-right">Chandelier ATR</TableHead>
                  <TableHead className="text-right">Breakeven (R)</TableHead>
                  <TableHead className="text-right">Entry Offset %</TableHead>
                  <TableHead>Source</TableHead>
                  <TableHead className="text-right">Action</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {v3Profiles.map((profile) => {
                  const isSaving = savingProfileSymbol === profile.symbol;
                  return (
                    <TableRow key={profile.symbol}>
                      <th
                        scope="row"
                        className="px-3 py-2.5 text-left font-mono text-xs font-semibold whitespace-nowrap"
                      >
                        {profile.symbol}
                      </th>
                      <TableCell data-label="Chandelier ATR" className="text-right">
                        <input
                          type="number"
                          min={0.5}
                          max={20}
                          step="0.1"
                          aria-label={`${profile.symbol} Chandelier ATR multiplier`}
                          value={profile.chandelierAtrMult}
                          onChange={(e) =>
                            updateLocalProfileField(
                              profile.symbol,
                              "chandelierAtrMult",
                              Math.max(0.5, Number(e.target.value) || 1.0)
                            )
                          }
                          className="h-7 w-16 rounded border border-input bg-background px-1.5 text-right font-mono text-xs tabular-nums-data"
                        />
                      </TableCell>
                      <TableCell data-label="Breakeven (R)" className="text-right">
                        <input
                          type="number"
                          min={0}
                          max={20}
                          step="0.1"
                          aria-label={`${profile.symbol} Breakeven R`}
                          value={profile.breakevenR}
                          onChange={(e) =>
                            updateLocalProfileField(
                              profile.symbol,
                              "breakevenR",
                              Math.max(0, Number(e.target.value) || 0)
                            )
                          }
                          className="h-7 w-16 rounded border border-input bg-background px-1.5 text-right font-mono text-xs tabular-nums-data"
                        />
                      </TableCell>
                      <TableCell data-label="Entry Offset %" className="text-right">
                        <input
                          type="number"
                          min={0}
                          max={0.1}
                          step="0.0005"
                          aria-label={`${profile.symbol} trailing entry offset`}
                          value={profile.trailingEntryOffsetPct}
                          onChange={(e) =>
                            updateLocalProfileField(
                              profile.symbol,
                              "trailingEntryOffsetPct",
                              Math.max(0, Number(e.target.value) || 0)
                            )
                          }
                          className="h-7 w-20 rounded border border-input bg-background px-1.5 text-right font-mono text-xs tabular-nums-data"
                        />
                      </TableCell>
                      <TableCell data-label="Source">
                        <Badge
                          variant={profile.source === "sqlite" ? "long" : "outline"}
                          className="font-mono text-[10px]"
                        >
                          {profile.source}
                        </Badge>
                      </TableCell>
                      <TableCell data-label="Action" className="text-right">
                        <Button
                          type="button"
                          size="xs"
                          variant="outline"
                          disabled={isSaving}
                          data-testid={`btn-save-profile-${profile.symbol}`}
                          onClick={() => handleSaveV3Profile(profile)}
                        >
                          {isSaving ? (
                            <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                          ) : (
                            <Save className="h-3 w-3" aria-hidden="true" />
                          )}
                          <span>Save</span>
                        </Button>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
            {profileNotice ? (
              <div className="border-t border-border px-4 py-2 text-[11px] text-emerald-600 dark:text-emerald-400">
                {profileNotice}
              </div>
            ) : null}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
