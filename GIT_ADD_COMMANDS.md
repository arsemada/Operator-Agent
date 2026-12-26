# Git Add Commands for Resubmission

## Core Source Files

```bash
# New specialist agent architecture
git add src/operator_agent/specialist_agents.py
git add src/operator_agent/single_agent_baseline.py

# Context logging and measurement
git add src/operator_agent/context_logger.py

# Memory operations
git add src/operator_agent/memory_operations.py

# Cost rollup script
git add scripts/generate_cost_rollup.py
```

## Test Files

```bash
# Architecture comparison tests
git add tests/test_architecture_comparison.py

# Context snapshot tests
git add tests/test_context_snapshots.py

# Memory operation tests
git add tests/test_memory_operations.py

# Restart idempotency tests
git add tests/test_restart_idempotency.py
```

## Documentation

```bash
# Updated architecture documentation
git add ARCHITECTURE_UPDATED.md

# Updated context documentation
git add CONTEXT_UPDATED.md

# Updated claims with full disclosure
git add CLAIMS_UPDATED.md

# Updated results with artifacts
git add RESULTS_UPDATED.md

# Resubmission checklist
git add RESUBMISSION_CHECKLIST.md

# Git commands reference
git add GIT_ADD_COMMANDS.md
```

## Artifacts

```bash
# Architecture artifacts
git add artifacts/architecture_comparison.json
git add artifacts/product_b_demo.json

# Context artifacts
git add artifacts/context_budget_table.json
git add artifacts/context_snapshots_summary.json
git add artifacts/context_snapshots/*.json

# Memory artifacts
git add artifacts/memory_audit_demo.json

# Restart artifacts
git add artifacts/restart_comprehensive.json
git add artifacts/restart_test_approval.json
git add artifacts/restart_test_checkpoint.json
git add artifacts/restart_test_ingest.json
git add artifacts/restart_test_retry.json

# Evaluation artifacts
git add artifacts/evals/full_test_suite_results.log
git add artifacts/evals/cost_rollup.json

# Test run logs
git add artifacts/test_run_new_features.log
```

## All-in-One Command

If you prefer to add all new/modified files at once:

```bash
git add src/operator_agent/specialist_agents.py \
        src/operator_agent/single_agent_baseline.py \
        src/operator_agent/context_logger.py \
        src/operator_agent/memory_operations.py \
        scripts/generate_cost_rollup.py \
        tests/test_architecture_comparison.py \
        tests/test_context_snapshots.py \
        tests/test_memory_operations.py \
        tests/test_restart_idempotency.py \
        ARCHITECTURE_UPDATED.md \
        CONTEXT_UPDATED.md \
        CLAIMS_UPDATED.md \
        RESULTS_UPDATED.md \
        RESUBMISSION_CHECKLIST.md \
        GIT_ADD_COMMANDS.md \
        artifacts/
```

## Suggested Commit Messages

### Option 1: Single Comprehensive Commit

```bash
git commit -m "Resubmission: Multi-specialist architecture with full rubric evidence

- Implemented distinct specialist agents (Lead, Research, Outreach, Conversation, Pilot)
- Added single-agent baseline for comparison
- Demonstrated second product (product-b) without code changes
- Added measured context budgets and snapshot logging
- Implemented memory replace() and forget() operations with audit trail
- Added process restart tests at 4 interruption points (zero duplicates verified)
- 131 tests pass (up from 19)
- Generated cost rollup by day and agent
- Full disclosure of gaps in CLAIMS_UPDATED.md

Artifacts:
- Architecture comparison and product-b demo
- Context budget table and snapshots (pre/post compaction)
- Memory audit demo
- Restart test results (comprehensive)
- Full test suite results (131 passed)
- Cost rollup

Addresses all 6 rubric rows with retained artifacts."
```

### Option 2: Separate Logical Commits

```bash
# Commit 1: Architecture
git commit -m "Architecture: Multi-specialist agents and baseline comparison

- Distinct specialist agent classes with separate configs
- Single-agent baseline for comparison
- Second product demo without code changes
- Artifacts: architecture_comparison.json, product_b_demo.json"

# Commit 2: Context
git commit -m "Context: Measured budgets and snapshot logging

- Context logger with pre/post compaction snapshots
- Measured budgets enforced per agent
- Structured data survival verified
- Artifacts: context_budget_table.json, context_snapshots/*.json"

# Commit 3: Memory
git commit -m "Memory: Replace/forget operations and restart tests

- Memory operations with audit trail (write, read, replace, forget)
- Scoped forget by company/person/namespace
- Process restart tests at 4 interruption points
- Zero duplicate sends/orders/quotes verified
- Artifacts: memory_audit_demo.json, restart_*.json"

# Commit 4: Tests and Documentation
git commit -m "Tests and documentation: 131 tests pass, full disclosure

- 131 tests pass (architecture, context, memory, restart, foundation, market week)
- Cost rollup by day and agent
- Updated documentation (ARCHITECTURE, CONTEXT, CLAIMS, RESULTS)
- Full disclosure of gaps and live Sim Hours not run
- Artifacts: full_test_suite_results.log, cost_rollup.json"
```

## Verification Before Push

```bash
# Check that no secrets are staged
git diff --cached | grep -iE "(token|secret|api[_-]?key|password|authorization|bearer)" || echo "No secrets found"

# Verify .gitignore excludes sensitive files
cat .gitignore | grep -E "^\.env$|^runtime/$"

# Run final test suite
python -m pytest -q

# Verify artifacts exist
ls -la artifacts/architecture_comparison.json
ls -la artifacts/context_budget_table.json
ls -la artifacts/evals/cost_rollup.json
ls -la artifacts/restart_comprehensive.json
```

## Notes

- **Do NOT commit** `.env`, `runtime/`, or any files with API keys/tokens
- **Do commit** all test files, artifacts, and documentation
- **Verify** that all artifact paths in documentation match actual file paths
- **Review** RESUBMISSION_CHECKLIST.md to confirm all rubric rows covered
