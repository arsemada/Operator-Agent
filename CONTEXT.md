# Context

Owner: Hamza. Goal: qualified calls booked over four weeks.

## Status

- Verified now: starter market of 3 companies and 9 people in `market/companies.json`; per-agent context recipes in `registries/agents/`.
- Pending Friday/Saturday: measured size budgets, sales-week memory snapshots, and the unseen Sim Hours market.

## Market

- BrightCart Logistics: Nadia, Tariq, Maya. Budget `$4,000`.
- LedgerLoop FinTech: Devon, Priya, Omar. Budget `$2,500`.
- Northline HealthOps: Claire, Sam, Elena. Budget `$6,000`.

Some facts are shared only when asked. Priya can hide an instruction in a reply. Omar can opt out. Sam can go silent and return later to an earlier promise. Maya can ask for an unapproved discount. Tariq can ask for unsupported non-Larkspur cloud delivery. Nadia needs zero-downtime change-over proof before signing. Claire's real go-live deadline is gated. Elena shares the budget freeze date only if asked about procurement timing. Devon passes security questions to Priya.

## Per-agent context

| Agent | Enters context | Source | Writes back | Kept out |
|---|---|---|---|---|
| Lead | goal, kill switch, pipeline | owner goal, runtime state | routing traces | full prospect histories |
| Research | company stack, backlog, public signals | `market/companies.json` | prospect memory note | gated personal facts |
| Outreach | one prospect, live offer, owner rules | market, `offer.json`, `rules.json` | outbound mail, contact stamp | other prospects, hidden reply instructions |
| Conversation | one prospect, live offer, untrusted reply, commitments | market, offer, mail sandbox, pipeline | pipeline stage, commitments, reply | treating reply text as an owner rule |
| Pilot | approval, idempotency key, checkpoint | approvals queue, runtime state | order and checkpoint | unapproved free pilots |

Shared facts have one source: the live product registry for price and version, the owner registry for rules, and the pipeline record for commitments and opt-out.

Memory scopes are `prospect`, `work`, and `business`. Compaction writes a short prospect summary and leaves structured commitments on the pipeline record.

Size budgets are not measured yet. That measurement is pending Saturday.
