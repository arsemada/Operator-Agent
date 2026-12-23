# Operator Agent

This repository is the Operator Agent, not the Week 2 Verified Delivery Harness.

The root is the foundation for Friday market week and Saturday sales week. The earlier prototype stays in [`interim/`](interim/README.md).

The first product is the Week 2 Larkspur Verified Delivery Harness. The add-on is Custom Policy Onboarding and Examiner Audit. The Week 2 harness code stays in the separate `Verified_Delivery_Harness` repository. This repo calls Factory contract v1 (`submit_order`, `order_status`) through a local delivery channel.

## Install

From the repository root:

```powershell
python -m pip install pytest jsonschema
```

## Run the foundation tests

```powershell
python -m pytest tests -v
```

## Run one sandbox cycle

```powershell
python -m src.operator_agent
```

That command reads the root registries and `market/companies.json`, then writes memory, traces, and the cost ledger under `runtime/`.

## Done now

- Root docs: `RULES.md`, `OFFER.md`, `ARCHITECTURE.md`, `CONTEXT.md`, `AUTONOMY.md`, `FAILURES.md`, `RESULTS.md`, `CLAIMS.md`
- Schema-validated registries under `registries/`
- Starter runtime in `src/operator_agent/`
- Starter market of 3 companies in `market/companies.json`
- Foundation tests in `tests/`

## Next

- Friday: connect the agent to the unseen Sim Hours market week.
- Saturday: run the sales week, write traces, memory, and evals, and complete the remaining repository evidence.

Saturday items listed as pending in `RESULTS.md` and `FAILURES.md` have not been run. No sales-week scores are recorded yet.
