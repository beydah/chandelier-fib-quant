import { NextRequest, NextResponse } from "next/server";
import {
  buildDeterministicBacktest,
  buildDeterministicGeminiEvaluation,
  buildDeterministicWalkForward,
  INITIAL_CONTROL_PLANE_SNAPSHOT,
} from "@/lib/demo-data";

const FASTAPI_BASE = (
  process.env.FASTAPI_BASE_URL ||
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  "http://127.0.0.1:8000"
).replace(/\/+$/, "");

const COMPUTE_ENDPOINTS = new Set([
  "ai/evaluate",
  "backtest",
  "backtest/walk-forward",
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
    default:
      return null;
  }
}

async function proxyToFastApi(
  req: NextRequest,
  context: { params: Promise<{ slug: string[] }> }
) {
  const { slug } = await context.params;
  const subPath = slug.join("/");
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
  } catch {
    // Fall through to deterministic offline snapshot fallback
  }

  if (req.method === "PUT" || req.method === "POST") {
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
