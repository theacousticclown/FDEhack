# Discovery — Dellivery NDR Rescue

## Users and current workflow
Primary users are brand-operations teams, support agents and customers whose COD shipment generates a non-delivery report (NDR). Per the brief, the TMS records an NDR after a failed delivery attempt; operations staff manually call the customer, clarify the issue, collect a new slot or corrected address, and write the result back. Each RTO is estimated to cost the brand ₹150–₹200.

Proposed flow: TMS NDR → orchestrator → customer chat in the customer's language → structured confirmation → validated TMS write-back → shipment timeline and operations console. Ambiguous cases move to a human.

## Success metrics
- Contact rate: eligible NDR shipments reached / eligible NDR shipments.
- Resolution rate: contacted shipments with a confirmed valid outcome / contacted shipments.
- Reattempt success: scheduled reattempts that subsequently reach delivered / scheduled reattempts.
- Rescue rate: shipments delivered after intervention / eligible NDR shipments. Scheduling alone is not a rescue.
- RTO rate: shipments ending in RTO / eligible NDR shipments.
- Time to resolve: median and p90 from first contact to confirmed outcome.
- Safety: STOP compliance, duplicate writes, incorrect address updates, unsupported refund/discount promises and human escalation rate.

Establish a baseline during week 1 before setting improvement targets; synthetic pilot counts are not an operational baseline.

## Scope and non-scope
In scope: NDR ingestion; five reason-specific workflows; English, Hindi, Hinglish and Tamil; delivery date/slot; corrected address, landmark and pincode validation; prepaid opt-in; refusal/RTO confirmation; one reminder; STOP; polite abuse closure; human takeover; idempotent write-back; shipment timeline; operations console; evaluator hooks.

Out of scope: payment collection, refunds/discounts, route optimization, unsupported geocoding, unconsented voice calls, autonomous decisions on ambiguous disputes, and claiming rescue before carrier delivery confirmation. The chat UI is a simulator, not a live WhatsApp Business integration.

## Risks and mitigations
- TMS schema/transient errors: centralized adapter, bounded retry, Retry-After, pagination validation and sandbox contract tests.
- Lost write response: durable ledger, stable logical action ID/idempotency key; reconcile before retrying.
- Incorrect address: require complete address, landmark and six-digit pincode; write only when serviceability is explicitly confirmed.
- LLM mistakes/prompt injection: deterministic rules for pilot; any future LLM limited to masked intent extraction and cannot authorize writes.
- PII exposure: mask phone in display/logging, minimize stored conversation details and keep secrets in server environment variables.
- Customer safety: honor STOP, never promise refunds/discounts, close abusive conversations politely and route ambiguity to humans.
- False rescue reporting: distinguish contacted, scheduled, resolved and delivered statuses.
- Scale: queue work, stay below 30 requests/minute and use distributed rate limiting for multiple replicas.

## Five-day pilot trade-off
Prioritize a reliable read → conversation → validated write → audit loop over production channel integration. Pilot with a small brand cohort under human supervision and inspect wrong-reschedule cases daily before expanding.
