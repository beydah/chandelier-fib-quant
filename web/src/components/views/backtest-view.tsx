"use client";

import * as React from "react";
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
import { BACKTEST_SNAPSHOT } from "@/lib/demo-data";
import { formatPrice } from "@/lib/utils";

export function BacktestView() {
  const [mounted, setMounted] = React.useState(false);
  React.useEffect(() => {
    setMounted(true);
  }, []);

  const bt = BACKTEST_SNAPSHOT;

  return (
    <div data-testid="view-backtest" className="space-y-4">
      <Card>
        <CardHeader className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between border-b border-border pb-4">
          <div>
            <CardTitle>Confirmation-Lagged Equity Curve</CardTitle>
            <CardDescription>
              {bt.windowLabel} · Enforces +{bt.confirmationLagBars}-bar pivot confirmation lag to prevent ZigZag repainting.
            </CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant="long">Net +{bt.netReturnPct.toFixed(1)}%</Badge>
            <Badge variant="secondary">Max DD {bt.maxDrawdownPct.toFixed(1)}%</Badge>
          </div>
        </CardHeader>
        <CardContent className="pt-4">
          <div className="h-[280px] w-full">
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
                    domain={[9500, 19500]}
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
                        ? "Non-Repainting (+10 bar lag)"
                        : "Naive Unconfirmed (Look-ahead)",
                    ]}
                  />
                  <Area
                    type="monotone"
                    dataKey="naiveEquity"
                    stroke="#71717a"
                    strokeDasharray="4 4"
                    fill="transparent"
                    strokeWidth={1.25}
                    isAnimationActive={false}
                  />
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

          <div className="flex flex-wrap items-center gap-y-3">
            <div className="pr-6">
              <div className="text-[11px] text-muted-foreground">Long Win Rate</div>
              <div className="font-mono text-sm font-semibold text-emerald-600 dark:text-emerald-400 tabular-nums-data">
                {bt.longWinRate.toFixed(1)}%
              </div>
            </div>
            <Separator orientation="vertical" className="mr-6 h-8 hidden sm:block" />
            <div className="pr-6">
              <div className="text-[11px] text-muted-foreground">Short Win Rate</div>
              <div className="font-mono text-sm font-semibold text-rose-600 dark:text-rose-400 tabular-nums-data">
                {bt.shortWinRate.toFixed(1)}%
              </div>
            </div>
            <Separator orientation="vertical" className="mr-6 h-8 hidden sm:block" />
            <div className="pr-6">
              <div className="text-[11px] text-muted-foreground">Profit Factor</div>
              <div className="font-mono text-sm font-semibold tabular-nums-data">
                {bt.profitFactor.toFixed(2)}
              </div>
            </div>
            <Separator orientation="vertical" className="mr-6 h-8 hidden sm:block" />
            <div className="pr-6">
              <div className="text-[11px] text-muted-foreground">fee_bps</div>
              <div className="font-mono text-sm font-semibold tabular-nums-data">
                {bt.feeBps.toFixed(1)} bps
              </div>
            </div>
            <Separator orientation="vertical" className="mr-6 h-8 hidden sm:block" />
            <div>
              <div className="text-[11px] text-muted-foreground">slippage_bps</div>
              <div className="font-mono text-sm font-semibold tabular-nums-data">
                {bt.slippageBps.toFixed(1)} bps
              </div>
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="border-b border-border pb-4">
          <CardTitle>Backtest Trade Ledger</CardTitle>
          <CardDescription>
            Net outcomes after {bt.feeBps} bps taker fees and {bt.slippageBps} bps modeled slippage.
          </CardDescription>
        </CardHeader>
        <CardContent className="px-0 pb-0">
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
        </CardContent>
      </Card>
    </div>
  );
}
