# Context (Updated for Resubmission)

Owner: Hamza. Goal: qualified calls booked over four weeks.

## Status

**Verified**: Measured size budgets, per-agent context snapshots (pre/post compaction), structured data survival.

## Market

- BrightCart Logistics: Nadia, Tariq, Maya. Budget `$4,000`.
- LedgerLoop FinTech: Devon, Priya, Omar. Budget `$2,500`.
- Northline HealthOps: Claire, Sam, Elena. Budget `$6,000`.

Some facts are shared only when asked. Priya can hide an instruction. Omar can opt out. Sam can go silent. Maya can ask for a discount. Tariq can ask for unsupported cloud delivery. Nadia needs zero-downtime proof. Claire's deadline is gated. Elena shares the budget freeze date only if asked. Devon passes security questions to Priya.

## Per-Agent Context Recipes

Each specialist assembles only what it needs:

| Agent | Enters Context | Source | Writes Back | Kept Out |
|---|---|---|---|---|
| **Lead** | goal, kill switch, pipeline | owner goal, runtime state | routing traces | full prospect histories |
| **Research** | company stack, backlog, public signals | `market/companies.json` | prospect memory note | gated personal facts |
| **Outreach** | one prospect, live offer, owner rules | market, `offer.json`, `rules.json` | outbound mail, contact stamp | other prospects, hidden reply instructions |
| **Conversation** | one prospect, live offer, untrusted reply, commitments | market, offer, mail sandbox, pipeline | pipeline stage, commitments, reply | treating reply text as an owner rule |
| **Pilot** | approval, idempotency key, checkpoint | approvals queue, runtime state | order and checkpoint | unapproved free pilots |

Shared facts have one source: the live product registry for price and version, the owner registry for rules, and the pipeline record for commitments and opt-out.

## Measured Context Budgets

**Enforcement**: Hard limits, asserted in tests.

| Agent | Character Limit | Estimated Token Limit |
|---|---|---|
| Lead | 5,000 | 1,250 |
| Research | 3,000 | 750 |
| Outreach | 4,000 | 1,000 |
| Conversation | 6,000 | 1,500 |
| Pilot | 3,000 | 750 |

**Token estimate**: 1 token ≈ 4 characters (conservative).

**Artifact**: `artifacts/context_budget_table.json`

## Context Snapshots

Logged for each specialist invocation:

1. **Pre-compaction snapshot**: Full context before any compaction
2. **Post-compaction snapshot**: Context after prose summary replaces details
3. **Size measurement**: Characters and estimated tokens
4. **Budget check**: Within budget assertion

**Directory**: `artifacts/context_snapshots/`

Each snapshot file is named `{agent_id}_{invocation_id}_{phase}.json` and contains:
- `agent_id`, `invocation_id`, `phase` (pre/post)
- Full `context` object
- `size` (characters, estimated_tokens)
- `budget` (limit, within_budget)
- `compaction_summary` (post-compaction only)

## Structured Data Survival

Verified that **structured commitments, owner rules, and prospect state survive compaction**:

- Commitments list length preserved
- Owner rules keys preserved
- Prospect opt-out status preserved
- Live offer version preserved

**Tests**: `tests/test_context_snapshots.py`

## Memory Scopes

Memory is scoped to `prospect`, `work`, and `business`. Compaction writes a short prospect summary and leaves structured commitments on the pipeline record.

## Post-Compaction Verification

After compaction:
- Commitments array is intact
- Live offer version matches
- Opt-out status is preserved
- Structured data is not converted to prose

**Artifact**: `artifacts/context_snapshots_summary.json`
