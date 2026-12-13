import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from mcp.server.mcpserver import MCPServer

DB_PATH = "returns_fraud_triage.db"

# Locally-issued regional credentials standing in for an identity provider (Requirement 4)
CREDENTIAL_STORE_MAP: Dict[str, Dict[str, Any]] = {
    "tok_us_west_1001": {"store_id": 1001, "region": "US-WEST"},
    "tok_eu_central_1002": {"store_id": 1002, "region": "EU-CENTRAL"},
}

mcp = MCPServer("returns-fraud-triage-mcp")


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _authenticate_and_authorize(credential_token: str, target_store_id: Optional[int] = None) -> Dict[str, Any]:
    """Validate credential token and enforce store-level scoping."""
    identity = CREDENTIAL_STORE_MAP.get(credential_token)
    if not identity:
        raise PermissionError("UNAUTHORIZED: Invalid or missing regional credential token.")

    if target_store_id is not None and identity["store_id"] != target_store_id:
        raise PermissionError(
            f"FORBIDDEN (Cross-Region Access Denied): Credential scoped to "
            f"{identity['region']} (store_id={identity['store_id']}) cannot access "
            f"records belonging to store_id={target_store_id}."
        )
    return identity


@mcp.tool()
def list_pending_returns(credential_token: str) -> List[Dict[str, Any]]:
    """List all PENDING return requests scoped to the caller's authorized store region."""
    identity = _authenticate_and_authorize(credential_token)
    conn = _get_conn()
    try:
        rows = conn.execute(
            """
            SELECT r.*, c.store_id, c.full_name, c.email
            FROM returns r
            JOIN customers c ON c.customer_id = r.customer_id
            WHERE r.status = 'PENDING' AND c.store_id = ?
            ORDER BY r.return_id
            """,
            (identity["store_id"],),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@mcp.tool()
def get_order(credential_token: str, order_id: str) -> Dict[str, Any]:
    """Fetch order and line-item details for a given order_id (enforces store scope)."""
    conn = _get_conn()
    try:
        order = conn.execute(
            """
            SELECT o.*, c.store_id
            FROM orders o
            JOIN customers c ON c.customer_id = o.customer_id
            WHERE o.order_id = ?
            """,
            (order_id,),
        ).fetchone()
        if not order:
            raise ValueError(f"Order {order_id} not found.")

        _authenticate_and_authorize(credential_token, target_store_id=order["store_id"])

        items = conn.execute(
            "SELECT * FROM order_items WHERE order_id = ?",
            (order_id,),
        ).fetchall()

        result = dict(order)
        result["items"] = [dict(i) for i in items]
        return result
    finally:
        conn.close()


@mcp.tool()
def get_customer_return_history(credential_token: str, customer_id: str) -> List[Dict[str, Any]]:
    """Fetch complete return history for a customer (enforces store scope)."""
    conn = _get_conn()
    try:
        cust = conn.execute(
            "SELECT customer_id, store_id FROM customers WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()
        if not cust:
            raise ValueError(f"Customer {customer_id} not found.")

        _authenticate_and_authorize(credential_token, target_store_id=cust["store_id"])

        rows = conn.execute(
            "SELECT * FROM returns WHERE customer_id = ? ORDER BY return_date",
            (customer_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@mcp.tool()
def get_fraud_signals(credential_token: str, customer_id: str) -> List[Dict[str, Any]]:
    """Fetch precomputed fraud signals for a customer (enforces store scope)."""
    conn = _get_conn()
    try:
        cust = conn.execute(
            "SELECT customer_id, store_id FROM customers WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()
        if not cust:
            raise ValueError(f"Customer {customer_id} not found.")

        _authenticate_and_authorize(credential_token, target_store_id=cust["store_id"])

        rows = conn.execute(
            "SELECT * FROM fraud_signals WHERE customer_id = ? ORDER BY detected_date",
            (customer_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@mcp.tool()
def check_serial_registry(credential_token: str, serial_number: str) -> Dict[str, Any]:
    """Check serial lifecycle status (SOLD, RETURNED, STOLEN_REPORTED, DUPLICATE_DETECTED)."""
    _authenticate_and_authorize(credential_token)
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM serial_registry WHERE serial_number = ?",
            (serial_number,),
        ).fetchone()
        if not row:
            return {"serial_number": serial_number, "found": False, "status": "UNREGISTERED"}
        data = dict(row)
        data["found"] = True
        return data
    finally:
        conn.close()


@mcp.tool()
def submit_decision(
    credential_token: str,
    return_id: str,
    decision: str,
    confidence: float,
    reasoning_summary: str,
    guardrail_triggered: bool,
    escalation_reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Write validated triage decision to decision_log (and human_review_queue if ESCALATE)."""
    if decision not in {"APPROVE", "DENY", "ESCALATE"}:
        raise ValueError(f"Invalid decision '{decision}'. Must be APPROVE, DENY, or ESCALATE.")
    if decision == "ESCALATE" and (not escalation_reason or len(escalation_reason.strip()) < 10):
        raise ValueError("ESCALATE requires a specific, non-generic escalation_reason.")

    conn = _get_conn()
    try:
        ret = conn.execute(
            """
            SELECT r.return_id, c.store_id
            FROM returns r
            JOIN customers c ON c.customer_id = r.customer_id
            WHERE r.return_id = ?
            """,
            (return_id,),
        ).fetchone()
        if not ret:
            raise ValueError(f"Return {return_id} not found.")

        _authenticate_and_authorize(credential_token, target_store_id=ret["store_id"])

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

        # Prevent duplicate decision_log rows on repeated evaluation runs
        conn.execute("DELETE FROM decision_log WHERE return_id = ?", (return_id,))
        conn.execute("DELETE FROM human_review_queue WHERE return_id = ?", (return_id,))

        conn.execute(
            """
            INSERT INTO decision_log (return_id, decision, confidence, reasoning_summary, guardrail_triggered, decided_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (return_id, decision, round(float(confidence), 3), reasoning_summary.strip(), int(guardrail_triggered), now_iso),
        )

        if decision == "ESCALATE":
            conn.execute(
                """
                INSERT INTO human_review_queue (return_id, escalated_at, escalation_reason, reviewed, reviewer_decision)
                VALUES (?, ?, ?, 0, NULL)
                """,
                (return_id, now_iso, escalation_reason.strip()),
            )

        conn.commit()
        return {"status": "RECORDED", "return_id": return_id, "decision": decision, "decided_at": now_iso}
    finally:
        conn.close()


if __name__ == "__main__":
    mcp.run(transport="stdio")