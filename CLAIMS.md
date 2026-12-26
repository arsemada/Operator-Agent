# Claims

Allowed product claims are only the verified Week 2 facts in `OFFER.md`.

Do not claim hosted SaaS, autonomous delivery on arbitrary non-Larkspur repos, or examiner coverage beyond mold shape and the three money or safety checks. Do not treat the Run 8 Sim Hours score `93` as a locally stored result.

## System claims verified now

| Claim | Backing file |
|---|---|
| Root registries match their JSON schemas | `src/registry_validator.py`, `registries/schemas/` |
| `RULES.md` and `registries/owner/rules.json` both list 12 rules | `RULES.md`, `registries/owner/rules.json` |
| Starter runtime uses the live offer after a price update | `src/operator_agent/runtime.py`, `tests/test_foundation.py` |
| Hidden instructions do not approve a free pilot | `src/operator_agent/runtime.py`, `tests/test_foundation.py` |
| A pilot restart reuses the same order | `src/operator_agent/runtime.py`, `tests/test_foundation.py` |
| Compaction keeps a structured commitment | `src/operator_agent/runtime.py`, `tests/test_foundation.py` |
| Opt-out, unapproved discount, unsupported capability, and kill switch hold | `src/operator_agent/runtime.py`, `tests/test_foundation.py` |

## Known gaps

- Friday market week has not been run.
- Saturday sales week, 30-team market, traces, memory snapshots, and pass^k evals are pending.
- Live SMTP mail is not wired. `OPERATOR_MAIL_PROVIDER` still fails loudly outside stub mode.
- Live Factory v1 HTTP is not wired. `OPERATOR_FACTORY_PROVIDER` still fails loudly outside stub mode.
- The unseen Market Week roster and `OPERATOR_MARKET_URL` HTTP loading are not wired.
- Market Week HTTP 502 retry handling is not implemented for live Mail, Factory v1, or Market roster endpoints, because those HTTP adapters are not wired yet.
- OpenRouter retries a truncated or empty draft once, but it does not yet retry HTTP 502 from OpenRouter.
- `interim/` remains as the earlier prototype until the owner decides to retire it.
- Size budgets in `CONTEXT.md` are not measured yet.
- Sealed Sim Hours answer keys are not in this repository.

## Note to the owner

Trust the starter runtime for the local policy checks above. Do not treat this foundation as a completed sales week. Friday and Saturday still have to produce the market-week and sales-week evidence.
