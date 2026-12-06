"use client";

import * as React from "react";
import { Radio, Save, ShieldCheck } from "lucide-react";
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
import { updateScannerSettings } from "@/lib/api-client";
import type {
  ScannerSettings,
  StreamStatus,
  TelemetrySnapshot,
} from "@/lib/types";

interface TelemetryViewProps {
  stream: StreamStatus;
  settings: ScannerSettings;
  telemetry: TelemetrySnapshot;
  onSettingsUpdated: (next: ScannerSettings) => void;
}

export function TelemetryView({
  stream,
  settings,
  telemetry,
  onSettingsUpdated,
}: TelemetryViewProps) {
  const [draft, setDraft] = React.useState<ScannerSettings>(settings);
  const [saveNotice, setSaveNotice] = React.useState<string | null>(null);
  const [saving, setSaving] = React.useState(false);

  React.useEffect(() => {
    setDraft(settings);
  }, [settings]);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setSaveNotice(null);
    const res = await updateScannerSettings(draft);
    onSettingsUpdated(res.settings);
    setSaveNotice(
      res.live
        ? "Persisted to FastAPI /api/v1/settings."
        : "Updated local session snapshot (FastAPI offline)."
    );
    setSaving(false);
  }

  return (
    <div
      data-testid="view-telemetry"
      className="grid grid-cols-1 gap-4 xl:grid-cols-12"
    >
      <Card className="xl:col-span-6">
        <CardHeader className="flex flex-row items-start justify-between gap-2 border-b border-border pb-4">
          <div>
            <CardTitle className="flex items-center gap-1.5">
              <Radio className="h-4 w-4 text-emerald-500" aria-hidden="true" />
              <span>Bybit V5 Linear WebSocket Stream</span>
            </CardTitle>
            <CardDescription className="font-mono text-[11px]">
              {stream.endpoint}
            </CardDescription>
          </div>
          <Badge variant={stream.state === "CONNECTED" ? "long" : "warning"}>
            {stream.state} · {stream.heartbeatIntervalSec}s ping
          </Badge>
        </CardHeader>
        <CardContent className="pt-4">
          <div className="space-y-0">
            <div className="flex items-center justify-between py-2 text-xs">
              <span className="text-muted-foreground">Heartbeat Interval</span>
              <span className="font-mono tabular-nums-data">
                Every {stream.heartbeatIntervalSec}s (`op: ping`)
              </span>
            </div>
            <Separator />
            <div className="flex items-center justify-between py-2 text-xs">
              <span className="text-muted-foreground">Last Pong / RTT</span>
              <span className="font-mono tabular-nums-data">
                {stream.lastPongAgoSec}s ago · {stream.pongRttMs} ms
              </span>
            </div>
            <Separator />
            <div className="flex items-center justify-between py-2 text-xs">
              <span className="text-muted-foreground">
                Confirmed Bars Received (confirm=true)
              </span>
              <span
                data-testid="ws-confirmed-bars"
                className="font-mono font-medium text-emerald-600 dark:text-emerald-400 tabular-nums-data"
              >
                {stream.confirmedBarsReceived.toLocaleString("en-US")}
              </span>
            </div>
            <Separator />
            <div className="flex items-center justify-between py-2 text-xs">
              <span className="text-muted-foreground">WS-Triggered Scans</span>
              <span
                data-testid="ws-triggered-scans"
                className="font-mono font-medium tabular-nums-data"
              >
                {stream.wsTriggeredScans.toLocaleString("en-US")}
              </span>
            </div>
            <Separator />
            <div className="flex items-center justify-between py-2 text-xs">
              <span className="text-muted-foreground">WS Warm-Up Seeded Bars</span>
              <span
                data-testid="ws-warmed-bars"
                className="font-mono font-medium text-emerald-600 dark:text-emerald-400 tabular-nums-data"
              >
                {stream.warmedBarsTotal.toLocaleString("en-US")}
              </span>
            </div>
            <Separator />
            <div className="flex items-center justify-between py-2 text-xs">
              <span className="text-muted-foreground">Reconnects (24h)</span>
              <span className="font-mono tabular-nums-data">
                {stream.reconnects24h}
              </span>
            </div>
            <Separator />
            <div className="flex items-center justify-between py-2 text-xs">
              <span className="text-muted-foreground">REST Rate Limit Headroom</span>
              <span className="font-mono tabular-nums-data">
                {stream.rateLimitHeadroomPct}%
              </span>
            </div>
            <Separator />
            <div className="pt-3">
              <div className="mb-2 text-[11px] font-medium text-muted-foreground">
                Active Public Linear Subscriptions
              </div>
              <div className="flex flex-wrap gap-1.5">
                {stream.subscribedTopics.map((topic) => (
                  <Badge key={topic} variant="outline" className="font-mono">
                    {topic}
                  </Badge>
                ))}
              </div>
            </div>
          </div>
        </CardContent>
      </Card>

      <Card className="xl:col-span-6">
        <CardHeader className="border-b border-border pb-4">
          <CardTitle>Scanner Configuration</CardTitle>
          <CardDescription>
            Runtime thresholds synced with `/api/v1/settings` and SQLite `settings` store.
          </CardDescription>
        </CardHeader>
        <CardContent className="pt-4">
          <form onSubmit={handleSave} className="space-y-3">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <label className="space-y-1 text-xs">
                <span className="text-[11px] text-muted-foreground">Parity</span>
                <input
                  type="text"
                  value={draft.parity}
                  onChange={(e) =>
                    setDraft({ ...draft, parity: e.target.value.toUpperCase() })
                  }
                  className="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs"
                />
              </label>
              <label className="space-y-1 text-xs">
                <span className="text-[11px] text-muted-foreground">
                  ZigZag Period
                </span>
                <input
                  type="number"
                  min={3}
                  max={50}
                  value={draft.zigzag_period}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      zigzag_period: Number(e.target.value) || 10,
                    })
                  }
                  className="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs tabular-nums-data"
                />
              </label>
              <label className="space-y-1 text-xs">
                <span className="text-[11px] text-muted-foreground">
                  Primary TF
                </span>
                <input
                  type="text"
                  value={draft.period_1}
                  onChange={(e) =>
                    setDraft({ ...draft, period_1: e.target.value })
                  }
                  className="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs"
                />
              </label>
              <label className="space-y-1 text-xs">
                <span className="text-[11px] text-muted-foreground">
                  Secondary TF
                </span>
                <input
                  type="text"
                  value={draft.period_2}
                  onChange={(e) =>
                    setDraft({ ...draft, period_2: e.target.value })
                  }
                  className="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs"
                />
              </label>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <label className="space-y-1 text-xs">
                <span className="text-[11px] text-muted-foreground">
                  Min Leverage
                </span>
                <input
                  type="number"
                  min={1}
                  max={100}
                  value={draft.min_leverage}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      min_leverage: Number(e.target.value) || 1,
                    })
                  }
                  className="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs tabular-nums-data"
                />
              </label>
              <label className="space-y-1 text-xs">
                <span className="text-[11px] text-muted-foreground">
                  Min 24h Volume (USDT)
                </span>
                <input
                  type="number"
                  step={1000000}
                  value={draft.min_volume}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      min_volume: Number(e.target.value) || 0,
                    })
                  }
                  className="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs tabular-nums-data"
                />
              </label>
              <label className="space-y-1 text-xs">
                <span className="text-[11px] text-muted-foreground">
                  Cycle Wait (sec)
                </span>
                <input
                  type="number"
                  min={5}
                  max={3600}
                  value={draft.wait_time}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      wait_time: Number(e.target.value) || 60,
                    })
                  }
                  className="h-8 w-full rounded-md border border-input bg-background px-2.5 font-mono text-xs tabular-nums-data"
                />
              </label>
            </div>

            <Separator />

            <div className="flex items-center justify-between gap-4 py-1">
              <div>
                <div className="text-xs font-medium">1h MTF Trend Lock</div>
                <div className="text-[11px] text-muted-foreground">
                  Require higher-timeframe EMA20/EMA50 and ZigZag trend alignment before signal emission.
                </div>
              </div>
              <Switch
                data-testid="switch-mtf-enabled"
                aria-label="Toggle 1h MTF Trend Lock"
                checked={draft.mtf_enabled}
                onCheckedChange={(checked) =>
                  setDraft({ ...draft, mtf_enabled: checked })
                }
              />
            </div>

            <Separator />

            <div className="flex items-center justify-between gap-4 py-1">
              <div>
                <div className="text-xs font-medium">
                  confirm=true Live WS Kline Trigger
                </div>
                <div className="text-[11px] text-muted-foreground">
                  Dispatch event-driven symbol scans immediately upon confirmed WebSocket bar closes.
                </div>
              </div>
              <Switch
                data-testid="switch-ws-trigger-enabled"
                aria-label="Toggle confirm=true Live WS Kline Trigger"
                checked={draft.ws_trigger_enabled}
                onCheckedChange={(checked) =>
                  setDraft({ ...draft, ws_trigger_enabled: checked })
                }
              />
            </div>

            <Separator />

            <div className="flex items-center justify-between gap-4 py-1">
              <div>
                <div className="text-xs font-medium">
                  +1R Breakeven &amp; ATR Trailing
                </div>
                <div className="text-[11px] text-muted-foreground">
                  Move stop to breakeven at +1.0R peak excursion and ratchet via 2.2 x ATR14.
                </div>
              </div>
              <Switch
                data-testid="switch-trailing-stop-enabled"
                aria-label="Toggle +1R Breakeven and ATR Trailing"
                checked={draft.trailing_stop_enabled}
                onCheckedChange={(checked) =>
                  setDraft({ ...draft, trailing_stop_enabled: checked })
                }
              />
            </div>

            <Separator />

            <div className="flex items-center justify-between gap-4 py-1">
              <div>
                <div className="text-xs font-medium">
                  Non-Repainting Bar Confirmation Lock
                </div>
                <div className="text-[11px] text-muted-foreground">
                  Require full +zigzag_period trailing bars before emitting signal.
                </div>
              </div>
              <Switch
                aria-label="Toggle non-repainting confirmation lock"
                checked={draft.non_repainting_confirmation}
                onCheckedChange={(checked) =>
                  setDraft({ ...draft, non_repainting_confirmation: checked })
                }
              />
            </div>

            <Separator />

            <div className="flex items-center justify-between gap-4 py-1">
              <div>
                <div className="text-xs font-medium">
                  Telegram Subscriber Alerts
                </div>
                <div className="text-[11px] text-muted-foreground">
                  Broadcast chain-validated LONG/SHORT signals to active chat IDs.
                </div>
              </div>
              <Switch
                aria-label="Toggle Telegram subscriber alerts"
                checked={draft.telegram_alerts_enabled}
                onCheckedChange={(checked) =>
                  setDraft({ ...draft, telegram_alerts_enabled: checked })
                }
              />
            </div>

            <div className="flex items-center justify-between pt-2">
              <span className="text-[11px] text-muted-foreground">
                {saveNotice ?? "Changes sync directly to FastAPI when connected."}
              </span>
              <Button type="submit" size="sm" disabled={saving}>
                <Save className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{saving ? "Saving..." : "Apply Config"}</span>
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Card className="xl:col-span-5">
        <CardHeader className="border-b border-border pb-4">
          <CardTitle className="flex items-center gap-1.5">
            <ShieldCheck className="h-4 w-4 text-emerald-500" aria-hidden="true" />
            <span>Security Guard Checklist</span>
          </CardTitle>
          <CardDescription>
            Zero-secret boundary and non-custodial execution posture.
          </CardDescription>
        </CardHeader>
        <CardContent className="pt-2">
          <div className="space-y-0">
            {telemetry.securityGuards.map((guard, idx) => (
              <React.Fragment key={guard.id}>
                <div className="flex items-start justify-between gap-3 py-3">
                  <div className="space-y-0.5">
                    <div className="text-xs font-medium">{guard.control}</div>
                    <p className="text-[11px] leading-snug text-muted-foreground">
                      {guard.detail}
                    </p>
                  </div>
                  <Badge variant={guard.status === "PASS" ? "long" : "warning"}>
                    {guard.status}
                  </Badge>
                </div>
                {idx < telemetry.securityGuards.length - 1 ? <Separator /> : null}
              </React.Fragment>
            ))}
          </div>
        </CardContent>
      </Card>

      <Card className="xl:col-span-7">
        <CardHeader className="flex flex-row items-start justify-between gap-2 border-b border-border pb-4">
          <div>
            <CardTitle>Prometheus /metrics Counters</CardTitle>
            <CardDescription>{telemetry.pythonRuntime}</CardDescription>
          </div>
          <Badge variant="outline" className="font-mono">
            GET {telemetry.metricsEndpoint}
          </Badge>
        </CardHeader>
        <CardContent className="px-0 pb-0">
          <Table containerLabel="Prometheus telemetry counters">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Metric</TableHead>
                <TableHead>Type</TableHead>
                <TableHead className="text-right">Value</TableHead>
                <TableHead>Description</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {telemetry.metrics.map((m) => (
                <TableRow key={m.name}>
                  <TableCell className="font-mono text-[11px] font-medium">
                    {m.name}
                  </TableCell>
                  <TableCell>
                    <Badge variant="secondary" className="font-mono">
                      {m.type}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-right font-mono tabular-nums-data">
                    {m.value.toLocaleString("en-US")} {m.unit}
                  </TableCell>
                  <TableCell className="whitespace-normal text-[11px] leading-snug text-muted-foreground">
                    {m.help}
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
