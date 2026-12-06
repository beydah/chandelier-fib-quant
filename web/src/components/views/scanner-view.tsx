"use client";

import * as React from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Loader2,
  Search,
  Sparkles,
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
import { evaluateSignalWithGemini } from "@/lib/api-client";
import { GEMINI_CONFLUENCE_BY_SYMBOL } from "@/lib/demo-data";
import type {
  GeminiConfluenceAssessment,
  RoutedSignalDraft,
  ScannerSignal,
  SignalDirection,
  SymbolTicker,
} from "@/lib/types";
import { cn, formatPrice, formatUsdCompact } from "@/lib/utils";

interface ScannerViewProps {
  signals: ScannerSignal[];
  selectedSymbol: SymbolTicker;
  onSelectSymbol: (symbol: SymbolTicker) => void;
  onInspectSymbol: (symbol: SymbolTicker) => void;
  onRouteSignal?: (signal: RoutedSignalDraft) => void;
}

export function ScannerView({
  signals,
  selectedSymbol,
  onSelectSymbol,
  onInspectSymbol,
  onRouteSignal,
}: ScannerViewProps) {
  const [directionFilter, setDirectionFilter] = React.useState<
    "ALL" | SignalDirection
  >("ALL");
  const [searchQuery, setSearchQuery] = React.useState("");
  const [evaluating, setEvaluating] = React.useState(false);
  const [selectedSignalId, setSelectedSignalId] = React.useState<string | null>(
    null
  );
  const [evaluationsBySymbol, setEvaluationsBySymbol] = React.useState<
    Record<SymbolTicker, GeminiConfluenceAssessment>
  >(GEMINI_CONFLUENCE_BY_SYMBOL);

  React.useEffect(() => {
    const match = signals.find((sig) => sig.symbol === selectedSymbol);
    if (match) {
      setSelectedSignalId(match.id);
    }
  }, [selectedSymbol, signals]);

  const filteredSignals = React.useMemo(() => {
    const q = searchQuery.trim().toUpperCase();
    return signals.filter((sig) => {
      if (directionFilter !== "ALL" && sig.direction !== directionFilter) {
        return false;
      }
      if (q && !sig.symbol.includes(q) && !sig.pattern.includes(q)) {
        return false;
      }
      return true;
    });
  }, [signals, directionFilter, searchQuery]);

  const assessment = evaluationsBySymbol[selectedSymbol];
  const activeSignal = React.useMemo(
    () =>
      signals.find((sig) => sig.id === selectedSignalId) ??
      signals.find((sig) => sig.symbol === selectedSymbol) ??
      signals[0],
    [signals, selectedSignalId, selectedSymbol]
  );

  async function handleEvaluateGemini() {
    setEvaluating(true);
    try {
      const result = await evaluateSignalWithGemini({
        symbol: selectedSymbol,
        direction: activeSignal?.direction ?? assessment.direction,
        period: activeSignal?.period ?? "15m",
        price: activeSignal?.price,
        stop_loss: activeSignal?.stopLoss,
        take_profit: activeSignal?.takeProfit,
        risk_reward: activeSignal?.rrRatio,
        pattern: activeSignal?.pattern ?? assessment.pattern,
        fib_levels: activeSignal?.fibLevels,
        mtf_aligned: activeSignal ? activeSignal.chainValidated : true,
        htf_period: "1h",
      });
      setEvaluationsBySymbol((prev) => ({
        ...prev,
        [selectedSymbol]: result,
      }));
    } finally {
      setEvaluating(false);
    }
  }

  const isLiveMode =
    assessment.mode === "live" && assessment.dataSource === "live";

  return (
    <div
      data-testid="view-scanner"
      className="grid grid-cols-1 gap-4 xl:grid-cols-12"
    >
      <Card className="xl:col-span-8">
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between border-b border-border pb-4">
          <div>
            <CardTitle>Live Signal Blotter</CardTitle>
            <CardDescription>
              Chain-validated linear perpetual setups across 15m and 1h ZigZag pivots.
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground"
                aria-hidden="true"
              />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter symbol..."
                aria-label="Filter signals by symbol"
                className="h-8 w-36 rounded-md border border-input bg-background pl-8 pr-2.5 text-xs text-foreground placeholder:text-muted-foreground focus-visible:outline-2 focus-visible:outline-ring"
              />
            </div>
            <div
              role="group"
              aria-label="Filter by signal direction"
              className="inline-flex items-center rounded-md border border-border bg-background p-0.5"
            >
              {(["ALL", "LONG", "SHORT"] as const).map((dir) => (
                <Button
                  key={dir}
                  size="xs"
                  variant={directionFilter === dir ? "secondary" : "ghost"}
                  onClick={() => setDirectionFilter(dir)}
                  className={cn(
                    "h-7 px-2.5 text-[11px]",
                    directionFilter === dir && "font-semibold"
                  )}
                >
                  {dir === "ALL" ? "All" : dir}
                </Button>
              ))}
            </div>
          </div>
        </CardHeader>
        <CardContent className="px-0 pb-0">
          {filteredSignals.length === 0 ? (
            <div className="px-5 py-10 text-center text-xs text-muted-foreground">
              No signals match your current direction or symbol filter. Reset the filter to inspect active linear setups.
            </div>
          ) : (
            <Table containerLabel="Live signal blotter">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-2.5">Time</TableHead>
                  <TableHead className="px-2">Symbol</TableHead>
                  <TableHead className="px-2">Side</TableHead>
                  <TableHead className="px-2">Pattern</TableHead>
                  <TableHead className="px-2 text-right">Mark</TableHead>
                  <TableHead className="px-2 text-right">Stop (1.272)</TableHead>
                  <TableHead className="px-2 text-right">Target (1.0)</TableHead>
                  <TableHead className="px-2 text-right">R:R</TableHead>
                  <TableHead className="px-2 text-right">24h Vol</TableHead>
                  <TableHead className="px-2.5 text-right">Chain</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filteredSignals.map((sig) => {
                  const isWatched =
                    sig.symbol === "BTCUSDT" ||
                    sig.symbol === "ETHUSDT" ||
                    sig.symbol === "SOLUSDT";
                  const isSelected = activeSignal?.id === sig.id;

                  return (
                    <TableRow
                      key={sig.id}
                      onClick={() => {
                        setSelectedSignalId(sig.id);
                        if (isWatched) {
                          onSelectSymbol(sig.symbol as SymbolTicker);
                        }
                      }}
                      className={cn(
                        "cursor-pointer",
                        isSelected && "bg-muted/60"
                      )}
                    >
                      <TableCell className="px-2.5 font-mono text-muted-foreground tabular-nums-data">
                        {sig.time.slice(0, 5)}
                      </TableCell>
                      <TableCell className="px-2 font-medium">
                        <div className="flex items-center gap-1.5">
                          <span>{sig.symbol}</span>
                          <span className="font-mono text-[11px] font-normal text-muted-foreground">
                            {sig.period}
                          </span>
                          {isWatched ? (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                onInspectSymbol(sig.symbol as SymbolTicker);
                              }}
                              className="text-[11px] text-muted-foreground underline decoration-border underline-offset-4 hover:text-foreground cursor-pointer"
                            >
                              Chart
                            </button>
                          ) : null}
                        </div>
                      </TableCell>
                      <TableCell className="px-2">
                        <Badge
                          variant={sig.direction === "LONG" ? "long" : "short"}
                        >
                          {sig.direction}
                        </Badge>
                      </TableCell>
                      <TableCell className="px-2 font-mono text-[11px] text-muted-foreground">
                        {sig.pattern}
                      </TableCell>
                      <TableCell className="px-2 text-right font-mono tabular-nums-data">
                        ${formatPrice(sig.price)}
                      </TableCell>
                      <TableCell className="px-2 text-right font-mono text-rose-600 dark:text-rose-400 tabular-nums-data">
                        ${formatPrice(sig.stopLoss)}
                      </TableCell>
                      <TableCell className="px-2 text-right font-mono text-emerald-600 dark:text-emerald-400 tabular-nums-data">
                        ${formatPrice(sig.takeProfit)}
                      </TableCell>
                      <TableCell className="px-2 text-right font-mono tabular-nums-data">
                        {sig.rrRatio.toFixed(2)}R
                      </TableCell>
                      <TableCell className="px-2 text-right font-mono text-muted-foreground tabular-nums-data">
                        {formatUsdCompact(sig.volume24h)}
                      </TableCell>
                      <TableCell className="px-2.5 text-right">
                        {sig.chainValidated ? (
                          <Badge variant="long">5/5</Badge>
                        ) : (
                          <Badge variant="warning">4/5</Badge>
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

      <Card className="xl:col-span-4">
        <CardHeader className="border-b border-border pb-4 space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <CardTitle className="flex items-center gap-1.5">
              <Sparkles className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
              <span>Gemini 3.8 Flash Confluence</span>
            </CardTitle>
            <Badge
              variant={
                assessment.structuralVerdict === "CONFIRMED"
                  ? "long"
                  : assessment.structuralVerdict === "REJECTED"
                  ? "short"
                  : "warning"
              }
            >
              {assessment.structuralVerdict} · {assessment.confidence}%
            </Badge>
          </div>
          <CardDescription>
            {assessment.symbol} · {assessment.pattern} ({assessment.direction}) · Evaluated {assessment.evaluatedAt}
          </CardDescription>
          <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge
                variant={isLiveMode ? "long" : "outline"}
                data-testid="gemini-mode-badge"
              >
                {isLiveMode ? "FastAPI Live" : "Deterministic Fallback"}
              </Badge>
              <Badge
                variant={assessment.mtfAligned ? "long" : "warning"}
                data-testid="gemini-mtf-badge"
              >
                {assessment.mtfAligned ? "1h MTF Aligned" : "1h MTF Divergent"}
              </Badge>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {onRouteSignal && activeSignal ? (
                <Button
                  size="xs"
                  variant="default"
                  data-testid="btn-route-signal"
                  onClick={() =>
                    onRouteSignal({
                      symbol: activeSignal.symbol,
                      direction: activeSignal.direction,
                      entryPrice: activeSignal.price,
                      stopLoss: activeSignal.stopLoss,
                      takeProfit: activeSignal.takeProfit,
                      rrRatio: activeSignal.rrRatio,
                      pattern: activeSignal.pattern,
                      period: activeSignal.period,
                    })
                  }
                >
                  <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                  <span>Route Order</span>
                </Button>
              ) : null}
              <Button
                size="xs"
                variant="secondary"
                data-testid="btn-evaluate-gemini"
                aria-busy={evaluating}
                disabled={evaluating}
                onClick={handleEvaluateGemini}
              >
                {evaluating ? (
                  <>
                    <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                    <span>Evaluating...</span>
                  </>
                ) : (
                  <>
                    <Sparkles className="h-3 w-3" aria-hidden="true" />
                    <span>Evaluate with Gemini 3.8</span>
                  </>
                )}
              </Button>
            </div>
          </div>
        </CardHeader>
        <CardContent className="pt-4">
          <div className="space-y-3">
            <p className="text-xs leading-relaxed text-foreground">
              {assessment.summary}
            </p>
            <Separator />
            <div className="space-y-0">
              {assessment.chainSteps.map((item, idx) => (
                <React.Fragment key={item.step}>
                  <div className="flex items-start justify-between gap-3 py-2.5">
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex items-center gap-2 text-xs font-medium">
                        {item.passed ? (
                          <CheckCircle2
                            className="h-3.5 w-3.5 shrink-0 text-emerald-500"
                            aria-hidden="true"
                          />
                        ) : (
                          <AlertTriangle
                            className="h-3.5 w-3.5 shrink-0 text-amber-500"
                            aria-hidden="true"
                          />
                        )}
                        <span className="font-mono text-[11px]">
                          {item.step}: Touch {item.mustTouch}
                          {item.mustNotTouch
                            ? ` before ${item.mustNotTouch}`
                            : " (Origin)"}
                        </span>
                      </div>
                      <p className="pl-5 text-[11px] leading-snug text-muted-foreground">
                        {item.note}
                      </p>
                    </div>
                  </div>
                  {idx < assessment.chainSteps.length - 1 ? <Separator /> : null}
                </React.Fragment>
              ))}
            </div>
            <Separator />
            <div className="flex items-start gap-2 pt-1 text-[11px] text-muted-foreground">
              <AlertTriangle
                className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500"
                aria-hidden="true"
              />
              <span>{assessment.riskNote}</span>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
