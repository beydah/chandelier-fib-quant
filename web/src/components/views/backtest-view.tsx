"use client";

import * as React from "react";
import { Grid3X3, Loader2, Play, TrendingUp } from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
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
import { Switch } from "@/components/ui/switch";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { runBacktest, runWalkForwardMatrix } from "@/lib/api-client";
import {
  BACKTEST_SNAPSHOT,
  INITIAL_WALK_FORWARD_SNAPSHOT,
  SUPPORTED_SYMBOLS,
} from "@/lib/demo-data";
import type {
  BacktestSummary,
  StrategyVersion,
  SymbolTicker,
  WalkForwardSensitivityCell,
  WalkForwardSuiteResult,
} from "@/lib/types";
import { cn, formatPrice } from "@/lib/utils";

function getMatrixCellTone(
  cell: WalkForwardSensitivityCell,
  isPlateauRow: boolean,
  isBestCell: boolean
): string {
  let baseTone: string;
  if (cell.profitFactor >= 1.5 && cell.totalReturnPct > 0) {
    baseTone =
      "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/35";
  } else if (cell.profitFactor >= 1.1 && cell.totalReturnPct > 0) {
    baseTone =
      "bg-emerald-500/8 text-emerald-700 dark:text-emerald-400 border-emerald-500/20";
  } else if (cell.totalReturnPct >= -2 && cell.profitFactor >= 0.9) {
    baseTone =
      "bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/25";
  } else {
    baseTone =
      "bg-rose-500/12 text-rose-700 dark:text-rose-300 border-rose-500/30";
  }

  if (isBestCell) {
    return cn(baseTone, "ring-1 ring-emerald-500 font-semibold");
  }
  if (isPlateauRow) {
    return cn(baseTone, "ring-1 ring-emerald-500/35");
  }
  return baseTone;
}

export function BacktestView() {
  const [mounted, setMounted] = React.useState(false);
  React.useEffect(() => {
    setMounted(true);
  }, []);

  const symbolSelectId = React.useId();
  const zigzagInputId = React.useId();
  const feeInputId = React.useId();

  const [symbol, setSymbol] = React.useState<SymbolTicker>("BTCUSDT");
  const [strategyVersion, setStrategyVersion] =
    React.useState<StrategyVersion>("v3");
  const [zigzagPeriod, setZigzagPeriod] = React.useState<number>(10);
  const [feeBps, setFeeBps] = React.useState<number>(5.5);
  const [mtfEnabled, setMtfEnabled] = React.useState<boolean>(true);
  const [trailingStop, setTrailingStop] = React.useState<boolean>(true);

  const [bt, setBt] = React.useState<BacktestSummary>(BACKTEST_SNAPSHOT);
  const [wf, setWf] = React.useState<WalkForwardSuiteResult>(
    INITIAL_WALK_FORWARD_SNAPSHOT
  );
  const [runningBacktest, setRunningBacktest] = React.useState(false);
  const [runningWalkForward, setRunningWalkForward] = React.useState(false);

  const clampedZigzag = Math.max(5, Math.min(21, Math.round(zigzagPeriod || 10)));
  const clampedFee = Math.max(2, Math.min(15, Number(feeBps || 5.5)));

  async function handleRunBacktest() {
    setRunningBacktest(true);
    try {
      const next = await runBacktest({
        symbol,
        period: "15m",
        htf_period: mtfEnabled ? "1h" : null,
        zigzag_period: clampedZigzag,
        fee_bps: clampedFee,
        slippage_bps: 2.0,
        strategy_version: strategyVersion,
        mtf_enabled: mtfEnabled,
        trailing_stop_enabled: trailingStop,
        candle_count: 300,
        use_synthetic: true,
      });
      setBt(next);
    } finally {
      setRunningBacktest(false);
    }
  }

  async function handleRunWalkForward() {
    setRunningWalkForward(true);
    try {
      const next = await runWalkForwardMatrix({
        symbol,
        period: "15m",
        htf_period: mtfEnabled ? "1h" : null,
        zigzag_period: clampedZigzag,
        zigzag_candidates: [5, 8, 10, 13, 17, 21],
        fee_bps: clampedFee,
        slippage_bps: 2.0,
        strategy_version: strategyVersion,
        mtf_enabled: mtfEnabled,
        trailing_stop_enabled: trailingStop,
        candle_count: 600,
        n_splits: 4,
        use_synthetic: true,
      });
      setWf(next);
    } finally {
      setRunningWalkForward(false);
    }
  }

  const yDomain = React.useMemo<[number, number]>(() => {
    const values: number[] = [];
    for (const pt of bt.equityCurve) {
      values.push(pt.nonRepaintingEquity);
      if (typeof pt.naiveEquity === "number") {
        values.push(pt.naiveEquity);
      }
    }
    if (values.length === 0) return [9500, 14500];
    const min = Math.min(...values);
    const max = Math.max(...values);
    const pad = Math.max(200, (max - min) * 0.12);
    return [Math.floor(min - pad), Math.ceil(max + pad)];
  }, [bt.equityCurve]);

  const hasNaiveSeries = React.useMemo(
    () => bt.equityCurve.some((pt) => typeof pt.naiveEquity === "number"),
    [bt.equityCurve]
  );

  const cellLookup = React.useMemo(() => {
    const map = new Map<string, WalkForwardSensitivityCell>();
    for (const cell of wf.cells) {
      map.set(`${cell.zigzagPeriod}:${cell.feeBps}`, cell);
    }
    return map;
  }, [wf.cells]);

  return (
    <div data-testid="view-backtest" className="space-y-4">
      <Card>
        <CardHeader className="border-b border-border pb-3">
          <div className="flex flex-col gap-2 lg:flex-row lg:items-center lg:justify-between">
            <div>
              <CardTitle>Backtest &amp; Walk-Forward Parameters</CardTitle>
              <CardDescription>
                Configure non-repainting ZigZag lag, taker fees, MTF trend lock, and +1R ATR trailing before running replay or 4-fold WFO.
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                data-testid="btn-run-backtest"
                aria-busy={runningBacktest}
                disabled={runningBacktest || runningWalkForward}
                onClick={handleRunBacktest}
              >
                {runningBacktest ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                <span>{runningBacktest ? "Running..." : "Run Backtest"}</span>
              </Button>
              <Button
                size="sm"
                variant="default"
                data-testid="btn-run-walkforward"
                aria-busy={runningWalkForward}
                disabled={runningBacktest || runningWalkForward}
                onClick={handleRunWalkForward}
              >
                {runningWalkForward ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <Grid3X3 className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                <span>
                  {runningWalkForward ? "Running WFO..." : "Run Walk-Forward"}
                </span>
              </Button>
            </div>
          </div>
        </CardHeader>
        <CardContent className="pt-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-7 items-end">
            <div className="space-y-1">
              <label
                htmlFor={symbolSelectId}
                className="block text-[11px] text-muted-foreground"
              >
                Symbol
              </label>
              <select
                id={symbolSelectId}
                data-testid="select-backtest-symbol"
                value={symbol}
                onChange={(e) => setSymbol(e.target.value as SymbolTicker)}
                className="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs text-foreground focus-visible:outline-2 focus-visible:outline-ring"
              >
                {SUPPORTED_SYMBOLS.map((sym) => (
                  <option key={sym} value={sym}>
                    {sym}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-1 lg:col-span-2">
              <div className="flex items-center justify-between gap-2">
                <span className="block text-[11px] text-muted-foreground">
                  Strategy Version
                </span>
                <span className="truncate font-mono text-[10px] text-muted-foreground">
                  {strategyVersion === "v3"
                    ? "v3 Smart Delayed + 4h ADX + Chandelier"
                    : strategyVersion === "v2"
                    ? "v2 MTF + EMA20/50"
                    : "v1 Base ZigZag"}
                </span>
              </div>
              <div
                role="group"
                aria-label="Strategy version"
                className="inline-flex h-8 w-full items-center rounded-md border border-border bg-background p-0.5"
              >
                {(["v3", "v2", "v1"] as const).map((ver) => (
                  <Button
                    key={ver}
                    size="xs"
                    variant={strategyVersion === ver ? "secondary" : "ghost"}
                    data-testid={`btn-strategy-${ver}`}
                    onClick={() => setStrategyVersion(ver)}
                    className={cn(
                      "h-full flex-1 font-mono text-[11px]",
                      strategyVersion === ver && "font-semibold text-foreground"
                    )}
                  >
                    {ver === "v3"
                      ? "v3 (Smart+ADX)"
                      : ver === "v2"
                      ? "v2 (MTF+EMA)"
                      : "v1 (Base)"}
                  </Button>
                ))}
              </div>
            </div>

            <div className="space-y-1">
              <label
                htmlFor={zigzagInputId}
                className="block text-[11px] text-muted-foreground"
              >
                ZigZag Period (5–21)
              </label>
              <input
                id={zigzagInputId}
                data-testid="input-zigzag-period"
                type="number"
                min={5}
                max={21}
                step={1}
                value={zigzagPeriod}
                onChange={(e) => setZigzagPeriod(Number(e.target.value))}
                onBlur={() => setZigzagPeriod(clampedZigzag)}
                className="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs text-foreground tabular-nums-data focus-visible:outline-2 focus-visible:outline-ring"
              />
            </div>

            <div className="space-y-1">
              <label
                htmlFor={feeInputId}
                className="block text-[11px] text-muted-foreground"
              >
                Taker Fee (2–15 bps)
              </label>
              <input
                id={feeInputId}
                data-testid="input-fee-bps"
                type="number"
                min={2}
                max={15}
                step={0.5}
                value={feeBps}
                onChange={(e) => setFeeBps(Number(e.target.value))}
                onBlur={() => setFeeBps(clampedFee)}
                className="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs text-foreground tabular-nums-data focus-visible:outline-2 focus-visible:outline-ring"
              />
            </div>

            <div className="flex h-8 items-center justify-between rounded-md border border-border bg-background px-2.5">
              <span className="text-[11px] font-medium text-foreground">
                1h MTF Lock
              </span>
              <Switch
                data-testid="switch-bt-mtf"
                aria-label="Toggle 1h MTF Trend Lock for backtest"
                checked={mtfEnabled}
                onCheckedChange={setMtfEnabled}
              />
            </div>

            <div className="flex h-8 items-center justify-between rounded-md border border-border bg-background px-2.5">
              <span className="text-[11px] font-medium text-foreground">
                +1R / ATR Trail
              </span>
              <Switch
                data-testid="switch-bt-trailing"
                aria-label="Toggle +1R Breakeven and ATR Trailing Stop for backtest"
                checked={trailingStop}
                onCheckedChange={setTrailingStop}
              />
            </div>
          </div>
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <Card className="xl:col-span-6">
          <CardHeader className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between border-b border-border pb-4">
            <div>
              <CardTitle className="flex items-center gap-1.5">
                <TrendingUp className="h-4 w-4 text-emerald-500" aria-hidden="true" />
                <span>Confirmation-Lagged Equity Curve</span>
              </CardTitle>
              <CardDescription>
                {bt.windowLabel} · Enforces +{bt.confirmationLagBars}-bar pivot confirmation lag.
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge
                variant={bt.dataSource === "live" ? "long" : "outline"}
                data-testid="backtest-source-badge"
              >
                {bt.dataSource === "live" ? "FastAPI Live" : "Deterministic Fallback"}
              </Badge>
              <Badge variant={bt.netReturnPct >= 0 ? "long" : "short"}>
                Net {bt.netReturnPct >= 0 ? "+" : ""}
                {bt.netReturnPct.toFixed(1)}%
              </Badge>
              <Badge variant="secondary">
                Max DD {bt.maxDrawdownPct.toFixed(1)}%
              </Badge>
            </div>
          </CardHeader>
          <CardContent className="pt-4">
            <div className="h-[268px] w-full">
              {mounted ? (
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart
                    data={bt.equityCurve}
                    margin={{ top: 10, right: 16, left: 6, bottom: 0 }}
                  >
                    <CartesianGrid
                      stroke="var(--border)"
                      strokeDasharray="3 3"
                      vertical={false}
                    />
                    <XAxis
                      dataKey="date"
                      tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
                      axisLine={{ stroke: "var(--border)" }}
                      tickLine={false}
                    />
                    <YAxis
                      domain={yDomain}
                      tickFormatter={(v: number) => `$${(v / 1000).toFixed(1)}k`}
                      tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
                      axisLine={false}
                      tickLine={false}
                      width={54}
                    />
                    <RechartsTooltip
                      contentStyle={{
                        backgroundColor: "var(--popover)",
                        borderColor: "var(--border)",
                        borderRadius: "6px",
                        fontSize: "12px",
                        color: "var(--popover-foreground)",
                      }}
                      formatter={(value, name) => [
                        `$${Number(value).toLocaleString("en-US")}`,
                        name === "nonRepaintingEquity"
                          ? `Non-Repainting (+${bt.confirmationLagBars} bar lag)`
                          : "Naive Unconfirmed (Look-ahead)",
                      ]}
                    />
                    {hasNaiveSeries ? (
                      <Area
                        type="monotone"
                        dataKey="naiveEquity"
                        stroke="#71717a"
                        strokeDasharray="4 4"
                        fill="transparent"
                        strokeWidth={1.25}
                        isAnimationActive={false}
                      />
                    ) : null}
                    <Area
                      type="monotone"
                      dataKey="nonRepaintingEquity"
                      stroke="#10b981"
                      fill="#10b981"
                      fillOpacity={0.12}
                      strokeWidth={2}
                      isAnimationActive={false}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              ) : (
                <div className="flex h-full items-center justify-center text-xs text-muted-foreground">
                  Rendering equity curve...
                </div>
              )}
            </div>

            <Separator className="my-4" />

            <div className="grid grid-cols-3 gap-3 sm:grid-cols-6">
              <div>
                <div className="text-[11px] text-muted-foreground">Long WR</div>
                <div className="font-mono text-sm font-semibold text-emerald-600 dark:text-emerald-400 tabular-nums-data">
                  {bt.longWinRate.toFixed(1)}%
                </div>
              </div>
              <div>
                <div className="text-[11px] text-muted-foreground">Short WR</div>
                <div className="font-mono text-sm font-semibold text-rose-600 dark:text-rose-400 tabular-nums-data">
                  {bt.shortWinRate.toFixed(1)}%
                </div>
              </div>
              <div>
                <div className="text-[11px] text-muted-foreground">
                  Profit Factor
                </div>
                <div className="font-mono text-sm font-semibold tabular-nums-data">
                  {bt.profitFactor.toFixed(2)}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-muted-foreground">Trades</div>
                <div className="font-mono text-sm font-semibold tabular-nums-data">
                  {bt.totalTrades}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-muted-foreground">fee_bps</div>
                <div className="font-mono text-sm font-semibold tabular-nums-data">
                  {bt.feeBps.toFixed(1)}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-muted-foreground">
                  slippage_bps
                </div>
                <div className="font-mono text-sm font-semibold tabular-nums-data">
                  {bt.slippageBps.toFixed(1)}
                </div>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card className="xl:col-span-6" data-testid="card-walkforward-matrix">
          <CardHeader className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between border-b border-border pb-4">
            <div>
              <CardTitle>
                zigzag_period × fee_bps Walk-Forward Sensitivity Matrix
              </CardTitle>
              <CardDescription>
                {wf.symbol} · {wf.strategyVersion.toUpperCase()}
                {wf.mtfEnabled ? " + 1h MTF" : ""}
                {wf.trailingStop ? " + Trail" : ""} · Profit Factor &amp; Net Return plateau ({wf.plateauSummary.profitableCells}/{wf.plateauSummary.totalCells} profitable).
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge
                variant={wf.dataSource === "live" ? "long" : "outline"}
                data-testid="walkforward-source-badge"
              >
                {wf.dataSource === "live" ? "FastAPI Live" : "Deterministic Fallback"}
              </Badge>
              <Badge variant="long">
                Plateau zz={wf.recommendedZigzagPeriod}
              </Badge>
              <Badge variant="secondary">
                Stability {wf.stabilityRatio.toFixed(2)}x
              </Badge>
            </div>
          </CardHeader>
          <CardContent className="pt-4 space-y-4">
            <Table containerLabel="Walk-forward sensitivity matrix of zigzag period versus fee basis points">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-2">zigzag_period</TableHead>
                  {wf.feeBpsGrid.map((fee) => (
                    <TableHead key={fee} className="px-2 text-center font-mono">
                      {fee.toFixed(1)} bps
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {wf.zigzagPeriods.map((zp) => {
                  const isPlateau = zp === wf.recommendedZigzagPeriod;
                  return (
                    <TableRow
                      key={zp}
                      className={cn(
                        "hover:bg-transparent",
                        isPlateau && "bg-emerald-500/5"
                      )}
                    >
                      <TableCell className="px-2 py-1.5 font-mono text-[11px] font-medium">
                        <div className="flex items-center gap-1.5">
                          <span>zz={zp}</span>
                          {isPlateau ? (
                            <Badge variant="long" className="px-1.5 py-0 text-[10px]">
                              Plateau
                            </Badge>
                          ) : null}
                        </div>
                      </TableCell>
                      {wf.feeBpsGrid.map((fee) => {
                        const cell = cellLookup.get(`${zp}:${fee}`);
                        if (!cell) {
                          return (
                            <TableCell
                              key={fee}
                              className="px-1.5 py-1.5 text-center text-[11px] text-muted-foreground"
                            >
                              —
                            </TableCell>
                          );
                        }
                        const isBest =
                          wf.bestCell.zigzagPeriod === zp &&
                          wf.bestCell.feeBps === fee;
                        return (
                          <TableCell key={fee} className="p-1">
                            <div
                              className={cn(
                                "rounded-md border px-2 py-1.5 text-center font-mono tabular-nums-data",
                                getMatrixCellTone(cell, isPlateau, isBest)
                              )}
                            >
                              <div className="text-[11px] leading-tight">
                                {cell.profitFactor.toFixed(2)} PF
                              </div>
                              <div className="text-[10px] opacity-90">
                                {cell.totalReturnPct >= 0 ? "+" : ""}
                                {cell.totalReturnPct.toFixed(1)}%
                              </div>
                            </div>
                          </TableCell>
                        );
                      })}
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>

            <Separator />

            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-medium text-foreground">
                  4-Fold Rolling IS / OOS Summary
                </span>
                <span className="font-mono text-[11px] text-muted-foreground tabular-nums-data">
                  OOS Positive: {wf.oosSummary.foldsPositiveOos}/{wf.oosSummary.nFolds} · OOS Net{" "}
                  {wf.oosSummary.totalReturnPct >= 0 ? "+" : ""}
                  {wf.oosSummary.totalReturnPct.toFixed(1)}% · OOS PF{" "}
                  {wf.oosSummary.profitFactor.toFixed(2)}
                </span>
              </div>

              <div
                data-testid="walkforward-folds-strip"
                className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4"
              >
                {wf.folds.map((fold) => (
                  <div
                    key={fold.foldIndex}
                    className="rounded-md border border-border bg-background/60 p-2.5 text-[11px]"
                  >
                    <div className="flex items-center justify-between gap-1 font-mono">
                      <span className="font-semibold text-foreground">
                        Fold {fold.foldIndex + 1}
                      </span>
                      <Badge variant="outline" className="px-1.5 py-0 text-[10px] font-mono">
                        zz={fold.selectedZigzagPeriod}
                      </Badge>
                    </div>
                    <div className="mt-1.5 flex items-center justify-between font-mono text-[10px] text-muted-foreground tabular-nums-data">
                      <span>IS {fold.isRange[0]}–{fold.isRange[1]}</span>
                      <span>
                        {fold.isMetrics.totalReturnPct >= 0 ? "+" : ""}
                        {fold.isMetrics.totalReturnPct.toFixed(1)}% ({fold.isMetrics.profitFactor.toFixed(2)})
                      </span>
                    </div>
                    <div className="mt-0.5 flex items-center justify-between font-mono text-[10px] tabular-nums-data">
                      <span className="text-muted-foreground">
                        OOS {fold.oosRange[0]}–{fold.oosRange[1]}
                      </span>
                      <span
                        className={
                          fold.oosMetrics.totalReturnPct >= 0
                            ? "font-semibold text-emerald-600 dark:text-emerald-400"
                            : "font-semibold text-rose-600 dark:text-rose-400"
                        }
                      >
                        {fold.oosMetrics.totalReturnPct >= 0 ? "+" : ""}
                        {fold.oosMetrics.totalReturnPct.toFixed(1)}% ({fold.oosMetrics.profitFactor.toFixed(2)})
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="border-b border-border pb-4">
          <CardTitle>Backtest Trade Ledger</CardTitle>
          <CardDescription>
            Net outcomes after {bt.feeBps} bps taker fees and {bt.slippageBps} bps modeled slippage.
          </CardDescription>
        </CardHeader>
        <CardContent className="px-0 pb-0">
          {bt.trades.length === 0 ? (
            <div className="px-5 py-8 text-center text-xs text-muted-foreground">
              No closed trades triggered under the current parameter combination. Adjust ZigZag period or disable MTF lock to widen candidate setups.
            </div>
          ) : (
            <Table containerLabel="Non-repainting backtest trade log">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>Closed At</TableHead>
                  <TableHead>Symbol</TableHead>
                  <TableHead>Direction</TableHead>
                  <TableHead>Pattern</TableHead>
                  <TableHead className="text-right">Lag</TableHead>
                  <TableHead className="text-right">Entry</TableHead>
                  <TableHead className="text-right">Exit</TableHead>
                  <TableHead className="text-right">R-Mult</TableHead>
                  <TableHead className="text-right">Net PnL</TableHead>
                  <TableHead className="text-right">Result</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {bt.trades.map((trade) => (
                  <TableRow key={trade.id}>
                    <TableCell className="font-mono text-muted-foreground tabular-nums-data">
                      {trade.closedAt}
                    </TableCell>
                    <TableCell className="font-medium">{trade.symbol}</TableCell>
                    <TableCell>
                      <Badge
                        variant={trade.direction === "LONG" ? "long" : "short"}
                      >
                        {trade.direction}
                      </Badge>
                    </TableCell>
                    <TableCell className="font-mono text-[11px] text-muted-foreground">
                      {trade.pattern}
                    </TableCell>
                    <TableCell className="text-right font-mono text-muted-foreground tabular-nums-data">
                      +{trade.confirmationLagBars} bars
                    </TableCell>
                    <TableCell className="text-right font-mono tabular-nums-data">
                      ${formatPrice(trade.entryPrice)}
                    </TableCell>
                    <TableCell className="text-right font-mono tabular-nums-data">
                      ${formatPrice(trade.exitPrice)}
                    </TableCell>
                    <TableCell
                      className={`text-right font-mono tabular-nums-data ${
                        trade.rMultiple >= 0
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-rose-600 dark:text-rose-400"
                      }`}
                    >
                      {trade.rMultiple >= 0 ? "+" : ""}
                      {trade.rMultiple.toFixed(2)}R
                    </TableCell>
                    <TableCell
                      className={`text-right font-mono tabular-nums-data ${
                        trade.netPnlUsd >= 0
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-rose-600 dark:text-rose-400"
                      }`}
                    >
                      {trade.netPnlUsd >= 0 ? "+" : ""}$
                      {Math.abs(trade.netPnlUsd).toFixed(2)} (
                      {trade.netPnlPct >= 0 ? "+" : ""}
                      {trade.netPnlPct.toFixed(2)}%)
                    </TableCell>
                    <TableCell className="text-right">
                      <Badge variant={trade.outcome === "WIN" ? "long" : "short"}>
                        {trade.outcome}
                      </Badge>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
