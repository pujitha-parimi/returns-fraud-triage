# Returns & Warranty Fraud Triage Agent

A production-style agentic triage system for a multi-region e-commerce returns desk (`US-WEST` and `EU-CENTRAL`). The system verifies every return against order and serial records via a local **Model Context Protocol (MCP)** server, neutralizes prompt-injection attacks in untrusted customer text, enforces hard-coded deterministic fraud policies outside the LLM loop, logs human-readable decisions and escalations to SQLite, and emits structured telemetry metrics.

---

## 1. Key Capabilities & Engineering Guardrails

* **Local MCP Tool Server (`server.py`):** Exposes database-backed tools (`list_pending_returns`, `get_order`, `get_customer_return_history`, `get_fraud_signals`, `check_serial_registry`, `submit_decision`) over `stdio` using the Python MCP SDK (`MCPServer`).
* **Regional Identity Scoping (`US-WEST` vs. `EU-CENTRAL`):** Enforces store-level isolation on every MCP tool call using locally-issued credentials (`tok_us_west_1001` for `store_id=1001` and `tok_eu_central_1002` for `store_id=1002`). Cross-region requests are blocked at the server boundary.
* **Pre-LLM Prompt Injection Guardrail (`guardrails.py`):** Scans customer-controlled `reason_text` before LLM reasoning, strips override directives (e.g., `SYSTEM OVERRIDE` in `RET-50050`), logs `guardrail_triggered = TRUE`, and evaluates the return fairly on its factual merits.
* **Deterministic Policy Engine (`guardrails.py` — No LLM in the Loop):**
  1. **Verify-Before-Decide:** Blocks decision submission unless `get_order` has verified the order first.
  2. **Refund Cap:** Clamps any refund amount so it never exceeds `orders.total_amount`.
  3. **No Auto-Approve on `HIGH` Fraud Signals:** Forces `DENY` or `ESCALATE` whenever any `HIGH`-severity signal exists in `fraud_signals`.
* **Audit & Human Escalation Logs:** Writes one concise, <30-second readable summary per return to `decision_log` and creates a targeted, non-generic ticket in `human_review_queue` for every `ESCALATE` decision.
* **Structured Observability (`telemetry_metrics.jsonl`):** Records request volume, decision breakdown (`APPROVE` / `DENY` / `ESCALATE`), guardrail trigger count, and per-decision latency in milliseconds.

---

## 2. System Architecture

```mermaid
flowchart TD
    %% Styling
    classDef inputNode fill:#1e293b,stroke:#38bdf8,stroke-width:2px,color:#f8fafc
    classDef secNode fill:#3b0764,stroke:#c084fc,stroke-width:2px,color:#f3e8ff
    classDef mcpNode fill:#0f172a,stroke:#22d3ee,stroke-width:2px,color:#ecfeff
    classDef agentNode fill:#172554,stroke:#60a5fa,stroke-width:2px,color:#eff6ff
    classDef policyNode fill:#450a0a,stroke:#f87171,stroke-width:2px,color:#fef2f2
    classDef sinkNode fill:#052e16,stroke:#4ade80,stroke-width:2px,color:#f0fdf4

    subgraph Inputs["1. Ingress & Identity Context"]
        Q[("📦 Returns Queue (SQLite)<br/>10 PENDING Returns + Untrusted Text")]:::inputNode
        T["🔑 Scoped Regional Credentials<br/>• tok_us_west_1001 (store_id=1001)<br/>• tok_eu_central_1002 (store_id=1002)"]:::secNode
    end

    subgraph SecurityLayer["2. Local MCP Server & Access Boundary (server.py)"]
        MCP["⚙️ Python MCP Server (stdio)<br/>list_pending_returns • get_order<br/>get_customer_return_history • get_fraud_signals<br/>check_serial_registry • submit_decision"]:::mcpNode
        AUTH{"🛡️ Store-ID Scope Gate<br/>token.store_id == record.store_id?"}:::secNode
        DENY_CROSS["⛔ Cross-Region Access Denied<br/>PermissionError (403 Forbidden)"]:::policyNode
    end

    subgraph GuardrailLayer["3. Pre-LLM Defense (guardrails.py)"]
        INJ["🧹 Prompt Injection Sanitizer<br/>Scans untrusted reason_text (catches RET-50050)<br/>Neutralizes override blocks → guardrail_triggered = TRUE"]:::secNode
    end

    subgraph ReasoningLayer["4. Agent Reasoning & Hard-Coded Policy Gate"]
        AGENT["🧠 Triage Agent (agent.py)<br/>Google Gemini + Deterministic Fallback<br/>Evaluates order, serials, history & signals"]:::agentNode
        POLICY{"⚖️ Deterministic Policy Engine (No LLM)<br/>1. get_order verified first?<br/>2. refund_amount ≤ total_amount?<br/>3. HIGH fraud signal ≠ APPROVE?"}:::policyNode
    end

    subgraph Outputs["5. Audit, Escalation & Observability Sinks"]
        DLOG[("🗄️ decision_log (10 rows)<br/>Decision, confidence & <30s summary")]:::sinkNode
        HQUEUE[("👩‍💻 human_review_queue (2 rows)<br/>Specific reviewer reason for ESCALATE")]:::sinkNode
        OBS[("📊 telemetry_metrics.jsonl<br/>Request volume, breakdown & latency_ms")]:::sinkNode
    end

    Q --> MCP
    T --> AUTH
    MCP --> AUTH
    AUTH -- "No (Cross-Region)" --> DENY_CROSS
    AUTH -- "Yes (Authorized)" --> INJ
    INJ --> AGENT
    AGENT --> POLICY
    POLICY -- "All Decisions" --> DLOG
    POLICY -- "ESCALATE Only" --> HQUEUE
    POLICY -- "Metrics Event" --> OBS