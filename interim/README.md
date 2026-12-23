# Operator Agent interim

A persistent multi-agent desk that sells the Week 2 Larkspur Verified Delivery Harness.

## What it does

- The lead orchestrator routes triggers to research, outreach, conversation, and pilot delivery.
- Every action passes the policy gate: `act`, `act_and_notify`, `wait_for_approval`, or `never`.
- Mail stays in the local sandbox.
- Pilot orders are checkpointed with an idempotency key before `submit_order`.
- Inbound replies are treated as untrusted data.
- The kill switch stops agent actions.

## Run the checks

From the repository root:

```powershell
python -m pytest interim/tests -q
```

## Run one sandbox cycle

```powershell
python -m interim.operator_agent
```

That command uses the registries and market files in this folder and writes memory, traces, and the cost ledger under `interim/runtime/`.
