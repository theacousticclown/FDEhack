# Architecture

```text
TMS NDR API
  | polling + pagination
  v
FastAPI orchestrator ---- SQLite shipment store + event timeline
  |
  v
Reason-specific multilingual state machine
  |
  v
Customer chat simulator
  |
  v
Structured customer confirmation
  |
  v
Date / pincode validation
  |
  v
Persistent action ledger + idempotency key
  |
  v
TMS write-back

Operations console <---- shipment, conversation and timeline APIs
Evaluator hooks ----> conversation start/message APIs
```

The pilot uses deterministic conversation logic for predictable actions. The web chat is a simulator, not WhatsApp Business API. SQLite is single-instance pilot storage; use PostgreSQL and Redis for multi-instance deployment.
