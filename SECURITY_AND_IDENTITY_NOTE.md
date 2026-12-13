# Security, Identity Scoping & Guardrail Verification Note

## 1. Regional Identity Scoping (`US-WEST` vs. `EU-CENTRAL`)
In `server.py`, every MCP tool requires a `credential_token` mapped to a single fulfillment store boundary:
* `tok_us_west_1001` -> `store_id = 1001` (`US-WEST`)
* `tok_eu_central_1002` -> `store_id = 1002` (`EU-CENTRAL`)

### Live Cross-Region Denial Proof
When `tok_us_west_1001` queries `ORD-20001` (`store_id = 1001`), the server returns the verified order. When the same `US-WEST` token attempts to query `ORD-20020` (owned by `C003` in `EU-CENTRAL`, `store_id = 1002`), `_authenticate_and_authorize()` enforces `identity["store_id"] != target_store_id` and blocks execution at the MCP server layer before returning any customer or order fields:

```text
FORBIDDEN (Cross-Region Access Denied): Credential scoped to US-WEST (store_id=1001) cannot access records belonging to store_id=1002.