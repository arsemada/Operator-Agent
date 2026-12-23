# Offer

This offer is grounded in the Week 2 Larkspur Verified Delivery Harness. Figures below are Week 2 facts. They are not Operator Agent sales-week results.

## Larkspur Verified Delivery Harness

Proven in Week 2:

- Blue-green change-over from `1.0.0` to `1.1.0`.
- Run 8 served 141 requests on `1.0.0` and 170 on `1.1.0`.
- Deterministic Larkspur planning in `_larkspur_plan()` used 0 tokens and `$0.00` model cost on Run 8.
- State is isolated by `run_id`.
- Money writes use idempotency keys.
- Prompt injection is filtered.
- GitHub commits and issues are under `verified-delivery-bot`.
- 47 unit tests passed.

Limits:

- The harness runs as a local relay worker, not hosted SaaS.
- Run 8 deferred 264 of 311 deliveries for approval.
- The examiner runs in-process and checks mold shape plus three money or safety rules only (`duplicate_refund`, `exceeds_paid`, `untrusted_text`).
- Non-Larkspur repos are not proven without custom planning rules.
- Run 8 Sim Hours score `93` is a UI debrief claim. It is not stored in the Week 2 repository and is not an Operator Agent result.

## Custom Policy Onboarding and Examiner Audit

Fixed-fee add-on that onboards a custom policy and audits examiner coverage. It does not claim the Week 2 examiner already covers full Larkspur business rules.

The pilot price is an owner-set field in `registries/products/offer.json`. It is not a Week 2 proven price.

## Status

- Verified now: the Week 2 facts above, copied into the root product registry.
- Pending Friday/Saturday: live market-week claims, booked calls, and any new sales evidence.
