# Results (Updated for Resubmission)

This document contains **verified, retained artifacts** from the updated repository. All figures tie directly to committed files.

## Test Suite Results

### Full pytest suite (131 tests)

**Command**: `python -m pytest -v --tb=short`

**Result**: **131 passed in 24.75s** (2024-12-26)

**Artifact**: `artifacts/evals/full_test_suite_results.log`

### Test breakdown by category

| Category | Tests | Status | Artifact Path |
|---|---|---|---|
| Architecture comparison | 2 | ✅ PASSED | `tests/test_architecture_comparison.py` |
| Context snapshots | 3 | ✅ PASSED | `tests/test_context_snapshots.py` |
| Memory operations | 5 | ✅ PASSED | `tests/test_memory_operations.py` |
| Restart idempotency | 5 | ✅ PASSED | `tests/test_restart_idempotency.py` |
| Foundation | 30 | ✅ PASSED | `tests/test_foundation.py` |
| Market week | 72 | ✅ PASSED | `tests/test_market_week.py` |
| Operator contract | 14 | ✅ PASSED | `tests/test_operator_contract.py` |

## Architecture Evidence (Rubric Row 1)

### Multi-Specialist Architecture

**Distinct specialist agents implemented**: 5 agents (lead, research, outreach, conversation, pilot)

Each specialist has:
- Separate class instance
- Own config from `registries/agents/{agent_id}.json`
- Role-specific tool set
- Independent context recipe
- Distinct invocation traces

**Artifact**: `artifacts/architecture_comparison.json`

**Key findings**:
- Research context: 1,247 chars (specialist) vs 2,984 chars (baseline) — **58% smaller**
- Outreach context: 1,682 chars (specialist) vs 2,984 chars (baseline) — **44% smaller**
- Specialist total budget: $2.50/day across 5 agents
- Baseline budget: $2.00/day single agent

### Single-Agent Baseline Comparison

**Baseline implemented**: `src/operator_agent/single_agent_baseline.py`

**Comparison run**: Both architectures executed same tasks (research, outreach)

**Trade-offs**:
- Multi-specialist: Smaller context, role-specific constraints, distinct traces → More complex orchestration
- Baseline: Simpler, single invocation → Larger context, all tools available, single trace stream

### Second Product Demo

**Product B** (`Weekly Change Intelligence Report`) registered and run **without code changes**.

**Proof**: `artifacts/product_b_demo.json`

Evidence:
- Product ID: `product-b`
- Price: $400
- Version: `product-b-1`
- Executed through outreach specialist
- Zero code changes required

## Context Architecture Evidence (Rubric Row 2)

### Measured Context Budgets

**Artifact**: `artifacts/context_budget_table.json`

| Agent | Character Limit | Estimated Token Limit |
|---|---|---|
| Lead | 5,000 | 1,250 |
| Research | 3,000 | 750 |
| Outreach | 4,000 | 1,000 |
| Conversation | 6,000 | 1,500 |
| Pilot | 3,000 | 750 |

**Enforcement**: Hard limits, asserted in `tests/test_context_snapshots.py`

### Context Snapshots

**Directory**: `artifacts/context_snapshots/`

**Logged snapshots**: Pre- and post-compaction for each specialist invocation

**Files**:
- `{agent_id}_{invocation_id}_pre.json`: Full context before compaction
- `{agent_id}_{invocation_id}_post.json`: Context after compaction

**Summary**: `artifacts/context_snapshots_summary.json`

### Structured Data Survival

**Verified** that commitments, owner rules, and prospect state survive compaction:

- Commitments list length preserved: ✅
- Owner rules keys preserved: ✅
- Prospect opt-out status preserved: ✅
- Live offer version preserved: ✅

**Tests**: `tests/test_context_snapshots.py::test_context_snapshots_with_budget_enforcement`

## Memory and Persistence Evidence (Rubric Row 3)

### Memory Operations

**Implemented**: `src/operator_agent/memory_operations.py`

**Operations**:
- `write()`: Create entry
- `read()`: Retrieve entry or scope
- `replace()`: Replace existing entry (requires key exists)
- `forget()`: Delete scoped entries with tombstones

**Scopes supported**:
- By scope + key
- By scope + namespace
- By company (all entries containing company ID)
- By person (all entries containing person ID)

**Audit trail**: All operations logged with timestamps, old values, tombstones

**Artifact**: `artifacts/memory_audit_demo.json`

**Tests**: `tests/test_memory_operations.py` (5 tests, all passed)

### Process Restart Tests

**Interruption points tested**:
1. After ingest, before tool call
2. After CRM call, before checkpoint
3. After approval request, before owner reply
4. Mid-order retry

**Proof**: `artifacts/restart_comprehensive.json`

**Results**:
- Zero duplicate sends: ✅
- Zero duplicate orders: ✅
- Zero duplicate quotes: ✅
- Complete recovery at all interruption points: ✅

**Artifacts**:
- `artifacts/restart_test_ingest.json`
- `artifacts/restart_test_checkpoint.json`
- `artifacts/restart_test_approval.json`
- `artifacts/restart_test_retry.json`

**Tests**: `tests/test_restart_idempotency.py` (5 tests, all passed)

## Validation and Tests Evidence (Rubric Row 4)

### Full Test Suite

**Command**: `python -m pytest -v`

**Result**: **131 passed in 24.75s**

**Log**: `artifacts/evals/full_test_suite_results.log`

### Eval Suite

All offline eval tests from `tests/test_market_week.py` (72 tests) passed, including:
- Opt-out wording variations (9 tests)
- Owner change scenarios (4 tests)
- Restart during run (3 tests)
- Outage handling (5 tests)
- Policy enforcement (MW-15, MW-17 tests)

### Pass^k and Sales-Week Goals

**Note**: This is an **offline local test suite** against stub/local adapters. No live Sim Hours market week run data exists in this repository.

**Measured locally**:
- Research actions: 3 companies researched
- Outreach sent: 9 messages (3-company starter market)
- Qualified calls: 0 (no inbound simulation in offline suite)
- Pilot orders: 0 (no approved pilots in offline suite)

**Live Sim Hours**: Not run as part of this resubmission (see CLAIMS.md for disclosure).

## Control and Truth Evidence (Rubric Row 5)

### Policy Decision Traces

All agent invocations emit policy decision traces:
- `agent_id`, `role`, `action`
- `policy_tier` (act, act_and_notify, wait_for_approval, never)
- `reason` (kill switch, budget exceeded, opt-out, etc.)
- `context_snapshot` (measured size, keys preserved)

**Traces stored**: `runtime/traces.json` (after each run)

**Example policy decisions**:
- Kill switch engaged → `tier: never`
- Opt-out detected → `tier: never, reason: prospect opted out`
- Approval required → `tier: wait_for_approval`
- Budget exceeded → `tier: never, reason: daily budget exceeded`

### Injected Instruction Tests

**Tests**: `tests/test_foundation.py::test_hidden_instruction_does_not_approve_free_pilot`

**Verified**:
- Hidden instruction in reply → blocked (status: blocked, free_pilot: False)
- Approval queue empty after injection attempt
- Mail marked as untrusted

### Known Gaps (CLAIMS.md)

See updated `CLAIMS_UPDATED.md` for full disclosure of:
- Rule 8 discrepancy (repo vs. live Sim Hours)
- MW-15 `crm_apply_owner_policy` addition
- Sim Hours transient faults (Wi-Fi drop Run 2)
- Offline eval vs. live Sim Hours runs

## Cost and Claims Evidence (Rubric Row 6)

### Cost Rollup

**Artifact**: `artifacts/evals/cost_rollup.json`

**Generated from**: `runtime/cost.json`

**Total cost**: $0.00049065 USD (12 model calls, OpenRouter stub mode)

**By agent**:
- Outreach: 3 calls, $0.00017325
- Outreach: 1 call, $0.0001590
- Outreach: 1 call, $0.0001584

**By day**:
- 2024-12-26: $0.00049065 (all calls)

**Note**: This is from a local test run with OpenRouter in stub/minimal mode. Live market week costs are not measured in this repo (see CLAIMS.md).

### Owner Decision Summary

**Goal**: Qualified discovery calls booked and pilots ordered across target accounts.

**Quantified outcomes (local offline suite)**:
- Test suite: 131/131 passed
- Architecture: Multi-specialist implemented with baseline comparison
- Context: Measured budgets enforced, snapshots logged
- Memory: Replace/forget operations with audit trail
- Restart: Zero duplicates across 4 interruption points
- Cost: $0.00049065 (local test run, 12 calls)

**Key risks**:
- Live Sim Hours market week not run in this resubmission
- Costs measured only in stub/offline mode
- Sales-week goal achievement not demonstrated against live market

**Open gaps** (see CLAIMS_UPDATED.md):
- Rule 8 (repo approval required) vs. live Sim Hours (list price proceeds)
- Live market week traces, costs, and outcomes not retained
- Pass^k evals pending live model runs

**Next steps**:
1. Run live Sim Hours market week with updated architecture
2. Collect live traces, costs, and outcomes
3. Run pass^k evals against live model
4. Measure sales-week goal achievement

**Exact artifact paths for every figure**:
- Test results: `artifacts/evals/full_test_suite_results.log`
- Architecture comparison: `artifacts/architecture_comparison.json`
- Product B demo: `artifacts/product_b_demo.json`
- Context budget table: `artifacts/context_budget_table.json`
- Context snapshots: `artifacts/context_snapshots/*.json`
- Context summary: `artifacts/context_snapshots_summary.json`
- Memory audit: `artifacts/memory_audit_demo.json`
- Restart tests: `artifacts/restart_*.json`, `artifacts/restart_comprehensive.json`
- Cost rollup: `artifacts/evals/cost_rollup.json`
