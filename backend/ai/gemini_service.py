"""Gemini 3.8 Flash structured signal confluence evaluation with deterministic fallback."""

import json
import os
import time
from typing import Any, Dict, Literal, Optional

from google import genai
from pydantic import BaseModel, Field

from backend.core import config as core_config
from backend.core import telemetry

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
_DEPRECATED_MODEL_PREFIXES = ("gemini-2.5-", "gemini-2.0-", "gemini-1.5-", "gemini-1.0-")
_PLACEHOLDER_KEYS = frozenset({"", "YOUR_GEMINI_API_KEY", "YOUR_API_KEY_HERE"})

_SYSTEM_INSTRUCTION = (
    "You are an institutional quantitative technical analyst evaluating ZigZag-Fibonacci "
    "perpetual futures signals on Bybit. Assess geometric validity (entry, stop_loss, "
    "take_profit ordering), Fibonacci chain confluence, risk/reward ratio, and structural "
    "risk. Output strictly valid JSON matching the requested schema."
)


class SignalEvaluation(BaseModel):
    """Structured AI or deterministic confluence assessment for a trading signal."""

    symbol: str
    direction: Literal["LONG", "SHORT"]
    pattern: str
    confidence: float = Field(ge=0.0, le=1.0)
    structural_verdict: Literal["CONFIRMED", "WATCH", "REJECTED"]
    summary: str
    risk_note: str
    model: str = DEFAULT_GEMINI_MODEL
    mode: Literal["live", "deterministic_fallback"] = "deterministic_fallback"


def resolve_gemini_model() -> str:
    """Resolve the configured Gemini model, upgrading legacy deprecated defaults."""
    env_model = (os.getenv("GEMINI_MODEL") or "").strip()
    cfg_model = (core_config.get_settings().gemini_model or "").strip()
    candidate = env_model or cfg_model or DEFAULT_GEMINI_MODEL
    if candidate.lower().startswith(_DEPRECATED_MODEL_PREFIXES):
        return DEFAULT_GEMINI_MODEL
    return candidate


def _to_float(value: Any) -> Optional[float]:
    if value is None or value == "-":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _build_deterministic_evaluation(
    signal_payload: Dict[str, Any],
    model_name: str,
    fallback_reason: Optional[str] = None,
) -> SignalEvaluation:
    """Compute a deterministic quantitative evaluation when live Gemini is unavailable."""
    symbol = str(signal_payload.get("symbol") or "UNKNOWN").upper()
    raw_dir = str(signal_payload.get("direction") or "LONG").upper()
    direction: Literal["LONG", "SHORT"] = "SHORT" if raw_dir == "SHORT" else "LONG"
    default_pattern = "LL-LH-LL" if direction == "SHORT" else "HH-LH-HH"
    pattern = str(signal_payload.get("pattern") or default_pattern)

    price = _to_float(signal_payload.get("price"))
    stop_loss = _to_float(signal_payload.get("stop_loss") or signal_payload.get("stopLoss"))
    take_profit = _to_float(signal_payload.get("take_profit") or signal_payload.get("takeProfit"))
    risk_reward = _to_float(signal_payload.get("risk_reward") or signal_payload.get("rrRatio"))

    geometry_valid = False
    if price is not None and stop_loss is not None and take_profit is not None and price > 0:
        if direction == "LONG":
            geometry_valid = take_profit > price > stop_loss
        else:
            geometry_valid = stop_loss > price > take_profit

        if risk_reward is None and geometry_valid:
            risk = abs(price - stop_loss)
            reward = abs(take_profit - price)
            risk_reward = round(reward / risk, 4) if risk > 0 else 0.0

    rr_val = risk_reward if risk_reward is not None else 0.0

    if not geometry_valid:
        verdict: Literal["CONFIRMED", "WATCH", "REJECTED"] = "REJECTED"
        confidence = 0.25
        summary = (
            f"{symbol} {direction} ({pattern}) failed deterministic price/SL/TP ordering validation."
        )
        risk_note = (
            "Invalid stop-loss or take-profit geometry relative to entry price; do not trade."
        )
    elif rr_val >= 1.5:
        verdict = "CONFIRMED"
        confidence = round(min(0.95, 0.65 + min(rr_val, 3.0) * 0.08), 2)
        summary = (
            f"{symbol} {direction} ({pattern}) passed deterministic geometry checks "
            f"with R:R {rr_val:.2f}."
        )
        risk_note = (
            f"Invalidation anchored at stop loss {stop_loss:.6f}; monitor liquidity near target."
        )
    elif rr_val >= 1.0:
        verdict = "WATCH"
        confidence = 0.58
        summary = (
            f"{symbol} {direction} ({pattern}) has valid geometry but moderate R:R ({rr_val:.2f})."
        )
        risk_note = "Wait for tighter pullback toward 0.618-0.786 Fibonacci zone before entry."
    else:
        verdict = "REJECTED"
        confidence = 0.35
        summary = (
            f"{symbol} {direction} ({pattern}) has sub-1.0 risk/reward ({rr_val:.2f})."
        )
        risk_note = "Risk exceeds reward; skip setup unless stop-loss tightens."

    if fallback_reason:
        risk_note = f"{risk_note} ({fallback_reason})"

    return SignalEvaluation(
        symbol=symbol,
        direction=direction,
        pattern=pattern,
        confidence=confidence,
        structural_verdict=verdict,
        summary=summary,
        risk_note=risk_note,
        model=model_name,
        mode="deterministic_fallback",
    )


def _extract_interaction_json(interaction: Any) -> str:
    """Extract raw JSON text from a google-genai Interaction object."""
    outputs = getattr(interaction, "outputs", None)
    if outputs:
        parts: list[str] = []
        for item in outputs:
            if isinstance(item, str):
                parts.append(item)
            else:
                text = getattr(item, "text", None)
                if text:
                    parts.append(str(text))
        joined = "".join(parts).strip()
        if joined:
            return joined

    output_text = getattr(interaction, "output_text", None)
    if output_text and str(output_text).strip():
        return str(output_text).strip()

    steps = getattr(interaction, "steps", None) or []
    step_parts: list[str] = []
    for step in steps:
        content = getattr(step, "content", None) or []
        for block in content:
            text = getattr(block, "text", None)
            if text:
                step_parts.append(str(text))
    joined_steps = "".join(step_parts).strip()
    if joined_steps:
        return joined_steps

    raise ValueError("Gemini interaction returned empty output.")


def evaluate_signal(signal_payload: Dict[str, Any]) -> SignalEvaluation:
    """Evaluate a scanner signal via Gemini 3.8 Interactions API or deterministic fallback."""
    model_name = resolve_gemini_model()
    settings = core_config.get_settings()
    api_key = (os.getenv("GEMINI_API_KEY") or settings.gemini_api_key or "").strip()

    if api_key in _PLACEHOLDER_KEYS:
        telemetry.scanner_gemini_requests_total.labels(status="fallback").inc()
        return _build_deterministic_evaluation(signal_payload, model_name=model_name)

    tracer = telemetry.get_tracer("backend.ai.gemini_service")
    prompt = (
        "Evaluate the following Bybit ZigZag-Fibonacci futures signal setup and return "
        "a structured confluence assessment:\n"
        f"{json.dumps(signal_payload, ensure_ascii=False, default=str)}"
    )

    start_ts = time.perf_counter()
    with tracer.start_as_current_span("gemini.evaluate_signal") as span:
        span.set_attribute("gemini.model", model_name)
        span.set_attribute("signal.symbol", str(signal_payload.get("symbol") or "UNKNOWN").upper())
        try:
            client = genai.Client(api_key=api_key)
            interaction = client.interactions.create(
                model=model_name,
                input=prompt,
                response_mime_type="application/json",
                response_format=SignalEvaluation.model_json_schema(),
                system_instruction=_SYSTEM_INSTRUCTION,
            )
            raw_json = _extract_interaction_json(interaction)
            parsed = json.loads(raw_json)
            if not isinstance(parsed, dict):
                raise ValueError("Gemini response JSON must be an object.")

            parsed["model"] = model_name
            parsed["mode"] = "live"
            if "symbol" not in parsed or not parsed["symbol"]:
                parsed["symbol"] = str(signal_payload.get("symbol") or "UNKNOWN").upper()
            if "direction" not in parsed:
                raw_dir = str(signal_payload.get("direction") or "LONG").upper()
                parsed["direction"] = "SHORT" if raw_dir == "SHORT" else "LONG"
            if "pattern" not in parsed or not parsed["pattern"]:
                parsed["pattern"] = str(
                    signal_payload.get("pattern")
                    or ("LL-LH-LL" if parsed["direction"] == "SHORT" else "HH-LH-HH")
                )

            evaluation = SignalEvaluation.model_validate(parsed)
            elapsed = time.perf_counter() - start_ts
            telemetry.scanner_gemini_latency_seconds.observe(elapsed)
            telemetry.scanner_gemini_requests_total.labels(status="success").inc()
            return evaluation
        except Exception as exc:
            elapsed = time.perf_counter() - start_ts
            telemetry.scanner_gemini_latency_seconds.observe(elapsed)
            telemetry.scanner_gemini_requests_total.labels(status="error").inc()
            span.set_attribute("error", True)
            return _build_deterministic_evaluation(
                signal_payload,
                model_name=model_name,
                fallback_reason=f"Gemini fallback triggered: {type(exc).__name__}",
            )
