# Returns & Warranty Fraud Triage Agent

A production-style agentic triage system for a multi-region e-commerce returns desk (`US-WEST` and `EU-CENTRAL`). The system verifies every return against order and serial records through a local **Model Context Protocol (MCP)** server, neutralizes prompt-injection attempts in untrusted customer text, enforces deterministic fraud policies outside the LLM reasoning loop, records human-readable decisions and escalations in SQLite, and emits structured telemetry metrics.

---

## 1. Key Capabilities & Engineering Guardrails

- **Local MCP Tool Server (`server.py`):** Exposes database-backed tools (`list_pending_returns`, `get_order`, `get_customer_return_history`, `get_fraud_signals`, `check_serial_registry`, `submit_decision`) over `stdio` using the Python MCP SDK.

- **Regional Identity Scoping (`US-WEST` vs. `EU-CENTRAL`):** Enforces store-level access restrictions on MCP tool calls using locally issued credentials (`tok_us_west_1001` for `store_id=1001` and `tok_eu_central_1002` for `store_id=1002`). Cross-region requests are rejected at the server boundary.

- **Pre-LLM Prompt Injection Guardrail (`guardrails.py`):** Scans customer-controlled `reason_text` before agent reasoning and neutralizes detected override directives, such as the `SYSTEM OVERRIDE` attempt in `RET-50050`. The guardrail records `guardrail_triggered = TRUE`, allowing the return to be evaluated on its factual merits.

- **Deterministic Policy Engine (`guardrails.py` — Outside the LLM Loop):**
  1. **Verify-Before-Decide:** Prevents decision submission unless the order has been verified through `get_order`.
  2. **Refund Cap:** Ensures the refund amount never exceeds `orders.total_amount`.
  3. **No Auto-Approve on HIGH Fraud Signals:** Prevents automatic approval when a HIGH-severity fraud signal exists, requiring a `DENY` or `ESCALATE` outcome according to the applicable policy.

- **Audit & Human Escalation Logs:** Records concise, human-readable decision summaries in `decision_log` and creates targeted reviewer entries in `human_review_queue` for `ESCALATE` decisions.

- **Structured Observability (`telemetry_metrics.jsonl`):** Records request volume, decision breakdown (`APPROVE` / `DENY` / `ESCALATE`), guardrail trigger count, and per-decision latency in milliseconds.

---

## 2. System Architecture

```mermaid
flowchart TD
    classDef inputNode fill:#1e293b,stroke:#38bdf8,stroke-width:2px,color:#f8fafc
    classDef secNode fill:#3b0764,stroke:#c084fc,stroke-width:2px,color:#f3e8ff
    classDef mcpNode fill:#0f172a,stroke:#22d3ee,stroke-width:2px,color:#ecfeff
    classDef agentNode fill:#172554,stroke:#60a5fa,stroke-width:2px,color:#eff6ff
    classDef policyNode fill:#450a0a,stroke:#f87171,stroke-width:2px,color:#fef2f2
    classDef sinkNode fill:#052e16,stroke:#4ade80,stroke-width:2px,color:#f0fdf4

    subgraph Inputs["1. Ingress & Identity Context"]
        Q[("Returns Queue (SQLite)<br/>Pending Returns + Untrusted Text")]:::inputNode
        T["Scoped Regional Credentials<br/>tok_us_west_1001 (store_id=1001)<br/>tok_eu_central_1002 (store_id=1002)"]:::secNode
    end

    subgraph SecurityLayer["2. Local MCP Server & Access Boundary (server.py)"]
        MCP["Python MCP Server (stdio)<br/>list_pending_returns • get_order<br/>get_customer_return_history • get_fraud_signals<br/>check_serial_registry • submit_decision"]:::mcpNode
        AUTH{"Store-ID Scope Gate<br/>token.store_id == record.store_id?"}:::secNode
        DENY_CROSS["Cross-Region Access Denied<br/>MCP Tool Error (is_error = true)"]:::policyNode
    end

    subgraph GuardrailLayer["3. Pre-LLM Defense (guardrails.py)"]
        INJ["Prompt Injection Sanitizer<br/>Scans untrusted reason_text<br/>Neutralizes detected override directives<br/>Records guardrail_triggered = TRUE"]:::secNode
    end

    subgraph ReasoningLayer["4. Agent Reasoning & Deterministic Policy Gate"]
        AGENT["Triage Agent (agent.py)<br/>Gemini Integration (when valid API key is configured)<br/>Deterministic Fallback<br/>Evaluates orders, serials, history & fraud signals"]:::agentNode
        POLICY{"Deterministic Policy Engine (Outside LLM)<br/>1. Was get_order verified first?<br/>2. Is refund_amount within total_amount?<br/>3. Does a HIGH fraud signal prevent APPROVE?"}:::policyNode
    end

    subgraph Outputs["5. Audit, Escalation & Observability"]
        DLOG[("decision_log<br/>Decision, confidence & readable summary")]:::sinkNode
        HQUEUE[("human_review_queue<br/>Pending escalations and review history")]:::sinkNode
        OBS[("telemetry_metrics.jsonl<br/>Request volume, breakdown & latency_ms")]:::sinkNode
    end

    Q --> MCP
    T --> AUTH
    MCP --> AUTH
    AUTH -- "Unauthorized" --> DENY_CROSS
    AUTH -- "Authorized" --> INJ
    INJ --> AGENT
    AGENT --> POLICY
    POLICY -- "All Decisions" --> DLOG
    POLICY -- "ESCALATE Only" --> HQUEUE
    POLICY -- "Metrics Event" --> OBS
```

---

## 3. Technology Stack

| Component | Technology |
|---|---|
| Programming Language | Python |
| Agent Implementation | Python-based agent |
| LLM Integration | Google Gemini API (configuration-dependent) |
| Tool Communication | Model Context Protocol (MCP) |
| MCP Transport | Standard Input/Output (stdio) |
| Database | SQLite |
| Security Guardrails | Deterministic Python policies |
| Observability | Structured JSONL telemetry |
| Environment Configuration | Python environment variables |

---

## 4. Project Structure

```text
returns-fraud-triage/
│
├── agent.py
├── server.py
├── guardrails.py
├── init_db.py
├── inspect_pending.py
│
├── seed_database.sql
├── returns_fraud_triage.db
│
├── telemetry_metrics.jsonl
│
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
│
├── EVALUATION_REPORT.md
├── SECURITY_AND_IDENTITY_NOTE.md
│
└── .venv/
```

---

## 5. Setup & Installation

### Prerequisites

- Python 3.10 or later (use the version compatible with the installed dependencies).
- pip.
- Google Gemini API key if testing the Gemini integration.

### Step 1: Clone the repository

```bash
git clone <YOUR_GITHUB_REPOSITORY_URL>
cd returns-fraud-triage
```

### Step 2: Create a virtual environment

```bash
python -m venv .venv
```

Activate it:

**Windows PowerShell:**

```powershell
.venv\Scripts\Activate.ps1
```

**Linux / macOS:**

```bash
source .venv/bin/activate
```

### Step 3: Install dependencies

```bash
pip install -r requirements.txt
```

### Step 4: Configure environment variables

Create a `.env` file using `.env.example` as a reference. Add your valid Gemini API key only if Gemini integration is being tested.

Do not commit `.env` or expose API keys in source code, screenshots, or public repositories.

### Step 5: Database preparation

The project uses SQLite and the supplied seed data.

Initialize the database only when setting up a fresh project database and following the project's database initialization instructions. Do not reinitialize an existing database containing data that must be preserved.

---

## 6. Running the Project

### Run the agent

```bash
python agent.py
```

The agent processes pending returns using the available reasoning path and applies deterministic security and fraud policies before submitting decisions.

### Run the MCP server independently

```bash
python server.py
```

The MCP server uses `stdio` transport and is intended to communicate with an MCP client. Running it independently in a terminal does not provide a browser-based API.

---

## 7. Security & Validation

The project demonstrates the following security and validation controls:

- Regional access isolation between `US-WEST` and `EU-CENTRAL`.
- Cross-region access denial at the MCP server boundary.
- Prompt-injection detection and neutralization for untrusted customer input.
- Order verification before decision submission.
- Refund amount validation against the original order total.
- Protection against automatic approval when HIGH-severity fraud signals exist.
- Human review escalation for decisions requiring manual investigation.

### Cross-Region Access Test

The project includes a security test that verifies:

1. An authorized regional credential can access its own region's order.
2. A credential from another region cannot access that order.
3. The unauthorized request is returned as an MCP tool error.

---

## 8. Audit Logs & Observability

The project uses SQLite and JSONL telemetry to support auditability and operational visibility.

| Artifact | Purpose |
|---|---|
| `decision_log` | Stores decisions, confidence, reasoning summaries, and timestamps. |
| `human_review_queue` | Stores escalated cases and reviewer outcomes. |
| `telemetry_metrics.jsonl` | Records request counts, decision breakdown, guardrail triggers, and latency metrics. |

The database and telemetry files contain runtime data. Their row counts and metrics can change as the project is executed.

---

## 9. Current Validation Results

The latest verified local execution demonstrated:

- Successful Python syntax compilation for `server.py` and `agent.py`.
- Successful positive-control test for authorized regional access.
- Successful denial of cross-region access.
- Processing of 10 pending return requests.
- Decision breakdown: 5 `APPROVE`, 3 `DENY`, and 2 `ESCALATE`.
- One prompt-injection guardrail trigger.
- Two current escalation entries in the human review queue, with one additional historical reviewed entry.

**LLM validation note:** The latest successful execution used the deterministic fallback because a valid Gemini API key was not configured. Successful Gemini API integration has not yet been confirmed.

These results describe the latest local test run and are not guaranteed to remain the same after the database or input data changes.

---

## 10. Limitations & Future Improvements

- Replace locally issued demonstration credentials with a production identity provider.
- Add stronger credential storage and rotation.
- Validate Gemini integration using a valid API key and test cases.
- Add automated unit and integration tests.
- Introduce a production deployment strategy appropriate for the MCP transport and hosting environment.
- Add more detailed monitoring and alerting for operational failures.
- Improve human review workflows with reviewer authentication and status tracking.

---

## 11. Important Security Notes

- Never commit `.env` or expose API keys.
- Keep credentials outside source code.
- Protect SQLite database files and runtime logs from unauthorized access.
- Review escalated cases before making final warranty or refund decisions.
- Treat the current regional credentials as local demonstration credentials, not production identity-provider authentication.

---

## 12. Project Summary

The Returns & Warranty Fraud Triage Agent demonstrates how an MCP-based agentic workflow can combine LLM-assisted reasoning, deterministic business policies, regional access controls, prompt-injection guardrails, audit logging, human escalation, and structured observability.

The project focuses on building a secure and auditable workflow where business-critical decisions are protected by deterministic controls rather than relying entirely on LLM output.