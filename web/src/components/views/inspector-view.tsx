"use client";

import * as React from "react";
import {
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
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
import { INSPECTOR_SNAPSHOTS } from "@/lib/demo-data";
import type { FibLevels, SymbolTicker } from "@/lib/types";
import { formatPrice } from "@/lib/utils";

interface InspectorViewProps {
  selectedSymbol: SymbolTicker;
  liveMarkOverride?: number;
}

const FIB_LEVEL_META: {
  key: keyof FibLevels;
  role: string;
  stroke: string;
}[] = [
  { key: "0.0", role: "Swing B Origin", stroke: "#71717a" },
  { key: "0.382", role: "Chain Step 1 Retrace", stroke: "#a1a1aa" },
  { key: "0.500", role: "Equilibrium Pivot", stroke: "#a1a1aa" },
  { key: "0.618", role: "Golden Pocket Entry", stroke: "#10b981" },
  { key: "0.786", role: "Deep Retrace Guard", stroke: "#a1a1aa" },
  { key: "1.000", role: "Swing X Target", stroke: "#10b981" },
  { key: "1.272", role: "Invalidation Stop Loss", stroke: "#f43f5e" },
];

export function InspectorView({
  selectedSymbol,
  liveMarkOverride,
}: InspectorViewProps) {
  const [mounted, setMounted] = React.useState(false);
  React.useEffect(() => {
    setMounted(true);
  }, []);

  const snapshot = INSPECTOR_SNAPSHOTS[selectedSymbol];
  const markPrice = liveMarkOverride ?? snapshot.markPrice;

  const seriesWithOverlay = React.useMemo(() => {
    const pts = snapshot.series.map((p, idx) =>
      idx === snapshot.series.length - 1 ? { ...p, close: markPrice } : p
    );
    return pts;
  }, [snapshot.series, markPrice]);

  const domainBounds = React.useMemo(() => {
    const values = [
      ...seriesWithOverlay.map((d) => d.close),
      ...Object.values(snapshot.fibLevels),
    ];
    const min = Math.min(...values);
    const max = Math.max(...values);
    const pad = (max - min) * 0.08 || 1;
    return [min - pad, max + pad] as [number, number];
  }, [seriesWithOverlay, snapshot.fibLevels]);

  return (
    <div
      data-testid="view-inspector"
      className="grid grid-cols-1 gap-4 xl:grid-cols-12"
    >
      <Card className="xl:col-span-8">
        <CardHeader className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between border-b border-border pb-4">
          <div>
            <CardTitle>
              {snapshot.symbol} · ZigZag &amp; Fibonacci Retracement ({snapshot.timeframe})
            </CardTitle>
            <CardDescription>
              Linear perpetual closes overlaid with confirmed {snapshot.pattern} pivots (period={snapshot.zigzagPeriod}).
            </CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant={snapshot.direction === "LONG" ? "long" : "short"}>
              {snapshot.direction} · {snapshot.pattern}
            </Badge>
            <Badge variant="secondary" className="font-mono tabular-nums-data">
              Mark ${formatPrice(markPrice)}
            </Badge>
          </div>
        </CardHeader>
        <CardContent className="pt-4">
          <div className="h-[340px] w-full">
            {mounted ? (
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart
                  data={seriesWithOverlay}
                  margin={{ top: 12, right: 54, left: 6, bottom: 4 }}
                >
                  <CartesianGrid
                    stroke="var(--border)"
                    strokeDasharray="3 3"
                    vertical={false}
                  />
                  <XAxis
                    dataKey="time"
                    tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
                    axisLine={{ stroke: "var(--border)" }}
                    tickLine={false}
                  />
                  <YAxis
                    domain={domainBounds}
                    tickFormatter={(val: number) => formatPrice(val)}
                    tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
                    axisLine={false}
                    tickLine={false}
                    width={72}
                  />
                  <RechartsTooltip
                    contentStyle={{
                      backgroundColor: "var(--popover)",
                      borderColor: "var(--border)",
                      borderRadius: "6px",
                      fontSize: "12px",
                      color: "var(--popover-foreground)",
                    }}
                    formatter={(val, name) => [
                      `$${formatPrice(Number(val))}`,
                      name === "close" ? "Close" : "ZigZag Pivot",
                    ]}
                  />
                  {FIB_LEVEL_META.map((lvl) => (
                    <ReferenceLine
                      key={lvl.key}
                      y={snapshot.fibLevels[lvl.key]}
                      stroke={lvl.stroke}
                      strokeDasharray={
                        lvl.key === "0.618" || lvl.key === "1.272" ? "4 2" : "2 4"
                      }
                      strokeOpacity={0.75}
                      label={{
                        value: `${lvl.key}`,
                        position: "right",
                        fill: lvl.stroke,
                        fontSize: 10,
                      }}
                    />
                  ))}
                  <Line
                    type="monotone"
                    dataKey="close"
                    stroke="var(--foreground)"
                    strokeWidth={1.75}
                    dot={false}
                    isAnimationActive={false}
                  />
                  <Line
                    type="linear"
                    dataKey="zigzagPrice"
                    connectNulls
                    stroke="#71717a"
                    strokeWidth={1.25}
                    strokeDasharray="4 3"
                    dot={false}
                    isAnimationActive={false}
                  />
                  <Scatter
                    dataKey="zigzagPrice"
                    fill="#10b981"
                    isAnimationActive={false}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            ) : (
              <div className="flex h-full w-full items-center justify-center text-xs text-muted-foreground">
                Initializing linear perpetual series...
              </div>
            )}
          </div>
          <Separator className="my-4" />
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 text-xs">
            <div>
              <div className="text-[11px] text-muted-foreground">Anchor A</div>
              <div className="font-mono font-medium tabular-nums-data">
                ${formatPrice(snapshot.anchorA)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-muted-foreground">Anchor X</div>
              <div className="font-mono font-medium tabular-nums-data">
                ${formatPrice(snapshot.anchorX)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-muted-foreground">Anchor B</div>
              <div className="font-mono font-medium tabular-nums-data">
                ${formatPrice(snapshot.anchorB)}
              </div>
            </div>
            <div>
              <div className="text-[11px] text-muted-foreground">Swing Span</div>
              <div className="font-mono font-medium tabular-nums-data">
                {(
                  (Math.abs(snapshot.anchorB - snapshot.anchorX) /
                    snapshot.anchorX) *
                  100
                ).toFixed(2)}
                %
              </div>
            </div>
          </div>
        </CardContent>
      </Card>

      <Card className="xl:col-span-4">
        <CardHeader className="border-b border-border pb-4">
          <CardTitle>AxB Fibonacci Matrix</CardTitle>
          <CardDescription>
            Exact retracement and invalidation levels for {snapshot.symbol}.
          </CardDescription>
        </CardHeader>
        <CardContent className="px-0 pb-0">
          <Table containerLabel="Fibonacci level table">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Level</TableHead>
                <TableHead>Role</TableHead>
                <TableHead className="text-right">Price</TableHead>
                <TableHead className="text-right">Dist</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {FIB_LEVEL_META.map((lvl) => {
                const levelPrice = snapshot.fibLevels[lvl.key];
                const distPct = ((levelPrice - markPrice) / markPrice) * 100;
                return (
                  <TableRow key={lvl.key}>
                    <TableCell className="font-mono font-medium">
                      {lvl.key}
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {lvl.role}
                    </TableCell>
                    <TableCell className="text-right font-mono tabular-nums-data">
                      ${formatPrice(levelPrice)}
                    </TableCell>
                    <TableCell
                      className={`text-right font-mono tabular-nums-data ${
                        lvl.key === "1.272"
                          ? "text-rose-600 dark:text-rose-400"
                          : lvl.key === "1.000" || lvl.key === "0.618"
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-muted-foreground"
                      }`}
                    >
                      {distPct >= 0 ? "+" : ""}
                      {distPct.toFixed(2)}%
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  );
}
