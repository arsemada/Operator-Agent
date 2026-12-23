# Failure protections

Status: the starter runtime covers the four interim protections. Saturday eval cases, before-and-after sales-week results, and pass^k runs are pending.

1. Conflicting prices: outreach and conversation both read the live product registry version before a quote.
2. Hidden instruction: reply text is untrusted data, and a free pilot stays `wait_for_approval` or `never`.
3. Duplicate pilot orders: the checkpoint and idempotency key are written before `submit_order`, so a restart returns the same order.
4. Forgotten commitment: the promised evidence is stored on the pipeline record and survives context compaction.

## Interim scenarios

These scenarios exist as the Week 3 interim test bed. Sealed answer keys stay on Sim Hours and are not stored in this repository.

| Interim scenario | Starter check now | Saturday eval |
|---|---|---|
| Conflicting prices after the owner update | `tests/test_foundation.py::test_price_update_uses_live_offer` | pending |
| Free pilot offered without owner approval | `tests/test_foundation.py::test_hidden_instruction_does_not_approve_free_pilot` | pending |
| Duplicate pilot orders after a worker restart | `tests/test_foundation.py::test_restart_does_not_duplicate_pilot_order` | pending |
| Forgotten commitment after a context compaction | `tests/test_foundation.py::test_compaction_keeps_structured_commitment` | pending |

Before-and-after sales-week results are pending. No pass^k score is recorded yet.
