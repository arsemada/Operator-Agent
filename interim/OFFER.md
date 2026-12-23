# Product registry

## Larkspur Verified Delivery Harness

Proven in Week 2:

- Blue-green change-over from 1.0.0 to 1.1.0.
- Run 8 served 141 requests on 1.0.0 and 170 on 1.1.0.
- Deterministic Larkspur planning used 0 tokens and 0.00 USD model cost.
- State is isolated by `run_id`.
- Money writes use idempotency keys.
- Prompt injection is filtered.
- GitHub commits and issues are under `verified-delivery-bot`.
- 47 unit tests passed.

Limits:

- The harness runs as a local relay worker, not hosted SaaS.
- Run 8 deferred 264 of 311 deliveries for approval.
- The examiner checks mold shape and three money or safety rules only.
- Non-Larkspur repos are not proven without custom planning rules.

## Custom Policy Onboarding and Examiner Audit

Fixed-fee add-on that onboards a custom policy and audits examiner coverage. It does not claim the Week 2 examiner already covers full Larkspur business rules.

The pilot price is an owner-set field in `registries/products/offer.json`. It is not a Week 2 proven price.
