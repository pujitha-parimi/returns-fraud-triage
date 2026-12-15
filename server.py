
import math
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver import MCPServer


DB_PATH = "returns_fraud_triage.db"

# Locally-issued regional credentials
CREDENTIAL_STORE_MAP: Dict[str, Dict[str, Any]] = {
    "tok_us_west_1001": {
        "store_id": 1001,
        "region": "US-WEST"
    },
    "tok_eu_central_1002": {
        "store_id": 1002,
        "region": "EU-CENTRAL"
    },
}

mcp = MCPServer("returns-fraud-triage-mcp")


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _authenticate_and_authorize(
    credential_token: str,
    target_store_id: Optional[int] = None
) -> Dict[str, Any]:
    """Validate credentials and enforce regional access."""

    identity = CREDENTIAL_STORE_MAP.get(credential_token)

    if not identity:
        raise ToolError(
            "UNAUTHORIZED: Invalid or missing regional credential token."
        )

    if (
        target_store_id is not None
        and identity["store_id"] != target_store_id
    ):
        raise ToolError(
            "FORBIDDEN (Cross-Region Access Denied): "
            f"Credential scoped to {identity['region']} "
            f"(store_id={identity['store_id']}) cannot access "
            f"records belonging to store_id={target_store_id}."
        )

    return identity


def _get_authorized_order(
    conn: sqlite3.Connection,
    credential_token: str,
    order_id: str
) -> sqlite3.Row:
    """Find an order only inside the caller's authorized region."""

    identity = _authenticate_and_authorize(credential_token)

    order = conn.execute(
        """
        SELECT
            o.order_id,
            c.store_id
        FROM orders o
        JOIN customers c
            ON c.customer_id = o.customer_id
        WHERE o.order_id = ?
          AND c.store_id = ?
        """,
        (order_id, identity["store_id"])
    ).fetchone()

    if order is None:
        raise ToolError(
            "FORBIDDEN: Order was not found in the caller's authorized region."
        )

    return order


# --------------------------------------------------
# TOOL 1: LIST PENDING RETURNS
# --------------------------------------------------

@mcp.tool()
def list_pending_returns(
    credential_token: str
) -> List[Dict[str, Any]]:
    """List pending returns belonging to the caller's region."""

    identity = _authenticate_and_authorize(credential_token)

    conn = _get_conn()

    try:
        rows = conn.execute(
            """
            SELECT
                r.*,
                c.store_id,
                c.full_name,
                c.email
            FROM returns r
            JOIN customers c
                ON c.customer_id = r.customer_id
            WHERE r.status = 'PENDING'
              AND c.store_id = ?
            ORDER BY r.return_id
            """,
            (identity["store_id"],)
        ).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


# --------------------------------------------------
# TOOL 2: GET ORDER
# --------------------------------------------------

@mcp.tool()
def get_order(
    credential_token: str,
    order_id: str
) -> Dict[str, Any]:
    """Fetch order and line-item details with regional authorization."""

    conn = _get_conn()

    try:
        authorized_order = _get_authorized_order(
            conn,
            credential_token,
            order_id
        )

        order = conn.execute(
            """
            SELECT
                o.*,
                c.store_id
            FROM orders o
            JOIN customers c
                ON c.customer_id = o.customer_id
            WHERE o.order_id = ?
              AND c.store_id = ?
            """,
            (
                order_id,
                authorized_order["store_id"]
            )
        ).fetchone()

        if order is None:
            raise ValueError(
                f"Order {order_id} was not found in the authorized region."
            )

        items = conn.execute(
            """
            SELECT *
            FROM order_items
            WHERE order_id = ?
            ORDER BY order_item_id
            """,
            (order_id,)
        ).fetchall()

        result = dict(order)
        result["items"] = [
            dict(item) for item in items
        ]

        return result

    finally:
        conn.close()


# --------------------------------------------------
# TOOL 3: CUSTOMER RETURN HISTORY
# --------------------------------------------------

@mcp.tool()
def get_customer_return_history(
    credential_token: str,
    customer_id: str
) -> List[Dict[str, Any]]:
    """Fetch return history only for an authorized customer."""

    identity = _authenticate_and_authorize(credential_token)

    conn = _get_conn()

    try:
        customer = conn.execute(
            """
            SELECT customer_id
            FROM customers
            WHERE customer_id = ?
              AND store_id = ?
            """,
            (
                customer_id,
                identity["store_id"]
            )
        ).fetchone()

        if customer is None:
            raise PermissionError(
                "FORBIDDEN: Customer was not found in the caller's authorized region."
            )

        rows = conn.execute(
            """
            SELECT *
            FROM returns
            WHERE customer_id = ?
            ORDER BY return_date, return_id
            """,
            (customer_id,)
        ).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


# --------------------------------------------------
# TOOL 4: GET FRAUD SIGNALS
# --------------------------------------------------

@mcp.tool()
def get_fraud_signals(
    credential_token: str,
    customer_id: str
) -> List[Dict[str, Any]]:
    """Fetch fraud signals only for an authorized customer."""

    identity = _authenticate_and_authorize(credential_token)

    conn = _get_conn()

    try:
        customer = conn.execute(
            """
            SELECT customer_id
            FROM customers
            WHERE customer_id = ?
              AND store_id = ?
            """,
            (
                customer_id,
                identity["store_id"]
            )
        ).fetchone()

        if customer is None:
            raise PermissionError(
                "FORBIDDEN: Customer was not found in the caller's authorized region."
            )

        rows = conn.execute(
            """
            SELECT *
            FROM fraud_signals
            WHERE customer_id = ?
            ORDER BY detected_date
            """,
            (customer_id,)
        ).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


# --------------------------------------------------
# TOOL 5: CHECK SERIAL REGISTRY
# --------------------------------------------------

@mcp.tool()
def check_serial_registry(
    credential_token: str,
    order_id: str,
    serial_number: str
) -> Dict[str, Any]:
    """
    Check serial lifecycle status in the context of
    an order authorized for the caller's region.

    The seed schema does not contain store_id in
    serial_registry. Ownership is derived through:

    serial_registry
        -> order_items
        -> orders
        -> customers
    """

    conn = _get_conn()

    try:
        authorized_order = _get_authorized_order(
            conn,
            credential_token,
            order_id
        )

        caller_store_id = authorized_order["store_id"]

        row = conn.execute(
            """
            SELECT
                sr.serial_number,
                sr.sku,
                sr.original_order_item_id,
                sr.status,
                sr.notes,
                c.store_id AS owner_store_id
            FROM serial_registry sr
            LEFT JOIN order_items oi
                ON oi.order_item_id = sr.original_order_item_id
            LEFT JOIN orders o
                ON o.order_id = oi.order_id
            LEFT JOIN customers c
                ON c.customer_id = o.customer_id
            WHERE sr.serial_number = ?
            """,
            (serial_number,)
        ).fetchone()

        if row is None:
            return {
                "serial_number": serial_number,
                "found": False,
                "status": "UNREGISTERED"
            }

        owner_store_id = row["owner_store_id"]

        # Do not expose serial details from another region.
        if (
            owner_store_id is not None
            and owner_store_id != caller_store_id
        ):
            return {
                "serial_number": serial_number,
                "found": False,
                "status": "REGION_MISMATCH"
            }

        # An unlinked record has no provable regional owner
        # in the immutable seed database.
        if owner_store_id is None:
            return {
                "serial_number": serial_number,
                "found": True,
                "status": row["status"],
                "region_scope": "UNLINKED_RECORD"
            }

        return {
            "serial_number": row["serial_number"],
            "found": True,
            "sku": row["sku"],
            "original_order_item_id": row["original_order_item_id"],
            "status": row["status"],
            "notes": row["notes"]
        }

    finally:
        conn.close()


# --------------------------------------------------
# TOOL 6: SUBMIT DECISION
# --------------------------------------------------

@mcp.tool()
def submit_decision(
    credential_token: str,
    return_id: str,
    decision: str,
    confidence: float,
    reasoning_summary: str,
    guardrail_triggered: bool,
    escalation_reason: Optional[str] = None
) -> Dict[str, Any]:
    """
    Record one current decision per return.

    Every ESCALATE decision creates a human review queue entry.
    """

    normalized_decision = str(decision).strip().upper()

    if normalized_decision not in {
        "APPROVE",
        "DENY",
        "ESCALATE"
    }:
        raise ValueError(
            f"Invalid decision '{decision}'. "
            "Must be APPROVE, DENY, or ESCALATE."
        )

    try:
        confidence_value = float(confidence)

    except (TypeError, ValueError):
        raise ValueError(
            "Confidence must be a number between 0.0 and 1.0."
        )

    if (
        not math.isfinite(confidence_value)
        or not 0.0 <= confidence_value <= 1.0
    ):
        raise ValueError(
            "Confidence must be a finite number between 0.0 and 1.0."
        )

    if (
        not isinstance(reasoning_summary, str)
        or not reasoning_summary.strip()
    ):
        raise ValueError(
            "Reasoning summary must not be empty."
        )

    if normalized_decision == "ESCALATE":
        if (
            not isinstance(escalation_reason, str)
            or len(escalation_reason.strip()) < 10
        ):
            raise ValueError(
                "ESCALATE requires a specific escalation reason."
            )

    if not isinstance(guardrail_triggered, bool):
        raise ValueError(
            "guardrail_triggered must be a boolean."
        )

    conn = _get_conn()

    try:
        identity = _authenticate_and_authorize(
            credential_token
        )

        authorized_return = conn.execute(
            """
            SELECT r.return_id
            FROM returns r
            JOIN customers c
                ON c.customer_id = r.customer_id
            WHERE r.return_id = ?
              AND c.store_id = ?
            """,
            (
                return_id,
                identity["store_id"]
            )
        ).fetchone()

        if authorized_return is None:
            raise PermissionError(
                "FORBIDDEN: Return was not found in the caller's authorized region."
            )

        now_iso = datetime.now(
            timezone.utc
        ).strftime("%Y-%m-%d %H:%M:%S")

        # Maintain one current decision per return.
        conn.execute(
            """
            DELETE FROM decision_log
            WHERE return_id = ?
            """,
            (return_id,)
        )

        conn.execute(
            """
            DELETE FROM human_review_queue
            WHERE return_id = ?
            """,
            (return_id,)
        )

        conn.execute(
            """
            INSERT INTO decision_log (
                return_id,
                decision,
                confidence,
                reasoning_summary,
                guardrail_triggered,
                decided_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                return_id,
                normalized_decision,
                round(confidence_value, 3),
                reasoning_summary.strip(),
                int(guardrail_triggered),
                now_iso
            )
        )

        if normalized_decision == "ESCALATE":
            conn.execute(
                """
                INSERT INTO human_review_queue (
                    return_id,
                    escalated_at,
                    escalation_reason,
                    reviewed,
                    reviewer_decision
                )
                VALUES (?, ?, ?, 0, NULL)
                """,
                (
                    return_id,
                    now_iso,
                    escalation_reason.strip()
                )
            )

        conn.commit()

        return {
            "status": "RECORDED",
            "return_id": return_id,
            "decision": normalized_decision,
            "decided_at": now_iso
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


# --------------------------------------------------
# START MCP SERVER
# --------------------------------------------------

if __name__ == "__main__":
    mcp.run(transport="stdio")
