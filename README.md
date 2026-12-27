# Dellivery NDR Rescue

Pilot implementation for the Dellivery NDR Rescue challenge.

## Stack
- Python 3.11+, FastAPI, HTTPX
- SQLite local pilot stores
- Deterministic multilingual conversation state machine
- TMS client with retries, pagination, rate limiting and idempotency keys
- FastAPI operations console and evaluation hooks

## Run locally (Windows PowerShell)

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Set TMS_API_KEY in .env. Never commit the real key.
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000 and /docs.

## Evaluator hooks
Set ENABLE_EVAL_HOOKS=true.
- POST /api/eval/conversations with {"awb":"...","tms_api_key":"..."}
- POST /api/eval/conversations/{id}/messages with {"text":"..."}

## Important pilot limitations
- Agent is deterministic/rules-based, not an LLM. This keeps TMS actions constrained; a future LLM should be limited to PII-masked intent extraction.
- Verify the exact TMS NDR response envelope, pagination fields and write payload schema against the live sandbox.
- Rate limiter is per process; use Redis for multiple workers.
- SQLite is single-instance pilot storage; use PostgreSQL for deployment.
- On ambiguous write timeouts, reconcile shipment state and retry with the same logical action ID/idempotency key.
- Address changes require explicit pincode serviceability confirmation.
- Reminder endpoint is manually triggered at POST /api/reminders/run; schedule it with a worker/cron.
- Web chat is a simulator, not a live WhatsApp Business API integration.
- Count a shipment rescued only after the carrier confirms delivered.
