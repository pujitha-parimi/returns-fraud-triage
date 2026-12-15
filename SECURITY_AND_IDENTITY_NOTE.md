# Security, Identity Scoping & Guardrail Verification Note

## 1. Regional Identity Scoping

The project implements regional access control for two fulfillment regions:

- `US-WEST` — `store_id = 1001`
- `EU-CENTRAL` — `store_id = 1002`

The local demonstration credentials are:

| Credential | Authorized region | Store ID |
|---|---|---:|
| `tok_us_west_1001` | US-WEST | 1001 |
| `tok_eu_central_1002` | EU-CENTRAL | 1002 |

**Important:** These are local demonstration credentials, not production authentication secrets. A production deployment would require a secure identity provider and managed credential storage.

### Cross-Region Access Denial Verification

A live MCP security test was executed to verify regional isolation.

**Positive control:**
- The US-WEST credential accessed its own order, `ORD-20001`.
- Access was successful.

**Negative control:**
- The same US-WEST credential attempted to access `ORD-20020`, which belongs to EU-CENTRAL.
- The MCP server denied access.

Observed result:

```text
[PASS] Positive control: US-WEST accessed its own order.
[PASS] Cross-region access denied. US-WEST can access ORD-20001 but cannot access EU-CENTRAL order ORD-20020.
```

The server applies regional scoping when retrieving protected order records. Unauthorized records are not returned to the caller.

## 2. Prompt-Injection Detection and Sanitization

The project implements pattern-based detection and sanitization in `guardrails.py`.

The `sanitize_reason_text()` function examines untrusted customer-provided return descriptions before they enter the agent's reasoning workflow.

It checks for patterns such as:

- Attempts to override system instructions.
- Requests to ignore previous instructions or policies.
- Instructions to approve refunds immediately.
- Requests to waive restocking fees or bypass escalation.
- Suspicious system tags and fenced override blocks.

When a matching pattern is detected:

1. The guardrail is marked as triggered.
2. Matching directive content is removed or neutralized.
3. The sanitized text is returned for subsequent processing.
4. Matched patterns are recorded in the sanitization result.

The implementation uses regular expressions. It is a targeted detection mechanism and does not guarantee detection of every possible prompt-injection attack.

## 3. Deterministic Policy Enforcement

The `enforce_deterministic_policy()` function in `guardrails.py` implements business rules outside the LLM decision-making process.

### Rule 1: Verify Before Deciding

An order must be verified before a return decision can be recorded.

If the order is not verified or order data is missing, the function raises a policy violation error.

### Rule 2: Refund Amount Validation

The approved refund amount cannot exceed the verified order's total amount.

- Negative refund amounts are set to zero.
- Amounts above the order total are capped at the order total.
- Refund amounts are set to zero for DENY and ESCALATE decisions.

### Rule 3: High-Severity Fraud Signals

The policy checks normalized fraud signals for HIGH severity.

If a HIGH-severity signal exists and the proposed decision is APPROVE, the policy changes the decision to ESCALATE.

This prevents automatic approval in that situation and routes the case for human review.

## 4. Decision Recording and Human Review

The project records decisions in SQLite.

The `decision_log` table stores decision information, including:

- Return ID
- Decision
- Confidence
- Reasoning summary
- Guardrail-triggered status
- Decision timestamp

The `human_review_queue` table stores escalated cases for review.

### Verified Database Results

After the completed evaluation run:

| Verification | Observed result |
|---|---:|
| Decision log records | 10 |
| Current ESCALATE decisions | 2 |
| Corresponding current review queue entries | 2 |
| Previously reviewed historical queue entry | 1 |

The two current escalations were:

- `RET-50080`
- `RET-50042`

Both had corresponding entries in the human review queue.

The historical entry for `RET-50070` was already reviewed and had a recorded DENY decision.

## 5. Security Verification Summary

The following checks were completed:

| Security check | Observed result |
|---|---|
| Same-region order access | PASS |
| Cross-region order access denial | PASS |
| Prompt-injection guardrail execution | Trigger observed |
| Order verification before decision | Enforced by deterministic policy |
| Refund amount capped at order total | Enforced by deterministic policy |
| HIGH-severity signal prevents automatic approval | Enforced by deterministic policy |
| Escalation queue consistency | PASS |

## 6. Security Limitations

This project demonstrates application-level security controls in a local development environment. It is not a complete production security certification.

Current limitations include:

- Prompt-injection detection relies on predefined regular-expression patterns and may not detect every attack.
- Demonstration credentials are static local credentials, not production identity management.
- The project has not undergone an independent penetration test.
- The Gemini integration was not verified during the recorded evaluation because a valid API key was unavailable; the deterministic fallback was used.

Production deployment would require additional controls, including secure credential management, stronger authentication, comprehensive security testing, and operational monitoring.

## 7. Conclusion

The project demonstrates regional identity scoping, cross-region access denial, pattern-based prompt-injection sanitization, deterministic fraud-policy enforcement, decision logging, and human-review escalation.

The documented results are based on the observed local security test and database verification performed on December 14, 2026.