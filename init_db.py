import re
import sqlite3
from pathlib import Path

sql_path = Path("seed_database.sql")
db_path = Path("returns_fraud_triage.db")

if db_path.exists():
    db_path.unlink()

raw_sql = sql_path.read_text(encoding="utf-8")

# Clean MySQL-specific statements so SQLite executes cleanly
cleaned_lines = []
for line in raw_sql.splitlines():
    upper = line.strip().upper()
    if upper.startswith(("CREATE DATABASE", "USE ", "SET ", "LOCK TABLES", "UNLOCK TABLES")):
        continue
    # Replace MySQL AUTO_INCREMENT with SQLite AUTOINCREMENT
    line = re.sub(r"\bINT\s+AUTO_INCREMENT\b", "INTEGER", line, flags=re.IGNORECASE)
    line = re.sub(r"\bAUTO_INCREMENT\b", "AUTOINCREMENT", line, flags=re.IGNORECASE)
    # Remove trailing MySQL table options like ENGINE=InnoDB ...
    line = re.sub(r"\)\s*ENGINE=.*?;", ");", line, flags=re.IGNORECASE)
    cleaned_lines.append(line)

cleaned_sql = "\n".join(cleaned_lines)

conn = sqlite3.connect(db_path)
conn.executescript(cleaned_sql)

# Verify row counts against the project brief
tables = ["stores", "customers", "orders", "order_items", "serial_registry", "returns", "fraud_signals"]
for table in tables:
    count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    print(f"{table:18s}: {count} rows")

pending = conn.execute("SELECT COUNT(*) FROM returns WHERE status = 'PENDING'").fetchone()[0]
print(f"\nLive PENDING returns to triage: {pending}")
conn.close()