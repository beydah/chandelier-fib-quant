"use client";

import * as React from "react";
import NumberFlow, { NumberFlowGroup } from "@number-flow/react";
import { ChevronRight, Moon, RefreshCw, Sun } from "lucide-react";
import {
  AppSidebar,
  NAV_ITEMS,
  SidebarTrigger,
} from "@/components/app-sidebar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { Tooltip } from "@/components/ui/tooltip";
import { BacktestView } from "@/components/views/backtest-view";
import { ExecutionView } from "@/components/views/execution-view";
import { InspectorView } from "@/components/views/inspector-view";
import { ScannerView } from "@/components/views/scanner-view";
import { TelemetryView } from "@/components/views/telemetry-view";
import { fetchControlPlaneSnapshot } from "@/lib/api-client";
import {
  INITIAL_CONTROL_PLANE_SNAPSHOT,
  INITIAL_EXECUTION_STREAM_EVENTS,
  INSPECTOR_SNAPSHOTS,
  SUPPORTED_SYMBOLS,
} from "@/lib/demo-data";
import type {
  ControlPlaneSnapshot,
  ExecutionStreamEvent,
  ExecutionStreamEventType,
  ReconciliationStatus,
  RoutedSignalDraft,
  ScannerSettings,
  SymbolTicker,
  ViewId,
} from "@/lib/types";
import { cn } from "@/lib/utils";

export function DashboardShell() {
  const [activeView, setActiveView] = React.useState<ViewId>("scanner");
  const [selectedSymbol, setSelectedSymbol] =
    React.useState<SymbolTicker>("BTCUSDT");
  const [sidebarCollapsed, setSidebarCollapsed] = React.useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = React.useState(false);
  const [isDark, setIsDark] = React.useState(true);
  const [pulseCount, setPulseCount] = React.useState(0);
  const [sseMode, setSseMode] = React.useState<"live" | "snapshot">("snapshot");
  const [routedSignal, setRoutedSignal] =
    React.useState<RoutedSignalDraft | null>(null);
  const [snapshot, setSnapshot] = React.useState<ControlPlaneSnapshot>(
    INITIAL_CONTROL_PLANE_SNAPSHOT
  );
  const [executionEvents, setExecutionEvents] = React.useState<
    ExecutionStreamEvent[]
  >(INITIAL_EXECUTION_STREAM_EVENTS);
  const [latestReconcile, setLatestReconcile] =
    React.useState<Partial<ReconciliationStatus> | null>(null);

  React.useEffect(() => {
    const rootDark = document.documentElement.classList.contains("dark");
    setIsDark(rootDark);

    let active = true;
    fetchControlPlaneSnapshot().then((next) => {
      if (active) {
        setSnapshot(next);
        setSseMode(next.dataSource === "live" ? "live" : "snapshot");
      }
    });

    let eventSource: EventSource | null = null;
    if (typeof window !== "undefined" && typeof EventSource !== "undefined") {
      eventSource = new EventSource("/api/v1/events/stream");

      const toExecutionStreamEvent = (
        eventType: ExecutionStreamEventType,
        rawFrame: Record<string, unknown>
      ): ExecutionStreamEvent => {
        const inner =
          rawFrame.data && typeof rawFrame.data === "object"
            ? (rawFrame.data as Record<string, unknown>)
            : rawFrame;
        const symbol =
          typeof inner.symbol === "string" && inner.symbol.length > 0
            ? inner.symbol.toUpperCase()
            : eventType === "reconciliation_completed"
            ? "ALL"
            : "BTCUSDT";
        const execPrice =
          typeof inner.exec_price === "number"
            ? inner.exec_price
            : typeof inner.executed_price === "number"
            ? inner.executed_price
            : null;
        const execQty =
          typeof inner.exec_qty === "number"
            ? inner.exec_qty
            : typeof inner.quantity === "number"
            ? inner.quantity
            : null;
        const closedPnl =
          typeof inner.closed_pnl === "number"
            ? inner.closed_pnl
            : typeof inner.realized_pnl_usd === "number"
            ? inner.realized_pnl_usd
            : null;
        const stopOrderType =
          typeof inner.stop_order_type === "string" && inner.stop_order_type
            ? inner.stop_order_type
            : null;
        const orderStatus =
          typeof inner.order_status === "string" && inner.order_status
            ? inner.order_status
            : typeof inner.status === "string"
            ? inner.status
            : null;

        let message = "";
        if (eventType === "reconciliation_completed") {
          const matched = Number(inner.matched ?? 0);
          const externalFills = Number(inner.external_fills ?? 0);
          const orphanCanceled = Number(inner.orphan_canceled ?? 0);
          const driftHealed = Number(inner.drift_healed ?? 0);
          message = `Matched ${matched} · ${externalFills} external fills · ${orphanCanceled} orphan canceled · ${driftHealed} drift healed`;
        } else if (eventType === "stop_triggered") {
          const triggerLabel = stopOrderType || "Stop";
          message = `${triggerLabel} triggered for ${symbol}${
            execPrice !== null ? ` @ $${execPrice.toLocaleString("en-US")}` : ""
          }`;
        } else if (eventType === "order_filled") {
          message = `Filled ${execQty !== null ? `${execQty} ` : ""}${symbol}${
            execPrice !== null ? ` @ $${execPrice.toLocaleString("en-US")}` : ""
          }`;
        } else {
          message = `Order ${orderStatus || "updated"} on ${symbol}`;
        }

        return {
          id:
            typeof rawFrame.id === "string" && rawFrame.id
              ? rawFrame.id
              : `sse-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`,
          eventType,
          symbol,
          orderId:
            typeof inner.order_id === "string"
              ? inner.order_id
              : typeof inner.exchange_order_id === "string"
              ? inner.exchange_order_id
              : null,
          clientOrderId:
            typeof inner.client_order_id === "string"
              ? inner.client_order_id
              : null,
          side: typeof inner.side === "string" ? inner.side : null,
          orderStatus,
          stopOrderType,
          execPrice,
          execQty,
          closedPnl,
          matchedOrder: Boolean(inner.matched_order),
          timestamp:
            typeof rawFrame.timestamp === "string"
              ? rawFrame.timestamp
              : typeof inner.timestamp === "string"
              ? inner.timestamp
              : new Date().toISOString(),
          message,
        };
      };

      const pushExecutionEvent = (evt: ExecutionStreamEvent) => {
        setExecutionEvents((prev) => {
          const filtered = prev.filter((item) => item.id !== evt.id);
          return [evt, ...filtered].slice(0, 50);
        });
      };

      const handleSnapshotEvent = (event: MessageEvent) => {
        if (!active || !event.data) return;
        try {
          const payload = JSON.parse(event.data) as {
            dataSource?: "live" | "snapshot";
            status?: Partial<ControlPlaneSnapshot["status"]>;
            signals?: ControlPlaneSnapshot["signals"];
            stream?: Partial<ControlPlaneSnapshot["stream"]>;
            telemetry?: Partial<ControlPlaneSnapshot["telemetry"]>;
            recent_events?: Array<Record<string, unknown>>;
          };
          const incomingSource =
            payload.dataSource === "live" ? "live" : "snapshot";
          setSseMode(incomingSource);
          setSnapshot((prev) => ({
            ...prev,
            dataSource: incomingSource,
            status: payload.status
              ? { ...prev.status, ...payload.status }
              : prev.status,
            signals:
              Array.isArray(payload.signals) && payload.signals.length > 0
                ? payload.signals
                : prev.signals,
            stream: payload.stream
              ? { ...prev.stream, ...payload.stream }
              : prev.stream,
            telemetry: payload.telemetry
              ? { ...prev.telemetry, ...payload.telemetry }
              : prev.telemetry,
          }));
          if (Array.isArray(payload.recent_events)) {
            const relevant = payload.recent_events
              .filter((item) => {
                const name = String(item.event ?? item.type ?? "");
                return (
                  name === "order_filled" ||
                  name === "stop_triggered" ||
                  name === "order_updated" ||
                  name === "reconciliation_completed"
                );
              })
              .map((item) =>
                toExecutionStreamEvent(
                  String(item.event ?? item.type) as ExecutionStreamEventType,
                  item
                )
              )
              .reverse();
            if (relevant.length > 0) {
              setExecutionEvents(relevant.slice(0, 50));
            }
          }
        } catch {
          // Ignore malformed SSE frames
        }
      };

      const registerExecutionEventListener = (
        eventType: ExecutionStreamEventType
      ) => {
        eventSource?.addEventListener(eventType, (event: MessageEvent) => {
          if (!active || !event.data) return;
          try {
            const rawFrame = JSON.parse(event.data) as Record<string, unknown>;
            const parsed = toExecutionStreamEvent(eventType, rawFrame);
            pushExecutionEvent(parsed);
            setSseMode("live");

            if (eventType === "reconciliation_completed") {
              const inner =
                rawFrame.data && typeof rawFrame.data === "object"
                  ? (rawFrame.data as Record<string, unknown>)
                  : rawFrame;
              setLatestReconcile({
                dataSource: "live",
                status:
                  typeof inner.status === "string" ? inner.status : "ok",
                lastRunAt:
                  typeof inner.checked_at === "string"
                    ? inner.checked_at
                    : typeof inner.last_run_at === "string"
                    ? inner.last_run_at
                    : parsed.timestamp,
                totalRuns:
                  typeof inner.total_runs === "number"
                    ? inner.total_runs
                    : undefined,
                matched:
                  typeof inner.matched === "number"
                    ? inner.matched
                    : undefined,
                externalFills:
                  typeof inner.external_fills === "number"
                    ? inner.external_fills
                    : undefined,
                orphanCanceled:
                  typeof inner.orphan_canceled === "number"
                    ? inner.orphan_canceled
                    : undefined,
                driftHealed:
                  typeof inner.drift_healed === "number"
                    ? inner.drift_healed
                    : undefined,
              });
            }
          } catch {
            // Ignore malformed SSE frames
          }
        });
      };

      eventSource.addEventListener("snapshot", handleSnapshotEvent);
      registerExecutionEventListener("order_filled");
      registerExecutionEventListener("stop_triggered");
      registerExecutionEventListener("order_updated");
      registerExecutionEventListener("reconciliation_completed");
      eventSource.onmessage = handleSnapshotEvent;
      eventSource.onerror = () => {
        if (active) {
          setSseMode("snapshot");
        }
      };
    }

    const onStorage = (e: StorageEvent) => {
      if (e.key === "bybit-scanner-theme") {
        const nextDark = e.newValue !== "light";
        applyTheme(nextDark, false);
      }
    };
    window.addEventListener("storage", onStorage);
    return () => {
      active = false;
      if (eventSource) {
        eventSource.close();
      }
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  function applyTheme(nextDark: boolean, persist = true) {
    setIsDark(nextDark);
    const root = document.documentElement;
    if (nextDark) {
      root.classList.add("dark");
    } else {
      root.classList.remove("dark");
    }
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) {
      meta.setAttribute("content", nextDark ? "dark" : "light");
    }
    if (persist) {
      try {
        localStorage.setItem(
          "bybit-scanner-theme",
          nextDark ? "dark" : "light"
        );
      } catch {
        // Ignore storage write errors in restricted browsing contexts
      }
    }
  }

  function handleToggleTheme() {
    applyTheme(!isDark, true);
  }

  function handleSimulatePulse() {
    const nextStep = pulseCount + 1;
    setPulseCount(nextStep);

    setSnapshot((prev) => {
      const jitterDirection = nextStep % 2 === 1 ? 1 : -1;
      const nextLatency = Math.max(
        180,
        Math.min(480, prev.status.scanCycleLatencyMs + jitterDirection * 19)
      );
      const nextPong = Math.max(
        24,
        Math.min(62, prev.stream.pongRttMs + jitterDirection * 4)
      );

      const updatedSignals = prev.signals.map((sig) => {
        if (sig.symbol !== selectedSymbol) return sig;
        const deltaPct = jitterDirection * 0.0018;
        const nextPrice = Number((sig.price * (1 + deltaPct)).toFixed(4));
        return {
          ...sig,
          price: nextPrice,
          time: new Date().toISOString().slice(11, 19),
        };
      });

      const updatedMetrics = prev.telemetry.metrics.map((m) => {
        if (m.name === "bybit_scan_cycles_total") {
          return { ...m, value: m.value + 1 };
        }
        if (m.name === "bybit_scan_cycle_duration_ms") {
          return { ...m, value: nextLatency };
        }
        if (m.name === "bybit_ws_pong_latency_ms") {
          return { ...m, value: nextPong };
        }
        return m;
      });

      return {
        ...prev,
        status: {
          ...prev.status,
          scannedSymbols: prev.status.totalSymbols,
          activeSignals24h:
            prev.status.activeSignals24h + (nextStep % 3 === 0 ? 1 : 0),
          scanCycleLatencyMs: nextLatency,
          currentSymbol: selectedSymbol,
          lastScanAt: `${new Date().toISOString().slice(11, 19)} UTC`,
        },
        signals: updatedSignals,
        stream: {
          ...prev.stream,
          lastPongAgoSec: 1,
          pongRttMs: nextPong,
          confirmedBarsReceived: prev.stream.confirmedBarsReceived + 1,
          wsTriggeredScans:
            prev.stream.wsTriggeredScans +
            (prev.settings.ws_trigger_enabled ? 1 : 0),
        },
        telemetry: {
          ...prev.telemetry,
          metrics: updatedMetrics,
        },
      };
    });
  }

  function handleSettingsUpdated(nextSettings: ScannerSettings) {
    setSnapshot((prev) => ({
      ...prev,
      settings: nextSettings,
    }));
  }

  const currentNav =
    NAV_ITEMS.find((item) => item.id === activeView) ?? NAV_ITEMS[0];

  const liveMarkForSelected = snapshot.signals.find(
    (s) => s.symbol === selectedSymbol
  )?.price ?? INSPECTOR_SNAPSHOTS[selectedSymbol].markPrice;

  return (
    <div className="flex min-h-screen w-full bg-background text-foreground">
      <AppSidebar
        activeView={activeView}
        onSelectView={setActiveView}
        collapsed={sidebarCollapsed}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        dataSource={snapshot.dataSource}
        scannerStatus={snapshot.status.status}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center justify-between gap-2 border-b border-border bg-background/95 px-3 sm:px-4">
          <div className="flex min-w-0 items-center gap-2">
            <div className="lg:hidden">
              <SidebarTrigger
                collapsed={false}
                onClick={() => setMobileMenuOpen((v) => !v)}
              />
            </div>
            <div className="hidden lg:block">
              <SidebarTrigger
                collapsed={sidebarCollapsed}
                onClick={() => setSidebarCollapsed((v) => !v)}
              />
            </div>
            <Separator orientation="vertical" className="h-4" />
            <nav
              aria-label="Breadcrumb"
              className="flex min-w-0 items-center gap-1.5 text-xs"
            >
              <span className="hidden text-muted-foreground sm:inline">
                V5 Linear
              </span>
              <ChevronRight
                className="hidden h-3.5 w-3.5 text-muted-foreground sm:inline"
                aria-hidden="true"
              />
              <span className="truncate font-medium text-foreground">
                {currentNav.label}
              </span>
              <ChevronRight
                className="hidden h-3.5 w-3.5 text-muted-foreground md:inline"
                aria-hidden="true"
              />
              <Badge
                variant="outline"
                className="hidden font-mono md:inline-flex"
              >
                {selectedSymbol}
              </Badge>
            </nav>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <Badge
              variant={sseMode === "live" ? "long" : "outline"}
              data-testid="sse-status-badge"
              className="hidden sm:inline-flex font-mono"
            >
              {sseMode === "live" ? "SSE Live" : "SSE Snapshot"}
            </Badge>

            <div
              role="group"
              aria-label="Switch active linear perpetual symbol"
              className="inline-flex items-center rounded-md border border-border bg-card p-0.5"
            >
              {SUPPORTED_SYMBOLS.map((sym) => (
                <Button
                  key={sym}
                  size="xs"
                  variant={selectedSymbol === sym ? "secondary" : "ghost"}
                  onClick={() => setSelectedSymbol(sym)}
                  className={cn(
                    "h-7 px-2 font-mono text-[11px]",
                    selectedSymbol === sym && "font-semibold text-foreground"
                  )}
                >
                  {sym.replace("USDT", "")}
                </Button>
              ))}
            </div>

            <Button
              size="sm"
              variant="outline"
              data-testid="btn-simulate-tick"
              onClick={handleSimulatePulse}
              className="h-8 gap-1.5 text-xs"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="hidden sm:inline">Simulate Scan Pulse</span>
              <span className="sm:hidden">Pulse</span>
            </Button>

            <Tooltip
              content={isDark ? "Switch to Light mode" : "Switch to Dark mode"}
            >
              <Button
                size="icon"
                variant="outline"
                data-testid="btn-theme-toggle"
                onClick={handleToggleTheme}
                aria-label={
                  isDark ? "Switch to Light mode" : "Switch to Dark mode"
                }
                className="h-8 w-8"
              >
                {isDark ? (
                  <Sun className="h-3.5 w-3.5" aria-hidden="true" />
                ) : (
                  <Moon className="h-3.5 w-3.5" aria-hidden="true" />
                )}
              </Button>
            </Tooltip>
          </div>
        </header>

        <section
          aria-label="Key scanner metrics"
          className="border-b border-border bg-card/60 px-4 py-3"
        >
          <NumberFlowGroup>
            <div className="flex flex-wrap items-center gap-y-3">
              <div className="pr-5">
                <div className="text-[11px] text-muted-foreground">
                  Symbols Scanned
                </div>
                <div className="font-mono text-base font-semibold tabular-nums-data">
                  <NumberFlow value={snapshot.status.scannedSymbols} />
                  <span className="text-xs font-normal text-muted-foreground">
                    {" "}
                    / {snapshot.status.totalSymbols}
                  </span>
                </div>
              </div>

              <Separator
                orientation="vertical"
                className="mr-5 hidden h-8 sm:block"
              />

              <div className="pr-5">
                <div className="text-[11px] text-muted-foreground">
                  Active Signals (24h)
                </div>
                <div className="font-mono text-base font-semibold text-emerald-600 dark:text-emerald-400 tabular-nums-data">
                  <NumberFlow value={snapshot.status.activeSignals24h} />
                </div>
              </div>

              <Separator
                orientation="vertical"
                className="mr-5 hidden h-8 sm:block"
              />

              <div className="pr-5">
                <div className="text-[11px] text-muted-foreground">
                  Avg R:R Ratio
                </div>
                <div className="font-mono text-base font-semibold tabular-nums-data">
                  <NumberFlow
                    value={snapshot.status.avgRrRatio}
                    format={{
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                    }}
                  />
                  <span className="text-xs font-normal text-muted-foreground">
                    R
                  </span>
                </div>
              </div>

              <Separator
                orientation="vertical"
                className="mr-5 hidden h-8 md:block"
              />

              <div className="pr-5">
                <div className="text-[11px] text-muted-foreground">
                  Backtest Profit Factor
                </div>
                <div className="font-mono text-base font-semibold tabular-nums-data">
                  <NumberFlow
                    value={snapshot.status.backtestProfitFactor}
                    format={{
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                    }}
                  />
                </div>
              </div>

              <Separator
                orientation="vertical"
                className="mr-5 hidden h-8 md:block"
              />

              <div>
                <div className="text-[11px] text-muted-foreground">
                  V5 Scan Cycle Latency
                </div>
                <div className="font-mono text-base font-semibold tabular-nums-data">
                  <NumberFlow value={snapshot.status.scanCycleLatencyMs} />
                  <span className="text-xs font-normal text-muted-foreground">
                    {" "}
                    ms
                  </span>
                </div>
              </div>
            </div>
          </NumberFlowGroup>
        </section>

        <main className="flex-1 p-4 sm:p-5">
          {activeView === "scanner" ? (
            <ScannerView
              signals={snapshot.signals}
              selectedSymbol={selectedSymbol}
              onSelectSymbol={setSelectedSymbol}
              onInspectSymbol={(sym) => {
                setSelectedSymbol(sym);
                setActiveView("inspector");
              }}
              onRouteSignal={(draft) => {
                if (
                  draft.symbol === "BTCUSDT" ||
                  draft.symbol === "ETHUSDT" ||
                  draft.symbol === "SOLUSDT"
                ) {
                  setSelectedSymbol(draft.symbol);
                }
                setRoutedSignal(draft);
                setActiveView("execution");
              }}
            />
          ) : null}

          {activeView === "inspector" ? (
            <InspectorView
              selectedSymbol={selectedSymbol}
              liveMarkOverride={liveMarkForSelected}
            />
          ) : null}

          {activeView === "backtest" ? <BacktestView /> : null}

          {activeView === "telemetry" ? (
            <TelemetryView
              stream={snapshot.stream}
              settings={snapshot.settings}
              telemetry={snapshot.telemetry}
              onSettingsUpdated={handleSettingsUpdated}
            />
          ) : null}

          {activeView === "execution" ? (
            <ExecutionView
              routedSignal={routedSignal}
              onClearRoutedSignal={() => setRoutedSignal(null)}
              executionEvents={executionEvents}
              latestReconcile={latestReconcile}
              onExecutionEvent={(evt) =>
                setExecutionEvents((prev) =>
                  [evt, ...prev.filter((item) => item.id !== evt.id)].slice(0, 50)
                )
              }
            />
          ) : null}
        </main>
      </div>
    </div>
  );
}
