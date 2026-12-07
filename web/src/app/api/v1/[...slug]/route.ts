import { NextRequest, NextResponse } from "next/server";
import {
  buildDeterministicBacktest,
  buildDeterministicGeminiEvaluation,
  buildDeterministicWalkForward,
  cancelOfflineExecutionOrder,
  FEATURED_EXECUTION_EXCHANGES,
  flattenOfflineExecutionPositions,
  getOfflineExecutionSnapshot,
  getOfflineReconciliationStatus,
  getOfflineV3Profiles,
  INITIAL_CONTROL_PLANE_SNAPSHOT,
  INITIAL_PRIVATE_STREAM_STATUS,
  runOfflineReconciliation,
  submitOfflineExecutionOrder,
  TOTAL_CCXT_EXCHANGES,
  updateOfflineV3Profile,
} from "@/lib/demo-data";
import type {
  ExecutionOrderRequestPayload,
  FlattenPositionsRequestPayload,
} from "@/lib/types";

export const dynamic = "force-dynamic";

const FASTAPI_BASE = (
  process.env.FASTAPI_BASE_URL ||
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  "http://127.0.0.1:8000"
).replace(/\/+$/, "");

const COMPUTE_ENDPOINTS = new Set([
  "ai/evaluate",
  "backtest",
  "backtest/walk-forward",
  "execution/orders",
  "execution/flatten",
]);

function getOfflineFallback(path: string) {
  const snap = INITIAL_CONTROL_PLANE_SNAPSHOT;
  switch (path) {
    case "status":
      return { dataSource: "snapshot", ...snap.status };
    case "signals":
      return { dataSource: "snapshot", signals: snap.signals };
    case "settings":
      return { dataSource: "snapshot", ...snap.settings };
    case "streams/status":
      return { dataSource: "snapshot", ...snap.stream };
    case "telemetry":
      return { dataSource: "snapshot", ...snap.telemetry };
    case "execution/status":
      return getOfflineExecutionSnapshot();
    case "execution/exchanges":
      return {
        dataSource: "snapshot",
        totalCcxtExchanges: TOTAL_CCXT_EXCHANGES,
        featuredExchanges: FEATURED_EXECUTION_EXCHANGES,
      };
    case "execution/reconcile/status":
      return getOfflineReconciliationStatus();
    case "execution/private-stream":
      return INITIAL_PRIVATE_STREAM_STATUS;
    case "strategy/v3-profiles":
      return {
        dataSource: "snapshot",
        count: getOfflineV3Profiles().length,
        profiles: getOfflineV3Profiles(),
      };
    default:
      return null;
  }
}

async function handleSseStream(req: NextRequest): Promise<Response> {
  const targetUrl = `${FASTAPI_BASE}/api/v1/events/stream${req.nextUrl.search}`;
  const headers: Record<string, string> = {
    Accept: "text/event-stream",
    "Cache-Control": "no-cache",
  };
  const apiKey =
    req.headers.get("x-api-key") || process.env.NEXT_PUBLIC_API_KEY || "";
  if (apiKey) {
    headers["X-API-Key"] = apiKey;
  }

  const upstreamController = new AbortController();
  const connectTimer = setTimeout(() => upstreamController.abort(), 1400);

  const forwardAbort = () => upstreamController.abort();
  req.signal.addEventListener("abort", forwardAbort, { once: true });

  try {
    const upstream = await fetch(targetUrl, {
      method: "GET",
      headers,
      signal: upstreamController.signal,
      cache: "no-store",
    });
    clearTimeout(connectTimer);

    const contentType = upstream.headers.get("content-type") || "";
    if (
      upstream.ok &&
      upstream.body &&
      contentType.toLowerCase().includes("text/event-stream")
    ) {
      return new Response(upstream.body, {
        status: 200,
        headers: {
          "Content-Type": "text/event-stream; charset=utf-8",
          "Cache-Control": "no-cache, no-transform",
          Connection: "keep-alive",
          "X-Accel-Buffering": "no",
          "X-Bybit-Control-Source": "live",
        },
      });
    }
  } catch {
    clearTimeout(connectTimer);
    // Fall through to deterministic offline SSE stream
  }

  const encoder = new TextEncoder();
  let heartbeatTimer: ReturnType<typeof setInterval> | null = null;
  let closed = false;

  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      const cleanup = () => {
        if (closed) return;
        closed = true;
        if (heartbeatTimer) {
          clearInterval(heartbeatTimer);
          heartbeatTimer = null;
        }
        req.signal.removeEventListener("abort", forwardAbort);
      };

      const pushSnapshot = () => {
        if (closed) return;
        const snap = INITIAL_CONTROL_PLANE_SNAPSHOT;
        const payload = JSON.stringify({
          dataSource: "snapshot",
          timestamp: new Date().toISOString(),
          status: {
            ...snap.status,
            lastScanAt: `${new Date().toISOString().slice(11, 19)} UTC`,
          },
          signals: snap.signals,
          stream: snap.stream,
          telemetry: snap.telemetry,
        });
        controller.enqueue(
          encoder.encode(`event: snapshot\ndata: ${payload}\n\n`)
        );
      };

      try {
        pushSnapshot();
      } catch {
        cleanup();
        return;
      }

      heartbeatTimer = setInterval(() => {
        if (closed) return;
        try {
          controller.enqueue(encoder.encode(`: keep-alive\n\n`));
        } catch {
          cleanup();
        }
      }, 15000);

      req.signal.addEventListener(
        "abort",
        () => {
          cleanup();
          try {
            controller.close();
          } catch {
            // Stream already closed
          }
        },
        { once: true }
      );
    },
    cancel() {
      closed = true;
      if (heartbeatTimer) {
        clearInterval(heartbeatTimer);
        heartbeatTimer = null;
      }
      req.signal.removeEventListener("abort", forwardAbort);
    },
  });

  return new Response(stream, {
    status: 200,
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
      "X-Bybit-Control-Source": "snapshot",
    },
  });
}

async function proxyToFastApi(
  req: NextRequest,
  context: { params: Promise<{ slug: string[] }> }
) {
  const { slug } = await context.params;
  const subPath = slug.join("/");

  if (req.method === "GET" && subPath === "events/stream") {
    return handleSseStream(req);
  }

  const targetUrl = `${FASTAPI_BASE}/api/v1/${subPath}${req.nextUrl.search}`;

  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  const apiKey =
    req.headers.get("x-api-key") || process.env.NEXT_PUBLIC_API_KEY || "";
  if (apiKey) {
    headers["X-API-Key"] = apiKey;
  }
  const contentType = req.headers.get("content-type");
  if (contentType) {
    headers["Content-Type"] = contentType;
  }

  let rawBody: string | undefined;
  if (req.method !== "GET" && req.method !== "HEAD") {
    rawBody = await req.text();
  }

  const timeoutMs = COMPUTE_ENDPOINTS.has(subPath) ? 15000 : 1200;

  try {
    const upstream = await fetch(targetUrl, {
      method: req.method,
      headers,
      body: rawBody,
      signal: AbortSignal.timeout(timeoutMs),
      cache: "no-store",
    });

    if (upstream.ok) {
      const data = await upstream.json();
      return NextResponse.json(data, {
        status: upstream.status,
        headers: { "X-Bybit-Control-Source": "live" },
      });
    }

    if (upstream.status >= 400 && upstream.status < 500 && upstream.status !== 404) {
      const errData = await upstream.json().catch(() => ({
        detail: `Upstream error (${upstream.status})`,
      }));
      return NextResponse.json(errData, {
        status: upstream.status,
        headers: { "X-Bybit-Control-Source": "live" },
      });
    }
  } catch {
    // Fall through to deterministic offline snapshot fallback
  }

  if (req.method === "PUT" || req.method === "POST" || req.method === "DELETE") {
    let submitted: Record<string, unknown> = {};
    if (rawBody && rawBody.trim().length > 0) {
      try {
        const parsed = JSON.parse(rawBody);
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
          submitted = parsed as Record<string, unknown>;
        } else {
          return NextResponse.json(
            { error: "JSON payload must be an object" },
            { status: 400 }
          );
        }
      } catch {
        return NextResponse.json(
          { error: "Invalid JSON payload" },
          { status: 400 }
        );
      }
    }

    if (req.method === "POST" && subPath === "ai/evaluate") {
      return NextResponse.json(
        buildDeterministicGeminiEvaluation(submitted),
        {
          status: 200,
          headers: { "X-Bybit-Control-Source": "snapshot" },
        }
      );
    }

    if (req.method === "POST" && subPath === "backtest") {
      return NextResponse.json(
        buildDeterministicBacktest(submitted),
        {
          status: 200,
          headers: { "X-Bybit-Control-Source": "snapshot" },
        }
      );
    }

    if (req.method === "POST" && subPath === "backtest/walk-forward") {
      return NextResponse.json(
        buildDeterministicWalkForward(submitted),
        {
          status: 200,
          headers: { "X-Bybit-Control-Source": "snapshot" },
        }
      );
    }

    if (req.method === "POST" && subPath === "execution/orders") {
      const result = submitOfflineExecutionOrder(
        submitted as unknown as ExecutionOrderRequestPayload
      );
      if (result.error) {
        return NextResponse.json(
          { detail: result.error, dataSource: "snapshot" },
          {
            status: 422,
            headers: { "X-Bybit-Control-Source": "snapshot" },
          }
        );
      }
      return NextResponse.json(result.order, {
        status: 200,
        headers: { "X-Bybit-Control-Source": "snapshot" },
      });
    }

    const cancelMatch = subPath.match(/^execution\/orders\/([^/]+)\/cancel$/);
    if (
      (req.method === "POST" && cancelMatch) ||
      (req.method === "DELETE" && subPath.startsWith("execution/orders/"))
    ) {
      const clientOrderId = decodeURIComponent(
        cancelMatch ? cancelMatch[1] : subPath.replace("execution/orders/", "")
      );
      return NextResponse.json(cancelOfflineExecutionOrder(clientOrderId), {
        status: 200,
        headers: { "X-Bybit-Control-Source": "snapshot" },
      });
    }

    if (req.method === "POST" && subPath === "execution/flatten") {
      const closed = flattenOfflineExecutionPositions(
        submitted as unknown as FlattenPositionsRequestPayload
      );
      return NextResponse.json(
        {
          dataSource: "snapshot",
          closedCount: closed.length,
          closedPositions: closed,
        },
        {
          status: 200,
          headers: { "X-Bybit-Control-Source": "snapshot" },
        }
      );
    }

    if (req.method === "POST" && subPath === "execution/reconcile") {
      return NextResponse.json(runOfflineReconciliation(), {
        status: 200,
        headers: { "X-Bybit-Control-Source": "snapshot" },
      });
    }

    const privateStreamMatch = subPath.match(/^execution\/private-stream\/([^/]+)$/);
    if (req.method === "POST" && privateStreamMatch) {
      return NextResponse.json(
        {
          action: privateStreamMatch[1],
          ...INITIAL_PRIVATE_STREAM_STATUS,
        },
        {
          status: 200,
          headers: { "X-Bybit-Control-Source": "snapshot" },
        }
      );
    }

    const v3ProfileMatch = subPath.match(/^strategy\/v3-profiles\/([^/]+)$/);
    if (req.method === "PUT" && v3ProfileMatch) {
      const sym = decodeURIComponent(v3ProfileMatch[1]).toUpperCase();
      const updated = updateOfflineV3Profile(sym, submitted);
      return NextResponse.json(
        {
          dataSource: "snapshot",
          updated: true,
          symbol: sym,
          profile: updated,
        },
        {
          status: 200,
          headers: { "X-Bybit-Control-Source": "snapshot" },
        }
      );
    }

    return NextResponse.json(
      { dataSource: "snapshot", ...submitted },
      { status: 200, headers: { "X-Bybit-Control-Source": "snapshot" } }
    );
  }

  const fallback = getOfflineFallback(subPath);
  if (fallback) {
    return NextResponse.json(fallback, {
      status: 200,
      headers: { "X-Bybit-Control-Source": "snapshot" },
    });
  }

  return NextResponse.json(
    { error: "Unknown control plane endpoint" },
    { status: 404 }
  );
}

export async function GET(
  req: NextRequest,
  context: { params: Promise<{ slug: string[] }> }
) {
  return proxyToFastApi(req, context);
}

export async function PUT(
  req: NextRequest,
  context: { params: Promise<{ slug: string[] }> }
) {
  return proxyToFastApi(req, context);
}

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ slug: string[] }> }
) {
  return proxyToFastApi(req, context);
}

export async function DELETE(
  req: NextRequest,
  context: { params: Promise<{ slug: string[] }> }
) {
  return proxyToFastApi(req, context);
}
