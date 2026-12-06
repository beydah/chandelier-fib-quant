"""Capture 5 UI showcase screenshots and render the 5-scene HyperFrames promo GIF."""

from __future__ import annotations

import base64
from pathlib import Path
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import time
from typing import Sequence
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import Page, sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
NEXT_BIN = WEB_DIR / "node_modules" / "next" / "dist" / "bin" / "next"
SHOWCASE_DIR = REPO_ROOT / "assets" / "showcase"
CONTACT_SHEET_PATH = Path(r"D:\Self\05_Temp\bybit_gif_contact.png")
FFMPEG_EXE = Path(r"C:\Program Files\File Converter\ffmpeg.exe")

HOST = "127.0.0.1"
PORT = 3220
BASE_URL = f"http://{HOST}:{PORT}"

FPS = 15
DURATION_SEC = 13.0
TOTAL_FRAMES = 195  # 13.0s * 15fps
MAX_GIF_BYTES = 8 * 1024 * 1024

SCREENSHOT_SPECS: Sequence[tuple[str, str, str]] = (
    ("nav-scanner", "view-scanner", "01-live-scanner-signals.png"),
    ("nav-inspector", "view-inspector", "02-zigzag-fibonacci-inspector.png"),
    ("nav-backtest", "view-backtest", "03-non-repainting-backtest.png"),
    ("nav-telemetry", "view-telemetry", "04-streams-telemetry-settings.png"),
    ("nav-execution", "view-execution", "05-multi-exchange-execution.png"),
)


def wait_for_server(url: str, timeout_sec: float = 30.0) -> None:
    """Poll the Next.js server until it responds with HTTP 200."""
    deadline = time.monotonic() + timeout_sec
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=2.0) as resp:  # nosec B310
                if resp.status == 200:
                    return
        except (URLError, OSError) as exc:
            last_err = exc
        time.sleep(0.3)
    raise RuntimeError(f"Next.js server at {url} did not become ready: {last_err}")


def kill_process_tree(pid: int) -> None:
    """Terminate a spawned process tree cleanly on Windows."""
    subprocess.run(  # nosec B603 B607
        ["taskkill", "/F", "/T", "/PID", str(pid)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )


def wait_for_view_ready(page: Page, view_testid: str) -> None:
    """Wait for the target view, fonts, and any Recharts SVG surface to settle."""
    page.get_by_test_id(view_testid).wait_for(state="visible", timeout=15000)
    page.evaluate("() => document.fonts.ready")
    if view_testid in ("view-inspector", "view-backtest"):
        page.locator(f'[data-testid="{view_testid}"] svg.recharts-surface').first.wait_for(
            state="visible",
            timeout=15000,
        )
    page.wait_for_timeout(500)


def capture_screenshots(page: Page) -> list[Path]:
    """Capture the 5 canonical 1440x900 dark-mode UI screenshots."""
    SHOWCASE_DIR.mkdir(parents=True, exist_ok=True)
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(BASE_URL, wait_until="networkidle")
    page.evaluate("() => { localStorage.setItem('bybit-scanner-theme', 'dark'); }")
    page.reload(wait_until="networkidle")

    captured: list[Path] = []
    for nav_testid, view_testid, filename in SCREENSHOT_SPECS:
        page.get_by_test_id(nav_testid).click()
        wait_for_view_ready(page, view_testid)
        out_path = SHOWCASE_DIR / filename
        page.screenshot(path=str(out_path), full_page=False)
        captured.append(out_path)
    return captured


def _encode_png_b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def build_hyperframes_html(screenshot_paths: Sequence[Path]) -> str:
    """Build a self-contained 1280x720 seekable 5-scene HyperFrames HTML narrative."""
    img_data = [_encode_png_b64(p) for p in screenshot_paths]
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Bybit Scanner V5 Linear &amp; CCXT Execution Showcase</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1280px;
    height: 720px;
    overflow: hidden;
    background: #09090b;
    color: #fafafa;
    font-family: "Inter", "Segoe UI", system-ui, -apple-system, sans-serif;
    -webkit-font-smoothing: antialiased;
  }}
  .mono {{
    font-family: "JetBrains Mono", "Cascadia Mono", Consolas, ui-monospace, monospace;
  }}
  .stage {{
    position: relative;
    width: 1280px;
    height: 720px;
    background: #09090b;
    padding: 20px 28px 18px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: 12px;
  }}
  .topbar {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    height: 34px;
    flex-shrink: 0;
  }}
  .brand {{
    display: flex;
    align-items: center;
    gap: 10px;
  }}
  .brand-mark {{
    width: 26px;
    height: 26px;
    border-radius: 6px;
    border: 1px solid #27272a;
    background: #18181b;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 11px;
    font-weight: 700;
    color: #10b981;
  }}
  .brand-title {{
    font-size: 14px;
    font-weight: 600;
    letter-spacing: -0.01em;
    color: #f4f4f5;
  }}
  .brand-sub {{
    font-size: 11px;
    color: #a1a1aa;
    margin-left: 6px;
  }}
  .status-badge {{
    height: 24px;
    padding: 0 10px;
    border-radius: 999px;
    border: 1px solid rgba(16, 185, 129, 0.45);
    background: rgba(16, 185, 129, 0.1);
    color: #34d399;
    font-size: 11px;
    display: flex;
    align-items: center;
    gap: 6px;
  }}
  .status-dot {{
    width: 6px;
    height: 6px;
    border-radius: 999px;
    background: #10b981;
  }}

  .main-row {{
    display: flex;
    gap: 18px;
    height: 590px;
    flex-shrink: 0;
  }}

  .viewport-wrap {{
    width: 904px;
    height: 590px;
    border-radius: 10px;
    border: 1px solid #27272a;
    background: #111113;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    flex-shrink: 0;
  }}
  .chrome-bar {{
    height: 28px;
    flex-shrink: 0;
    background: #18181b;
    border-bottom: 1px solid #27272a;
    padding: 0 12px;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }}
  .traffic-lights {{
    display: flex;
    align-items: center;
    gap: 6px;
  }}
  .tl {{
    width: 8px;
    height: 8px;
    border-radius: 999px;
    background: #3f3f46;
  }}
  .url-chip {{
    font-size: 10.5px;
    color: #a1a1aa;
    background: #09090b;
    border: 1px solid #27272a;
    border-radius: 4px;
    padding: 1px 10px;
  }}
  .live-tag {{
    font-size: 10px;
    color: #34d399;
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }}
  .screen-stage {{
    position: relative;
    width: 902px;
    height: 562px;
    overflow: hidden;
    background: #09090b;
  }}
  .scene-layer {{
    position: absolute;
    inset: 0;
    opacity: 0;
  }}
  .scene-layer img {{
    width: 100%;
    height: 100%;
    object-fit: contain;
    object-position: top center;
    display: block;
  }}
  .focus-ring {{
    position: absolute;
    z-index: 5;
    border: 2px solid #10b981;
    border-radius: 8px;
    box-shadow: 0 0 16px rgba(16, 185, 129, 0.32);
    pointer-events: none;
    opacity: 0;
  }}

  .narrative-rail {{
    flex: 1;
    height: 590px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: 10px;
  }}
  .stepper-card {{
    border-radius: 10px;
    border: 1px solid #27272a;
    background: #111113;
    padding: 10px 11px;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }}
  .stepper-eyebrow {{
    font-size: 10px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: #71717a;
    margin-bottom: 2px;
  }}
  .step-item {{
    border-radius: 7px;
    border: 1px solid transparent;
    padding: 6px 9px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }}
  .step-item.active {{
    border-color: rgba(16, 185, 129, 0.45);
    background: rgba(16, 185, 129, 0.08);
  }}
  .step-head {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 11.5px;
    font-weight: 600;
    color: #71717a;
  }}
  .step-item.active .step-head {{
    color: #f4f4f5;
  }}
  .step-num {{
    font-size: 10px;
    color: #52525b;
  }}
  .step-item.active .step-num {{
    color: #34d399;
  }}
  .step-bar {{
    width: 100%;
    height: 3px;
    border-radius: 999px;
    background: #18181b;
    overflow: hidden;
  }}
  .step-bar-fill {{
    height: 100%;
    width: 0%;
    background: #10b981;
  }}

  .detail-card {{
    flex: 1;
    border-radius: 10px;
    border: 1px solid #27272a;
    background: #111113;
    padding: 13px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .detail-eyebrow {{
    font-size: 10px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: #34d399;
    margin-bottom: 5px;
  }}
  .detail-title {{
    font-size: 15px;
    font-weight: 600;
    letter-spacing: -0.02em;
    color: #fafafa;
    margin-bottom: 7px;
    line-height: 1.25;
  }}
  .detail-body {{
    font-size: 11.5px;
    line-height: 1.45;
    color: #a1a1aa;
  }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
    margin-top: 10px;
  }}
  .kpi-box {{
    border-radius: 8px;
    border: 1px solid #27272a;
    background: #18181b;
    padding: 8px 10px;
  }}
  .kpi-label {{
    font-size: 9px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: #71717a;
    margin-bottom: 2px;
  }}
  .kpi-val {{
    font-size: 13.5px;
    font-weight: 600;
    color: #34d399;
  }}
  .callout-box {{
    border-radius: 8px;
    border: 1px solid rgba(16, 185, 129, 0.35);
    background: #09090b;
    padding: 9px 10px;
    font-size: 10.5px;
    line-height: 1.4;
    color: #d4d4d8;
  }}

  .footer-bar {{
    height: 18px;
    display: flex;
    align-items: center;
    gap: 14px;
    flex-shrink: 0;
  }}
  .progress-track {{
    flex: 1;
    height: 4px;
    border-radius: 999px;
    background: #18181b;
    overflow: hidden;
    border: 1px solid #27272a;
  }}
  .progress-fill {{
    height: 100%;
    width: 0%;
    background: #10b981;
  }}
  .time-label {{
    font-size: 10.5px;
    color: #71717a;
    width: 96px;
    text-align: right;
  }}
</style>
</head>
<body>
  <div class="stage">
    <header class="topbar">
      <div class="brand">
        <div class="brand-mark mono">BV5</div>
        <div class="brand-title">
          Bybit Scanner Bot
          <span class="brand-sub mono">· Algorithm v3 &amp; CCXT Execution Plane</span>
        </div>
      </div>
      <div class="status-badge mono" id="top-badge">
        <span class="status-dot"></span>
        <span>NON-REPAINTING V3 · PAPER-FIRST GUARDED</span>
      </div>
    </header>

    <div class="main-row">
      <main class="viewport-wrap">
        <div class="chrome-bar">
          <div class="traffic-lights">
            <span class="tl"></span><span class="tl"></span><span class="tl"></span>
          </div>
          <div class="url-chip mono" id="url-chip">localhost:3220 · /scanner</div>
          <div class="live-tag mono" id="live-tag">184 SYMBOLS</div>
        </div>
        <div class="screen-stage">
          <div class="scene-layer" id="scene-0">
            <img src="data:image/png;base64,{img_data[0]}" alt="Scanner" />
          </div>
          <div class="scene-layer" id="scene-1">
            <img src="data:image/png;base64,{img_data[1]}" alt="Inspector" />
          </div>
          <div class="scene-layer" id="scene-2">
            <img src="data:image/png;base64,{img_data[2]}" alt="Backtest" />
          </div>
          <div class="scene-layer" id="scene-3">
            <img src="data:image/png;base64,{img_data[3]}" alt="Telemetry" />
          </div>
          <div class="scene-layer" id="scene-4">
            <img src="data:image/png;base64,{img_data[4]}" alt="Execution" />
          </div>
          <div class="focus-ring" id="focus-ring"></div>
        </div>
      </main>

      <aside class="narrative-rail">
        <div class="stepper-card">
          <div class="stepper-eyebrow mono">Workflow Tour (5 Views)</div>
          <div class="step-item" id="step-0">
            <div class="step-head">
              <span>Live Signal Scanner</span>
              <span class="step-num mono">01</span>
            </div>
            <div class="step-bar"><div class="step-bar-fill" id="step-fill-0"></div></div>
          </div>
          <div class="step-item" id="step-1">
            <div class="step-head">
              <span>ZigZag &amp; Fib Inspector</span>
              <span class="step-num mono">02</span>
            </div>
            <div class="step-bar"><div class="step-bar-fill" id="step-fill-1"></div></div>
          </div>
          <div class="step-item" id="step-2">
            <div class="step-head">
              <span>Non-Repainting v3 Backtest</span>
              <span class="step-num mono">03</span>
            </div>
            <div class="step-bar"><div class="step-bar-fill" id="step-fill-2"></div></div>
          </div>
          <div class="step-item" id="step-3">
            <div class="step-head">
              <span>Streams, SSE &amp; Telemetry</span>
              <span class="step-num mono">04</span>
            </div>
            <div class="step-bar"><div class="step-bar-fill" id="step-fill-3"></div></div>
          </div>
          <div class="step-item" id="step-4">
            <div class="step-head">
              <span>Multi-Exchange Execution</span>
              <span class="step-num mono">05</span>
            </div>
            <div class="step-bar"><div class="step-bar-fill" id="step-fill-4"></div></div>
          </div>
        </div>

        <div class="detail-card" id="detail-card">
          <div>
            <div class="detail-eyebrow mono" id="detail-eyebrow">SCENE 01 / 05</div>
            <div class="detail-title" id="detail-title">Live Scanner &amp; Gemini 3.8 Confluence</div>
            <div class="detail-body" id="detail-body">
              Concurrent 184-symbol Bybit V5 perpetual sweep with sequential 5-step AxB validation.
            </div>
            <div class="kpi-grid">
              <div class="kpi-box">
                <div class="kpi-label mono" id="kpi-1-label">SYMBOLS</div>
                <div class="kpi-val mono" id="kpi-1-val">184 / 184</div>
              </div>
              <div class="kpi-box">
                <div class="kpi-label mono" id="kpi-2-label">CONFIDENCE</div>
                <div class="kpi-val mono" id="kpi-2-val">91%</div>
              </div>
            </div>
          </div>
          <div class="callout-box" id="callout-box">
            Validates sequential 0.382 -&gt; 1.000 touches before emitting alerts.
          </div>
        </div>
      </aside>
    </div>

    <footer class="footer-bar">
      <div class="progress-track">
        <div class="progress-fill" id="progress-fill"></div>
      </div>
      <div class="time-label mono" id="time-label">00.0s / 13.0s</div>
    </footer>
  </div>

<script>
(function() {{
  const TOTAL = {DURATION_SEC};
  const SCENE_DUR = TOTAL / 5; // 2.60s per scene
  const TRANSITION = 0.22;

  const SCENES = [
    {{
      url: "localhost:3220 · /scanner",
      tag: "342 MS SWEEP",
      eyebrow: "SCENE 01 / 05 · SIGNAL BLOTTER",
      title: "Live Scanner & Gemini 3.8 Confluence",
      body: "Sweeps 184 linear perpetuals concurrently, checks 4H ADX regime, and routes setups to Execution.",
      kpi1Label: "SYMBOLS", kpi1Val: "184 / 184",
      kpi2Label: "CONFIDENCE", kpi2Val: "91%",
      callout: "Gemini 3.8 Flash verifies sequential AxB Fib confluence before alert or ticket routing.",
      ring: {{ left: 650, top: 82, width: 238, height: 392 }}
    }},
    {{
      url: "localhost:3220 · /inspector",
      tag: "ZIGZAG PERIOD 10",
      eyebrow: "SCENE 02 / 05 · FIBONACCI MATRIX",
      title: "ZigZag & Fibonacci Retracement Inspector",
      body: "Maps confirmed swing anchors A, X, and B to 0.382-1.272 retracement and stop zones.",
      kpi1Label: "SWING SPAN", kpi1Val: "2.02%",
      kpi2Label: "STOP (1.272)", kpi2Val: "$94,674",
      callout: "Live mark distance to Fib 0.618 Golden Pocket entry and 1.272 invalidation guard.",
      ring: {{ left: 108, top: 84, width: 536, height: 364 }}
    }},
    {{
      url: "localhost:3220 · /backtest",
      tag: "V3 SMART DELAYED + 4H ADX",
      eyebrow: "SCENE 03 / 05 · CAUSAL V3 ENGINE",
      title: "Algorithm v3 Non-Repainting Backtest",
      body: "Enforces +10-bar lag, 4H ADX(14) gate, descending buy-delay, +1.5R BE & 3.2x ATR Chandelier.",
      kpi1Label: "NET RETURN", kpi1Val: "+44.2%",
      kpi2Label: "PROFIT FACTOR", kpi2Val: "2.08",
      callout: "Separates causal 4-fold IS/OOS walk-forward equity from naive look-ahead ZigZag bias.",
      ring: {{ left: 108, top: 84, width: 780, height: 318 }}
    }},
    {{
      url: "localhost:3220 · /telemetry",
      tag: "13 METRICS · WS WARM-UP",
      eyebrow: "SCENE 04 / 05 · OBSERVABILITY",
      title: "Streams, SSE & Prometheus Telemetry",
      body: "Tracks REST WS warm-up buffers, EventSource SSE push, and 13 scanner_* Prometheus metrics.",
      kpi1Label: "WS PONG RTT", kpi1Val: "38 ms",
      kpi2Label: "PROMETHEUS", kpi2Val: "13 METRICS",
      callout: "Zero-secret .env boundary isolates exchange keys and Telegram tokens from SQLite WAL.",
      ring: {{ left: 108, top: 386, width: 780, height: 168 }}
    }},
    {{
      url: "localhost:3220 · /execution",
      tag: "8 FEATURED · 100+ CCXT",
      eyebrow: "SCENE 05 / 05 · EXECUTION ROUTER",
      title: "CCXT Multi-Exchange Bracket Execution",
      body: "Routes idempotent swap/spot bracket orders across 8 featured venues & 100+ CCXT exchanges.",
      kpi1Label: "MODE LOCK", kpi1Val: "PAPER SAFE",
      kpi2Label: "CCXT VENUES", kpi2Val: "100+ IDs",
      callout: "RiskGuard enforces LIVE_TRADING_CONFIRMED=true, max notional, and daily-loss breakers.",
      ring: {{ left: 108, top: 56, width: 780, height: 224 }}
    }}
  ];

  function clamp(v, lo, hi) {{ return Math.max(lo, Math.min(hi, v)); }}
  function easeOutCubic(x) {{ return 1 - Math.pow(1 - x, 3); }}

  window.__seek = function(t) {{
    const time = clamp(Number(t) || 0, 0, TOTAL);
    const idx = Math.min(4, Math.floor(time / SCENE_DUR));
    const localT = time - idx * SCENE_DUR;

    document.getElementById("progress-fill").style.width = ((time / TOTAL) * 100).toFixed(2) + "%";
    document.getElementById("time-label").textContent =
      time.toFixed(1).padStart(4, "0") + "s / " + TOTAL.toFixed(1) + "s";

    for (let i = 0; i < 5; i++) {{
      const el = document.getElementById("scene-" + i);
      const stepEl = document.getElementById("step-" + i);
      const fillEl = document.getElementById("step-fill-" + i);
      stepEl.classList.toggle("active", i === idx);

      if (i < idx) {{
        fillEl.style.width = "100%";
      }} else if (i === idx) {{
        fillEl.style.width = (clamp(localT / SCENE_DUR, 0, 1) * 100).toFixed(1) + "%";
      }} else {{
        fillEl.style.width = "0%";
      }}

      if (i === idx) {{
        const fadeIn = i === 0 ? 1 : easeOutCubic(clamp(localT / TRANSITION, 0, 1));
        el.style.opacity = fadeIn.toFixed(3);
        el.style.zIndex = "2";
      }} else if (i === idx - 1 && localT < TRANSITION) {{
        const fadeOut = 1 - easeOutCubic(clamp(localT / TRANSITION, 0, 1));
        el.style.opacity = fadeOut.toFixed(3);
        el.style.zIndex = "1";
      }} else {{
        el.style.opacity = "0";
        el.style.zIndex = "0";
      }}
    }}

    const s = SCENES[idx];
    document.getElementById("url-chip").textContent = s.url;
    document.getElementById("live-tag").textContent = s.tag;
    document.getElementById("detail-eyebrow").textContent = s.eyebrow;
    document.getElementById("detail-title").textContent = s.title;
    document.getElementById("detail-body").textContent = s.body;
    document.getElementById("kpi-1-label").textContent = s.kpi1Label;
    document.getElementById("kpi-1-val").textContent = s.kpi1Val;
    document.getElementById("kpi-2-label").textContent = s.kpi2Label;
    document.getElementById("kpi-2-val").textContent = s.kpi2Val;
    document.getElementById("callout-box").textContent = s.callout;

    const ringAlpha =
      clamp((localT - 0.30) / 0.22, 0, 1) *
      (1 - clamp((localT - 2.35) / 0.22, 0, 1));
    const ring = document.getElementById("focus-ring");
    ring.style.left = s.ring.left + "px";
    ring.style.top = s.ring.top + "px";
    ring.style.width = s.ring.width + "px";
    ring.style.height = s.ring.height + "px";
    ring.style.opacity = (ringAlpha * 0.92).toFixed(3);
  }};

  window.__seek(0);
}})();
</script>
</body>
</html>
"""


def render_promo_gif(page: Page, screenshot_paths: Sequence[Path]) -> tuple[Path, int, int]:
    """Render 195 seekable frames -> MP4 -> 2-pass Lanczos palette GIF + contact sheet."""
    if not FFMPEG_EXE.exists():
        raise FileNotFoundError(f"FFmpeg executable not found: {FFMPEG_EXE}")

    html_content = build_hyperframes_html(screenshot_paths)
    tmp_dir = Path(tempfile.mkdtemp(prefix="bybit_showcase_"))
    try:
        html_path = tmp_dir / "promo.html"
        html_path.write_text(html_content, encoding="utf-8")

        frames_dir = tmp_dir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)

        page.set_viewport_size({"width": 1280, "height": 720})
        page.goto(html_path.as_uri(), wait_until="load")

        for frame_idx in range(TOTAL_FRAMES):
            t_sec = frame_idx / FPS
            page.evaluate("(t) => window.__seek(t)", t_sec)
            frame_file = frames_dir / f"frame_{frame_idx:04d}.png"
            page.screenshot(path=str(frame_file), full_page=False)

        mp4_path = tmp_dir / "promo.mp4"
        palette_path = tmp_dir / "palette.png"
        gif_path = SHOWCASE_DIR / "scanner-showcase.gif"

        # Step 1: Encode exact 15fps MP4 from the 195 captured PNG frames
        subprocess.run(  # nosec B603
            [
                str(FFMPEG_EXE),
                "-y",
                "-framerate",
                str(FPS),
                "-i",
                str(frames_dir / "frame_%04d.png"),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "16",
                str(mp4_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

        # Step 2: Pass 1 palettegen with stats_mode=diff
        subprocess.run(  # nosec B603
            [
                str(FFMPEG_EXE),
                "-y",
                "-i",
                str(mp4_path),
                "-vf",
                f"fps={FPS},scale=1280:720:flags=lanczos,palettegen=stats_mode=diff",
                str(palette_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

        # Step 3: Pass 2 paletteuse with bayer_scale=5
        subprocess.run(  # nosec B603
            [
                str(FFMPEG_EXE),
                "-y",
                "-i",
                str(mp4_path),
                "-i",
                str(palette_path),
                "-lavfi",
                (
                    f"fps={FPS},scale=1280:720:flags=lanczos[x];"
                    "[x][1:v]paletteuse=dither=bayer:bayer_scale=5"
                ),
                "-loop",
                "0",
                str(gif_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

        gif_size = gif_path.stat().st_size
        if gif_size >= MAX_GIF_BYTES:
            raise RuntimeError(
                f"Generated GIF ({gif_size} bytes) exceeds 8 MB cap ({MAX_GIF_BYTES} bytes)."
            )

        # Step 4: Generate 6-tile inspection contact sheet in D:\Self\05_Temp
        CONTACT_SHEET_PATH.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(  # nosec B603
            [
                str(FFMPEG_EXE),
                "-y",
                "-i",
                str(gif_path),
                "-vf",
                "select='not(mod(n,33))',scale=480:270:flags=lanczos,tile=3x2",
                "-frames:v",
                "1",
                str(CONTACT_SHEET_PATH),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

        return gif_path, TOTAL_FRAMES, gif_size
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main() -> int:
    """Start the local Next.js production server, capture 5 PNGs and GIF, then clean up."""
    if not NEXT_BIN.exists():
        print(f"Missing Next.js binary: {NEXT_BIN}", file=sys.stderr)
        return 1

    node_exe = shutil.which("node") or "node"
    proc = subprocess.Popen(  # nosec B603 B607
        [node_exe, str(NEXT_BIN), "start", "-H", HOST, "-p", str(PORT)],
        cwd=str(WEB_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for_server(BASE_URL, timeout_sec=30.0)
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                context = browser.new_context(
                    viewport={"width": 1440, "height": 900},
                    device_scale_factor=1,
                )
                page = context.new_page()
                screenshots = capture_screenshots(page)
                gif_path, frame_count, gif_size = render_promo_gif(page, screenshots)
            finally:
                browser.close()

        for path in screenshots:
            print(f"PNG: {path} ({path.stat().st_size} bytes)")
        print(f"GIF: {gif_path} ({gif_size} bytes, {frame_count} frames)")
        print(f"CONTACT: {CONTACT_SHEET_PATH} ({CONTACT_SHEET_PATH.stat().st_size} bytes)")
        return 0
    finally:
        kill_process_tree(proc.pid)


if __name__ == "__main__":
    raise SystemExit(main())
