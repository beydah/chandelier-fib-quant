"use client";

import * as React from "react";
import {
  Activity,
  ArrowLeftRight,
  CandlestickChart,
  FlaskConical,
  PanelLeft,
  Radio,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import type { ViewId } from "@/lib/types";
import { cn } from "@/lib/utils";

export interface NavItem {
  id: ViewId;
  label: string;
  shortLabel: string;
  testId: string;
  icon: React.ComponentType<{ className?: string }>;
}

export const NAV_ITEMS: NavItem[] = [
  {
    id: "scanner",
    label: "Scanner & Live Signals",
    shortLabel: "Scanner",
    testId: "nav-scanner",
    icon: Activity,
  },
  {
    id: "inspector",
    label: "ZigZag & Fib Inspector",
    shortLabel: "Inspector",
    testId: "nav-inspector",
    icon: CandlestickChart,
  },
  {
    id: "backtest",
    label: "Non-Repainting Backtest Lab",
    shortLabel: "Backtest",
    testId: "nav-backtest",
    icon: FlaskConical,
  },
  {
    id: "telemetry",
    label: "Streams, Settings & Telemetry",
    shortLabel: "Telemetry",
    testId: "nav-telemetry",
    icon: Radio,
  },
  {
    id: "execution",
    label: "Execution & Exchanges",
    shortLabel: "Execution",
    testId: "nav-execution",
    icon: ArrowLeftRight,
  },
];

interface AppSidebarProps {
  activeView: ViewId;
  onSelectView: (view: ViewId) => void;
  collapsed: boolean;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  dataSource: "live" | "snapshot";
  scannerStatus: "running" | "waiting" | "stopped";
}

export function SidebarTrigger({
  onClick,
  collapsed,
}: {
  onClick: () => void;
  collapsed: boolean;
}) {
  return (
    <Button
      variant="ghost"
      size="icon"
      onClick={onClick}
      aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
      data-testid="sidebar-trigger"
      className="h-8 w-8 text-muted-foreground hover:text-foreground"
    >
      <PanelLeft className="h-4 w-4" aria-hidden="true" />
    </Button>
  );
}

export function AppSidebar({
  activeView,
  onSelectView,
  collapsed,
  mobileOpen,
  onCloseMobile,
  dataSource,
  scannerStatus,
}: AppSidebarProps) {
  return (
    <>
      {mobileOpen ? (
        <div
          className="fixed inset-0 z-40 bg-black/50 lg:hidden"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      ) : null}

      <aside
        aria-label="Primary navigation"
        className={cn(
          "fixed inset-y-0 left-0 z-50 flex flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground transition-[width,transform] duration-200 lg:static lg:translate-x-0",
          collapsed ? "lg:w-14" : "lg:w-60",
          mobileOpen ? "w-60 translate-x-0" : "-translate-x-full lg:translate-x-0"
        )}
      >
        <div
          className={cn(
            "flex h-12 shrink-0 items-center border-b border-sidebar-border px-3",
            collapsed ? "lg:justify-center lg:px-2" : "justify-between"
          )}
        >
          <div className="flex items-center gap-2.5 overflow-hidden">
            <span
              className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md border border-border bg-card font-mono text-[11px] font-semibold"
              aria-hidden="true"
            >
              BV5
            </span>
            <span
              className={cn(
                "truncate text-xs font-semibold tracking-tight",
                collapsed && "lg:hidden"
              )}
            >
              Bybit Scanner · V5 Linear
            </span>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-2" aria-label="Control plane sections">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = activeView === item.id;
            return (
              <button
                key={item.id}
                type="button"
                data-testid={item.testId}
                aria-current={isActive ? "page" : undefined}
                onClick={() => {
                  onSelectView(item.id);
                  onCloseMobile();
                }}
                title={collapsed ? item.label : undefined}
                className={cn(
                  "flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-xs font-medium transition-colors duration-150 cursor-pointer",
                  collapsed && "lg:justify-center lg:px-0",
                  isActive
                    ? "bg-sidebar-accent text-sidebar-accent-foreground"
                    : "text-muted-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-foreground"
                )}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span className={cn("truncate", collapsed && "lg:hidden")}>
                  {item.label}
                </span>
              </button>
            );
          })}
        </nav>

        <Separator />

        <div
          className={cn(
            "p-3 text-[11px] text-muted-foreground",
            collapsed && "lg:flex lg:justify-center lg:px-2"
          )}
        >
          <div className="flex items-center gap-2">
            <span
              className={cn(
                "h-2 w-2 shrink-0 rounded-full",
                scannerStatus === "running"
                  ? "bg-emerald-500"
                  : scannerStatus === "waiting"
                  ? "bg-amber-500"
                  : "bg-zinc-500"
              )}
              aria-hidden="true"
            />
            <span className={cn("truncate", collapsed && "lg:hidden")}>
              Engine: {scannerStatus} ·{" "}
              {dataSource === "live" ? "FastAPI Live" : "Snapshot Mode"}
            </span>
          </div>
        </div>
      </aside>
    </>
  );
}
