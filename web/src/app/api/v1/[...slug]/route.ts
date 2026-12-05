import { NextRequest, NextResponse } from "next/server";
import { INITIAL_CONTROL_PLANE_SNAPSHOT } from "@/lib/demo-data";

const FASTAPI_BASE = (
  process.env.FASTAPI_BASE_URL ||
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  "http://127.0.0.1:8000"
).replace(/\/+$/, "");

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

  try {
    const body =
      req.method === "GET" || req.method === "HEAD"
        ? undefined
        : await req.text();

    const upstream = await fetch(targetUrl, {
      method: req.method,
      headers,
      body,
      signal: AbortSignal.timeout(1200),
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
    try {
      const submitted = await req.json();
      return NextResponse.json(
        { dataSource: "snapshot", ...submitted },
        { status: 200, headers: { "X-Bybit-Control-Source": "snapshot" } }
      );
    } catch {
      return NextResponse.json(
        { error: "Invalid JSON payload" },
        { status: 400 }
      );
    }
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
