import { INITIAL_CONTROL_PLANE_SNAPSHOT } from "./demo-data";
import type {
  ControlPlaneSnapshot,
  ScannerSettings,
  ScannerSignal,
  ScannerStatus,
  StreamStatus,
  TelemetrySnapshot,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/+$/, "") || "";

const API_KEY = process.env.NEXT_PUBLIC_API_KEY || "";

function buildHeaders(extra?: HeadersInit): HeadersInit {
  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  if (API_KEY) {
    headers["X-API-Key"] = API_KEY;
  }
  if (extra && typeof extra === "object" && !Array.isArray(extra)) {
    Object.assign(headers, extra);
  }
  return headers;
}

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T | null> {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 1800);
    const response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: buildHeaders(init?.headers),
      signal: controller.signal,
      cache: "no-store",
    });
    clearTimeout(timer);
    if (!response.ok) return null;
    return (await response.json()) as T;
  } catch {
    return null;
  }
}

export async function fetchControlPlaneSnapshot(): Promise<ControlPlaneSnapshot> {
  const [statusRaw, signalsRaw, settingsRaw, streamRaw, telemetryRaw] =
    await Promise.all([
      fetchJson<Partial<ScannerStatus> & Record<string, unknown>>("/api/v1/status"),
      fetchJson<{ signals?: ScannerSignal[] } | ScannerSignal[]>("/api/v1/signals"),
      fetchJson<Partial<ScannerSettings>>("/api/v1/settings"),
      fetchJson<Partial<StreamStatus>>("/api/v1/streams/status"),
      fetchJson<Partial<TelemetrySnapshot>>("/api/v1/telemetry"),
    ]);

  const anyLive = [statusRaw, signalsRaw, settingsRaw, streamRaw, telemetryRaw].some(
    (entry) =>
      entry &&
      typeof entry === "object" &&
      (!("dataSource" in entry) ||
        (entry as { dataSource?: string }).dataSource !== "snapshot")
  );

  const fallback = INITIAL_CONTROL_PLANE_SNAPSHOT;

  const status: ScannerStatus = statusRaw
    ? {
        status:
          statusRaw.status === "running" ||
          statusRaw.status === "waiting" ||
          statusRaw.status === "stopped"
            ? statusRaw.status
            : fallback.status.status,
        totalSymbols:
          typeof statusRaw.totalSymbols === "number"
            ? statusRaw.totalSymbols
            : typeof statusRaw.total_symbols === "number"
            ? statusRaw.total_symbols
            : fallback.status.totalSymbols,
        scannedSymbols:
          typeof statusRaw.scannedSymbols === "number"
            ? statusRaw.scannedSymbols
            : typeof statusRaw.scanned_symbols === "number"
            ? statusRaw.scanned_symbols
            : fallback.status.scannedSymbols,
        activeSignals24h:
          typeof statusRaw.activeSignals24h === "number"
            ? statusRaw.activeSignals24h
            : typeof statusRaw.found_signals === "number"
            ? statusRaw.found_signals
            : fallback.status.activeSignals24h,
        avgRrRatio:
          typeof statusRaw.avgRrRatio === "number"
            ? statusRaw.avgRrRatio
            : fallback.status.avgRrRatio,
        backtestProfitFactor:
          typeof statusRaw.backtestProfitFactor === "number"
            ? statusRaw.backtestProfitFactor
            : fallback.status.backtestProfitFactor,
        scanCycleLatencyMs:
          typeof statusRaw.scanCycleLatencyMs === "number"
            ? statusRaw.scanCycleLatencyMs
            : fallback.status.scanCycleLatencyMs,
        currentSymbol:
          typeof statusRaw.currentSymbol === "string"
            ? statusRaw.currentSymbol
            : typeof statusRaw.current_symbol === "string"
            ? statusRaw.current_symbol
            : fallback.status.currentSymbol,
        currentPeriod:
          typeof statusRaw.currentPeriod === "string"
            ? statusRaw.currentPeriod
            : typeof statusRaw.current_period === "string"
            ? statusRaw.current_period
            : fallback.status.currentPeriod,
        lastScanAt:
          typeof statusRaw.lastScanAt === "string"
            ? statusRaw.lastScanAt
            : fallback.status.lastScanAt,
      }
    : fallback.status;

  const signals: ScannerSignal[] = Array.isArray(signalsRaw)
    ? signalsRaw
    : signalsRaw && Array.isArray(signalsRaw.signals)
    ? signalsRaw.signals
    : fallback.signals;

  const settings: ScannerSettings = settingsRaw
    ? { ...fallback.settings, ...settingsRaw }
    : fallback.settings;

  const stream: StreamStatus = streamRaw
    ? { ...fallback.stream, ...streamRaw }
    : fallback.stream;

  const telemetry: TelemetrySnapshot = telemetryRaw
    ? { ...fallback.telemetry, ...telemetryRaw }
    : fallback.telemetry;

  return {
    dataSource: anyLive ? "live" : "snapshot",
    status,
    signals,
    settings,
    stream,
    telemetry,
  };
}

export async function updateScannerSettings(
  next: ScannerSettings
): Promise<{ ok: boolean; settings: ScannerSettings; live: boolean }> {
  const response = await fetchJson<
    ScannerSettings & { dataSource?: string }
  >("/api/v1/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(next),
  });

  if (response) {
    const isLive = response.dataSource !== "snapshot";
    return { ok: true, settings: { ...next, ...response }, live: isLive };
  }
  return { ok: true, settings: next, live: false };
}
