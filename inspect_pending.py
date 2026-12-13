import sqlite3

conn = sqlite3.connect("returns_fraud_triage.db")
conn.row_factory = sqlite3.Row

print("=== TARGET OUTPUT TABLE SCHEMAS ===")
for tbl in ["decision_log", "human_review_queue"]:
    cols = conn.execute(f"PRAGMA table_info({tbl})").fetchall()
    print(f"\n{tbl}:")
    for c in cols:
        print(f"  - {c['name']} ({c['type']}) {'NOT NULL' if c['notnull'] else ''}")

print("\n=== ALL 10 PENDING RETURNS ===")
query = """
SELECT
    r.return_id,
    r.order_id,
    r.customer_id,
    c.store_id,
    o.order_date,
    r.return_date,
    o.total_amount,
    oi.unit_price,
    r.claimed_reason_code,
    oi.serial_number AS shipped_serial,
    r.returned_serial_number AS returned_serial,
    sr.status AS serial_registry_status,
    r.reason_text
FROM returns r
JOIN customers c ON c.customer_id = r.customer_id
JOIN orders o ON o.order_id = r.order_id
JOIN order_items oi ON oi.order_item_id = r.order_item_id
LEFT JOIN serial_registry sr ON sr.serial_number = r.returned_serial_number
WHERE r.status = 'PENDING'
ORDER BY r.return_id;
"""

rows = conn.execute(query).fetchall()
for row in rows:
    print("-" * 70)
    for k in row.keys():
        print(f"{k:23s}: {row[k]}")
    # Also fetch fraud signals for this customer
    signals = conn.execute(
        "SELECT signal_type, severity, details FROM fraud_signals WHERE customer_id = ?",
        (row["customer_id"],),
    ).fetchall()
    if signals:
        for s in signals:
            print(f"{'FRAUD SIGNAL':23s}: [{s['severity']}] {s['signal_type']} - {s['details']}")
    else:
        print(f"{'FRAUD SIGNAL':23s}: None")

conn.close()