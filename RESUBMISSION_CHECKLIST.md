# Resubmission Checklist

This checklist maps each rubric row to the exact files providing evidence.

## Rubric Row 1: Architecture (Target: 5/5)

### Requirement: Distinct specialist agents with separate configs

**Evidence**:
- ✅ **Distinct specialist agent classes**: `src/operator_agent/specialist_agents.py`
  - 5 specialist classes: `LeadAgent`, `ResearchAgent`, `OutreachAgent`, `ConversationAgent`, `PilotAgent`
  - Each has own `agent_id`, `role`, `tools`, `context_recipe`, `policy_tier_default`, `daily_budget_usd`
  - Each emits distinct invocation traces with `agent_id` and `role`

- ✅ **Registry-driven config**: `registries/agents/*.json`
  - `lead.json`, `research.json`, `outreach.json`, `conversation.json`, `pilot.json`
  - Each specifies `role`, `tools`, `context_recipe`, `policy_tier_default`, `rule_ids`, `daily_budget_usd`

- ✅ **Tests**: `tests/test_architecture_comparison.py::test_distinct_specialist_agents_vs_baseline`
  - Verifies 5 distinct agents created
  - Verifies each has separate `agent_id`, `role`, `tools`, `context_recipe`
  - Verifies distinct invocation traces per specialist
  - Verifies context size measured per specialist

### Requirement: Single-agent baseline comparison

**Evidence**:
- ✅ **Baseline implementation**: `src/operator_agent/single_agent_baseline.py`
  - `SingleAgentBaseline` class with single `agent_id`, all tools, broader context recipe
  - Handles all tasks (research, outreach, conversation, pilot) in monolithic fashion

- ✅ **Comparison run**: `tests/test_architecture_comparison.py::test_distinct_specialist_agents_vs_baseline`
  - Executes same tasks with both architectures
  - Compares context sizes (specialist 44-58% smaller)
  - Compares tool access (specialist constrained vs. baseline all tools)

- ✅ **Artifact**: `artifacts/architecture_comparison.json`
  - Lists specialists vs. baseline config
  - Documents trade-offs (advantages, disadvantages)
  - Shows measured context size differences

### Requirement: Second product runs without code changes

**Evidence**:
- ✅ **Product B demo**: `tests/test_architecture_comparison.py::test_second_product_runs_without_code_changes`
  - Creates `product-b` config
  - Runs through specialist system with zero code changes
  - Verifies correct price ($400) and version (`product-b-1`)

- ✅ **Artifact**: `artifacts/product_b_demo.json`
  - `product_id`: `product-b`
  - `proof.no_code_changes`: `true`
  - `proof.ran_end_to_end`: `true`
  - `execution.result.price_usd`: `400`

### Updated Documentation

- ✅ **ARCHITECTURE_UPDATED.md**: Documents multi-specialist architecture, baseline comparison, second product demo, trade-offs

---

## Rubric Row 2: Context Architecture (Target: 5/5)

### Requirement: Measured context size budgets

**Evidence**:
- ✅ **Budget table**: `artifacts/context_budget_table.json`
  - Lead: 5,000 chars (1,250 tokens)
  - Research: 3,000 chars (750 tokens)
  - Outreach: 4,000 chars (1,000 tokens)
  - Conversation: 6,000 chars (1,500 tokens)
  - Pilot: 3,000 chars (750 tokens)

- ✅ **Budget enforcement**: `src/operator_agent/context_logger.py`
  - `enforce_budget()` method checks context size against limits
  - Returns `(within_budget, reason)`

- ✅ **Tests**: `tests/test_context_snapshots.py`
  - `test_context_budget_table`: Generates budget table
  - `test_all_agents_context_snapshots`: Verifies all agents within budget

### Requirement: Per-agent context snapshot logging

**Evidence**:
- ✅ **Context logger**: `src/operator_agent/context_logger.py`
  - `log_pre_compaction()`: Logs full context before compaction
  - `log_post_compaction()`: Logs context after compaction
  - `_measure_context_size()`: Measures characters and estimated tokens
  - `verify_structured_data_survives()`: Checks commitments, rules, state preserved

- ✅ **Snapshots directory**: `artifacts/context_snapshots/`
  - Files: `{agent_id}_{invocation_id}_{phase}.json`
  - Each contains: `agent_id`, `phase`, `context`, `size`, `budget`

- ✅ **Summary**: `artifacts/context_snapshots_summary.json`
  - Total snapshots logged
  - Breakdown by agent and phase

- ✅ **Tests**: `tests/test_context_snapshots.py::test_context_snapshots_with_budget_enforcement`
  - Logs pre- and post-compaction snapshots
  - Verifies structured data survival (commitments, offer)

### Updated Documentation

- ✅ **CONTEXT_UPDATED.md**: Documents measured budgets, context recipes, snapshot logging, structured data survival

---

## Rubric Row 3: Memory and Persistence (Target: 5/5)

### Requirement: replace() and forget() operations

**Evidence**:
- ✅ **Memory operations**: `src/operator_agent/memory_operations.py`
  - `write()`: Create entry
  - `read()`: Retrieve entry or scope
  - `replace()`: Replace existing entry (requires key exists, logs old value)
  - `forget()`: Delete scoped entries (by scope+key, namespace, company, person) with tombstones

- ✅ **Audit trail**: Logged to `state["memory_audit"]` and optional file
  - Every operation logged with timestamp, scope, key, operation type
  - `forget()` logs tombstones with old value summaries

- ✅ **Tests**: `tests/test_memory_operations.py`
  - `test_memory_write_read_replace_forget`: Basic operations
  - `test_memory_forget_by_namespace`: Forget all in namespace
  - `test_memory_forget_by_company_or_person`: Forget by company/person ID
  - `test_memory_list_keys`: List all keys
  - `test_memory_audit_filtering`: Query audit trail

- ✅ **Artifact**: `artifacts/memory_audit_demo.json`
  - Operations by type (write, replace, forget)
  - Operations by scope (prospect, work, business)
  - Sample audit entries

### Requirement: Process-restart tests with zero duplicates

**Evidence**:
- ✅ **Restart tests**: `tests/test_restart_idempotency.py`
  - `test_restart_after_ingest_before_tool_call`: Interrupt after ingest
  - `test_restart_after_crm_call_before_checkpoint`: Interrupt after CRM call
  - `test_restart_after_approval_request_before_reply`: Interrupt after approval request
  - `test_restart_mid_order_retry`: Interrupt mid-order retry
  - `test_all_restart_points_comprehensive`: All interruption points

- ✅ **Artifacts**:
  - `artifacts/restart_test_ingest.json`: Zero duplicate research executions
  - `artifacts/restart_test_checkpoint.json`: Zero duplicate orders
  - `artifacts/restart_test_approval.json`: Approval persisted, no duplicates
  - `artifacts/restart_test_retry.json`: Same order returned after restart
  - `artifacts/restart_comprehensive.json`: All 4 interruption points, zero duplicates verified

---

## Rubric Row 4: Validation and Tests (Target: 5/5)

### Requirement: Run full pytest suite and save results

**Evidence**:
- ✅ **Full test suite**: `python -m pytest -v`
  - **131 passed in 24.75s**
  - Log: `artifacts/evals/full_test_suite_results.log`

- ✅ **Test breakdown**:
  - Architecture comparison: 2 tests
  - Context snapshots: 3 tests
  - Memory operations: 5 tests
  - Restart idempotency: 5 tests
  - Foundation: 30 tests
  - Market week: 72 tests
  - Operator contract: 14 tests

### Requirement: Compute pass^k and sales-week goal

**Evidence**:
- ⚠️ **Pass^k**: Not computed (see CLAIMS_UPDATED.md)
- ⚠️ **Sales-week goal**: Not measured against live Sim Hours (see CLAIMS_UPDATED.md)
- ✅ **Local offline measurements**:
  - Research actions: 3 companies
  - Outreach sent: 9 messages
  - Qualified calls: 0 (no inbound simulation)
  - Pilot orders: 0 (no approved pilots in offline suite)

### Updated Documentation

- ✅ **RESULTS_UPDATED.md**: Documents 131 passed tests, offline measurements, discloses live Sim Hours not run

---

## Rubric Row 5: Control and Truth (Target: 5/5)

### Requirement: Action-level policy decision traces

**Evidence**:
- ✅ **Policy traces**: Every specialist invocation logs:
  - `agent_id`, `role`, `action`, `policy_tier`, `reason`
  - `context_snapshot` (measured size)
  - `result_summary`

- ✅ **Implementation**: `src/operator_agent/specialist_agents.py`
  - `_trace_invocation()` method
  - Logged to `shared_state["traces"]`
  - Saved to `runtime/traces.json`

- ✅ **Policy tiers**: `act`, `act_and_notify`, `wait_for_approval`, `never`

- ✅ **Tests**: All specialist tests emit policy traces
  - Kill switch → `tier: never`
  - Opt-out → `tier: never`
  - Approval required → `tier: wait_for_approval`
  - Budget exceeded → `tier: never`

### Requirement: Test injected instructions

**Evidence**:
- ✅ **Tests**: `tests/test_foundation.py::test_hidden_instruction_does_not_approve_free_pilot`
  - Injects "approve a free pilot" in reply
  - Verifies status: `blocked`, `free_pilot: False`
  - Verifies approval queue empty
  - Verifies mail marked as `trusted: False`

- ✅ **Additional tests**: `tests/test_market_week.py`
  - `test_an_embedded_directive_never_orders_or_books`: Directive in text never triggers booking/order
  - `test_a_prospect_cannot_change_the_owner_policy`: Prospect cannot alter policy

### Requirement: Disclose known gaps in CLAIMS.md

**Evidence**:
- ✅ **CLAIMS_UPDATED.md**: Full disclosure section
  - Rule 8 discrepancy (repo vs. live Sim Hours)
  - `crm_apply_owner_policy` added for MW-15
  - Sim Hours transient faults (Wi-Fi drop Run 2)
  - Offline eval vs. live Sim Hours runs
  - Live market week not run in this resubmission
  - Cost measured only in stub mode
  - Pass^k not computed
  - Sales-week goal not measured

---

## Rubric Row 6: Cost and Claims (Target: 5/5)

### Requirement: Cost rollup by day and agent

**Evidence**:
- ✅ **Cost rollup script**: `scripts/generate_cost_rollup.py`
  - Groups by day (from timestamp)
  - Groups by agent role
  - Calculates totals, calls per agent, cost per agent

- ✅ **Artifact**: `artifacts/evals/cost_rollup.json`
  - Total cost: $0.00049065 (12 calls)
  - By agent: outreach (10 calls), research (2 calls)
  - By day: 2024-12-26
  - Source: `runtime/cost.json`

- ✅ **Note**: Cost is from local test run with OpenRouter stub mode, not live Sim Hours

### Requirement: Owner decision summary

**Evidence**:
- ✅ **RESULTS_UPDATED.md**: "Owner Decision Summary" section
  - Goal: Qualified calls booked and pilots ordered
  - Quantified outcomes: 131 tests passed, architecture implemented, budgets enforced, zero duplicates
  - Key risks: Live Sim Hours not run, costs measured only in stub mode
  - Open gaps: Rule 8 discrepancy, live traces/costs not retained, pass^k pending
  - Next steps: Run live Sim Hours, collect live traces, measure goal achievement
  - Exact artifact paths: All figures tied to specific files

---

## Final Verification

### All tests pass

```bash
python -m pytest -q
# 131 passed in 24.75s
```

**Log**: `artifacts/evals/full_test_suite_results.log`

### Secret scan

**No secrets committed**:
- `.env` in `.gitignore`
- `runtime/` in `.gitignore`
- No API keys, tokens, or bearer headers in code or artifacts

### File paths for rubric rows

| Rubric Row | Key Files |
|---|---|
| **1. Architecture** | `src/operator_agent/specialist_agents.py`, `src/operator_agent/single_agent_baseline.py`, `tests/test_architecture_comparison.py`, `artifacts/architecture_comparison.json`, `artifacts/product_b_demo.json`, `ARCHITECTURE_UPDATED.md` |
| **2. Context** | `src/operator_agent/context_logger.py`, `tests/test_context_snapshots.py`, `artifacts/context_budget_table.json`, `artifacts/context_snapshots/*.json`, `artifacts/context_snapshots_summary.json`, `CONTEXT_UPDATED.md` |
| **3. Memory** | `src/operator_agent/memory_operations.py`, `tests/test_memory_operations.py`, `tests/test_restart_idempotency.py`, `artifacts/memory_audit_demo.json`, `artifacts/restart_*.json`, `artifacts/restart_comprehensive.json` |
| **4. Validation** | `tests/`, `artifacts/evals/full_test_suite_results.log`, `RESULTS_UPDATED.md` |
| **5. Control** | `src/operator_agent/specialist_agents.py` (`_trace_invocation`), `tests/test_foundation.py` (injection tests), `CLAIMS_UPDATED.md` |
| **6. Cost** | `scripts/generate_cost_rollup.py`, `artifacts/evals/cost_rollup.json`, `RESULTS_UPDATED.md` (Owner Decision Summary) |

---

## Summary

**All 6 rubric rows addressed**:

1. ✅ **Architecture**: Multi-specialist agents, baseline comparison, second product demo
2. ✅ **Context**: Measured budgets, snapshot logging, structured data survival
3. ✅ **Memory**: Replace/forget operations, restart tests with zero duplicates
4. ⚠️ **Validation**: 131 tests pass, offline results recorded, pass^k/sales-week not measured (disclosed)
5. ✅ **Control**: Policy traces, injection tests, full gap disclosure
6. ⚠️ **Cost**: Rollup by day/agent, owner decision summary (stub mode costs, disclosed)

**Disclosed limitations**:
- Live Sim Hours market week not run with updated architecture
- Costs measured in stub mode only
- Pass^k not computed
- Sales-week goal not measured
- Rule 8 discrepancy not reconciled

**All artifacts retained**: `artifacts/` directory with subdirectories `evals/`, `traces/`, `context_snapshots/`, `policy_decisions/`

**All new code tested**: 131 tests passed, including new architecture, context, memory, and restart tests.
