# Results

## Verified now

Local Operator Agent results below come from this repository on 26 Dec 2026. They are foundation and starter-market numbers, not Market Week sales totals.

### Test suite

```powershell
python -m pytest -q
```

Result: **19 passed**. The same command was run three times from clean pytest states and returned `19 passed` each time.

Covered phases:

- schema and rule validation
- live offer persistence after a price update and reload
- normal free-pilot and repo-access requests wait for owner approval
- claim checker blocks unverified offer-limit claims
- daily budget gate
- `lead` routing loop
- `qualified_calls`
- gated-fact `ask()`
- swappable adapter tests for model cost, forbidden claims, factory idempotency, and a custom market roster

The earlier starter checks still pass: live price updates, prompt-injection block, idempotent restart, compaction that keeps a commitment, opt-out, discount approval, unsupported capability refusal, the kill switch, and registry schema validation.

### End-to-end CLI cycle

```powershell
python -m src.operator_agent
```

Run against `market/companies.json` from a clean `runtime/` directory. Two clean runs produced the same CLI output and the same counts.

| Measure | Recorded value |
|---|---|
| Companies researched | 3 (`brightcart`, `ledgerloop`, `northline`) |
| Outreach sent | 6 |
| Skipped or blocked actions | 0 |
| `qualified_calls` | 0 |
| Total recorded `cost_usd` | 0.0 |
| Trace count | 18 |
| Outbound mail | 6 |
| Pilot orders | 0 |

First-cycle CLI lines:

```text
nadia routed research
tariq routed outreach
maya routed outreach
devon routed research
priya routed outreach
omar routed outreach
claire routed research
sam routed outreach
elena routed outreach
```

A second cycle on that same saved state sent the remaining 3 outreach messages (`nadia`, `devon`, `claire`) and marked the other 6 prospects `idle` with reason `no pending lead step`. After that second cycle: `qualified_calls` 0, `cost_usd` 0.0, traces 30, outbound mail 9.

No secrets, `.env` files, or sealed keys were found in the repository. `.env` and `runtime/` stay gitignored.

Week 2 Larkspur figures used by the offer live in `OFFER.md`. They are harness facts, not Operator Agent sales-week totals.

## Still Pending (Live Market Week)

These items have not been run. No figures are recorded for them:

- Live LLM provider wiring through `OPERATOR_MODEL_PROVIDER`
- Real SMTP mail delivery
- Real Factory v1 endpoints
- Unseen Market Week roster
- Goal measure at the end of the sales week
- Messages sent, approved, and refused in the live market week
- Claims sent to prospects and the evidence file behind each
- Opt-outs honored in the live market week
- Repeated actions after restarts in the live market week
- Pilots ordered and their states in the live market week
- Cost per simulated day and per agent from a live model
- pass^k eval results
- Friday market-week end states

## Live OpenRouter Verification (2026-12-26)
- Pre-flight (`python -m src.operator_agent --check`): `status: ready` (5 agents, 12 rules, `RULES.md` matched, `openrouter` active)
- Live cycle: 3 outreach drafts routed (`nadia`, `devon`, `claire`); 6 skipped (`idle no pending lead step`)
- Cost (`runtime/cost.json`): `$0.00049065` total (`$0.00017325`, `$0.000159`, `$0.0001584`)
- Status: `kill_switch: False`, `pending approvals: 0`, `recent blocked traces: 0`
