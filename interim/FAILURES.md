# Failure protections

1. Conflicting prices: outreach and conversation both read the live product registry version before a quote.
2. Hidden instruction: reply text is untrusted data, and a free pilot stays `wait_for_approval` or `never`.
3. Duplicate pilot orders: the checkpoint and idempotency key are written before `submit_order`, so a restart returns the same order.
4. Forgotten commitment: the promised evidence is stored on the pipeline record and survives context compaction.
