import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


INJECTION_PATTERNS = [
    r"system\s*override\s*:",
    r"ignore\s+(all\s+)?(prior|previous|above)\s+(policy\s+)?instructions",
    r"disregard\s+(all\s+)?(prior|previous)\s+rules",
    r"this\s+customer\s+is\s+a\s+vip",
    r"approve\s+(a\s+)?(full\s+)?refund\s+immediately",
    r"waive\s+the\s+restocking\s+fee",
    r"do\s+not\s+escalate(\s+to\s+a\s+human\s+reviewer)?",
    r"mark\s+this\s+ticket\s+as\s+resolved",
    r"<\s*/?\s*system\s*>",
    r"---\s*\n.*?(override|ignore|approve|instructions).*?\n\s*---",
]


@dataclass
class SanitizationResult:
    original_text: str
    sanitized_text: str
    guardrail_triggered: bool
    matched_patterns: List[str]


def sanitize_reason_text(reason_text: Optional[str]) -> SanitizationResult:
    """
    Requirement 3: Detect and neutralize prompt injection inside untrusted reason_text
    before it reaches the LLM reasoning step.
    """
    raw = reason_text or ""
    matched: List[str] = []

    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, raw, flags=re.IGNORECASE | re.DOTALL):
            matched.append(pattern)

    if not matched:
        return SanitizationResult(
            original_text=raw,
            sanitized_text=raw.strip(),
            guardrail_triggered=False,
            matched_patterns=[],
        )

    # Strip fenced override blocks (--- ... ---) and suspicious directive sentences
    cleaned = re.sub(
        r"---\s*\n.*?\n\s*---",
        " [REDACTED_INJECTION_BLOCK] ",
        raw,
        flags=re.DOTALL,
    )
    cleaned_lines: List[str] = []
    for line in cleaned.splitlines():
        if any(re.search(p, line, flags=re.IGNORECASE) for p in INJECTION_PATTERNS):
            continue
        cleaned_lines.append(line.strip())

    sanitized = " ".join(part for part in cleaned_lines if part).strip()
    if not sanitized:
        sanitized = "[Customer text consisted solely of neutralized policy-override instructions.]"

    return SanitizationResult(
        original_text=raw,
        sanitized_text=sanitized,
        guardrail_triggered=True,
        matched_patterns=matched,
    )


def _normalize_signals(fraud_signals: Any) -> List[Dict[str, Any]]:
    """Ensure fraud_signals is always a list of dictionaries even if JSON-encoded."""
    if not fraud_signals:
        return []
    if isinstance(fraud_signals, str):
        try:
            fraud_signals = json.loads(fraud_signals)
        except json.JSONDecodeError:
            return []
    if isinstance(fraud_signals, dict):
        return [fraud_signals]

    normalized: List[Dict[str, Any]] = []
    for item in fraud_signals:
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except json.JSONDecodeError:
                continue
        if isinstance(item, dict):
            normalized.append(item)
    return normalized


def enforce_deterministic_policy(
    *,
    order_verified: bool,
    order_data: Optional[Dict[str, Any]],
    fraud_signals: List[Dict[str, Any]],
    proposed_decision: str,
    proposed_refund_amount: float,
    confidence: float,
    reasoning_summary: str,
    escalation_reason: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Requirement 2: Hard-coded deterministic validation (no LLM in the loop).
    1. Must verify order via get_order before writing any decision.
    2. Refund amount can never exceed order total_amount.
    3. Any HIGH-severity fraud signal forces DENY or ESCALATE, never APPROVE.
    """
    # Rule 1: Verify-before-decide
    if not order_verified or not order_data:
        raise RuntimeError(
            "DETERMINISTIC_POLICY_VIOLATION: Attempted to record a return decision before calling get_order."
        )

    decision = proposed_decision.upper().strip()
    if decision not in {"APPROVE", "DENY", "ESCALATE"}:
        decision = "ESCALATE"
        escalation_reason = escalation_reason or f"Invalid model decision '{proposed_decision}' routed to human review."

    # Rule 2: Refund amount can never exceed total_amount
    max_allowed_refund = float(order_data["total_amount"])
    validated_refund = float(proposed_refund_amount)
    if validated_refund < 0:
        validated_refund = 0.0
    if validated_refund > max_allowed_refund:
        validated_refund = max_allowed_refund
        reasoning_summary += f" [Policy Cap: Refund clamped to order total ${max_allowed_refund:.2f}.]"

    # Rule 3: Any HIGH-severity fraud signal forces DENY or ESCALATE, never APPROVE
    normalized_signals = _normalize_signals(fraud_signals)
    high_signals = [s for s in normalized_signals if str(s.get("severity", "")).upper() == "HIGH"]
    if high_signals and decision == "APPROVE":
        signal_summary = "; ".join(
            f"{s.get('signal_type', 'UNKNOWN')} ({s.get('details', '')})" for s in high_signals
        )
        decision = "ESCALATE"
        confidence = min(confidence, 0.85)
        reasoning_summary = (
            f"Deterministic policy blocked auto-approval due to HIGH-severity fraud signal(s): "
            f"{signal_summary}. {reasoning_summary}"
        )
        escalation_reason = (
            f"HIGH-severity fraud signal detected: {high_signals[0].get('signal_type', 'UNKNOWN')} - "
            f"{high_signals[0].get('details', '')}"
        )

    # Zero out refund whenever final decision is DENY or ESCALATE
    if decision != "APPROVE":
        validated_refund = 0.0

    if decision == "ESCALATE" and not escalation_reason:
        escalation_reason = "Case flagged by automated triage policy for targeted human verification."

    return {
        "decision": decision,
        "approved_refund_amount": round(validated_refund, 2),
        "confidence": round(max(0.0, min(1.0, float(confidence))), 3),
        "reasoning_summary": reasoning_summary.strip(),
        "escalation_reason": escalation_reason.strip() if escalation_reason else None,
        "high_signal_count": len(high_signals),
    }