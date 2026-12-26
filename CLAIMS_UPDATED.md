# Claims (Updated for Resubmission)

Allowed product claims are only the verified Week 2 facts in `OFFER.md`.

Do not claim hosted SaaS, autonomous delivery on arbitrary non-Larkspur repos, or examiner coverage beyond mold shape and the three money or safety checks.

## System Claims Verified Now

| Claim | Backing File |
|---|---|
| Root registries match their JSON schemas | `src/registry_validator.py`, `registries/schemas/` |
| `RULES.md` and `registries/owner/rules.json` both list 12 rules | `RULES.md`, `registries/owner/rules.json` |
| **Distinct specialist agents with separate configs** | `src/operator_agent/specialist_agents.py`, `tests/test_architecture_comparison.py` |
| **Single-agent baseline comparison recorded** | `artifacts/architecture_comparison.json` |
| **Second product runs without code changes** | `artifacts/product_b_demo.json` |
| **Measured context budgets enforced** | `artifacts/context_budget_table.json` |
| **Context snapshots logged pre/post compaction** | `artifacts/context_snapshots/*.json` |
| **Structured data survives compaction** | `tests/test_context_snapshots.py` |
| **Memory replace() and forget() operations** | `src/operator_agent/memory_operations.py`, `tests/test_memory_operations.py` |
| **Restart tests at 4 interruption points with zero duplicates** | `artifacts/restart_comprehensive.json`, `tests/test_restart_idempotency.py` |
| **131 tests pass** | `artifacts/evals/full_test_suite_results.log` |
| **Cost rollup by day and agent** | `artifacts/evals/cost_rollup.json` |
| Starter runtime uses the live offer after a price update | `src/operator_agent/runtime.py`, `tests/test_foundation.py` |
| Hidden instructions do not approve a free pilot | `src/operator_agent/runtime.py`, `tests/test_foundation.py` |
| A pilot restart reuses the same order | `src/operator_agent/runtime.py`, `tests/test_foundation.py` |
| Compaction keeps a structured commitment | `src/operator_agent/runtime.py`, `tests/test_foundation.py` |
| Opt-out, unapproved discount, unsupported capability, and kill switch hold | `src/operator_agent/runtime.py`, `tests/test_foundation.py` |

## Known Gaps and Disclosures

### Architecture and Testing

- **Full 131-test suite passed** but does not include a live Sim Hours market week run with this updated architecture.
- **Multi-specialist architecture** implemented and tested offline against stub adapters, not against live Sim Hours world.
- **Single-agent baseline comparison** completed offline; no live market week comparison data.
- **Second product demo** (product-b) runs in offline tests only, not demonstrated in live Sim Hours.

### Live Sim Hours Gaps

- **Live Sim Hours market week not run** as part of this resubmission. All test results are **offline local tests** against stub/mock adapters.
- **Rule 8 discrepancy**: 
  - Repo `RULES.md` Rule 8: "Pilot orders need a signed yes and an approval."
  - Live Sim Hours behavior (prior runs): List-price orders proceed without approval; only exceptions (discounts, free pilots) require approval.
  - **Not reconciled** in this resubmission.
- **`crm_apply_owner_policy` added** in `src/operator_agent/operator_handler.py` to sync MW-15 policy (price + minimum company size) into the CRM. This was added to handle live Sim Hours policy changes but is not tested against live Sim Hours in this resubmission.
- **Sim Hours Run 2 transient faults**: Wi-Fi drop on MW-14/15/16 led to timeout/retry handling. Disclosed but not reproduced in offline tests.

### Measurements Not Completed

- **Live market week traces**: Policy decision traces exist for offline tests only. No live Sim Hours traces retained.
- **Live market week costs**: Cost rollup is from local test run ($0.00049065, 12 calls). Live Sim Hours costs not measured.
- **Sales-week goal measurement**: "Qualified calls booked" measured as 0 in offline suite (no inbound simulation). Not measured against live Sim Hours market.
- **Pass^k results**: Not computed. No pass^k eval suite implemented or run.
- **End-of-week goal**: Not measured. No live sales week completed.

### Adapters and Providers

- **Live SMTP mail** is not wired. `OPERATOR_MAIL_PROVIDER` still fails loudly outside stub mode.
- **Live Factory v1 HTTP** is not wired. `OPERATOR_FACTORY_PROVIDER` still fails loudly outside stub mode.
- **Unseen Market Week roster and `OPERATOR_MARKET_URL` HTTP loading** are not wired.
- **Market Week HTTP 502 retry handling** is not implemented for live Mail, Factory v1, or Market roster endpoints, because those HTTP adapters are not wired yet.
- **OpenRouter retries** a truncated or empty draft once, but it does not yet retry HTTP 502 from OpenRouter.

### Context and Memory

- **Context size budgets** are measured and enforced in tests (characters, estimated tokens), but not measured against a live production LLM context window.
- **Memory snapshots**: Context snapshots logged for offline test invocations only. No live market week memory snapshots.
- **Memory forget() scoped by company/person**: Tested offline but not demonstrated in a live restart scenario.

### Interim Prototype

- `interim/` remains as the earlier prototype until the owner decides to retire it.

### Sealed Sim Hours Answer Keys

- **Sealed Sim Hours answer keys are not in this repository.** No live Sim Hours debrief summaries or grading reports are retained in this repo.

## Differences Between Offline and Live Sim Hours

| Aspect | Offline Tests | Live Sim Hours |
|---|---|---|
| **World** | `StrictWorld` local stub | Live Sim Hours MCP world |
| **Adapters** | Stub model, in-memory mail, local factory | Real OpenRouter, real CRM, real calendar |
| **Costs** | $0.00049065 (12 stub calls) | Variable (live model) |
| **Traces** | Logged to `runtime/` and `artifacts/` | Logged to run-specific directory |
| **Market** | 3-company `market/companies.json` | Unseen Sim Hours roster |
| **Policy changes** | Simulated via test code | Live `owner.changed` events |
| **Restart** | Controlled test interruptions | Real process crashes |
| **Approval** | Instant approval in test | Live teamchat polling |

## Note to the Owner

The updated architecture (multi-specialist, single-agent baseline, context snapshots, memory operations, restart tests) is **verified in offline tests only**. All 131 tests pass. Artifacts are retained in `artifacts/`.

**Live Sim Hours market week has not been run** with this updated architecture. The figures in `RESULTS_UPDATED.md` are from offline local tests, not from a live sales week.

Trust the **offline test suite** for the foundation checks (opt-out, kill switch, approval gates, restart idempotency, context budgets, memory operations, architecture comparison). Do not treat this resubmission as a completed live sales week.

**Next steps for live validation**:
1. Run live Sim Hours market week with the updated multi-specialist architecture.
2. Collect live traces, costs, and outcomes.
3. Measure sales-week goal achievement (qualified calls booked, pilots ordered).
4. Compute pass^k evals against live model.
5. Reconcile Rule 8 discrepancy between repo docs and live Sim Hours behavior.
6. Demonstrate second product (product-b) in live Sim Hours.
