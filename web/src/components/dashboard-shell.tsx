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
  INSPECTOR_SNAPSHOTS,
  SUPPORTED_SYMBOLS,
} from "@/lib/demo-data";
import type {
  ControlPlaneSnapshot,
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

      const handleSnapshotEvent = (event: MessageEvent) => {
        if (!active || !event.data) return;
        try {
          const payload = JSON.parse(event.data) as {
            dataSource?: "live" | "snapshot";
            status?: Partial<ControlPlaneSnapshot["status"]>;
            signals?: ControlPlaneSnapshot["signals"];
            stream?: Partial<ControlPlaneSnapshot["stream"]>;
            telemetry?: Partial<ControlPlaneSnapshot["telemetry"]>;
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
        } catch {
          // Ignore malformed SSE frames
        }
      };

      eventSource.addEventListener("snapshot", handleSnapshotEvent);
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
            />
          ) : null}
        </main>
      </div>
    </div>
  );
}
