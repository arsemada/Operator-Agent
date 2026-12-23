# Architecture

Status: foundation is in place at the repository root. Friday market week and Saturday sales week are still pending.

The lead orchestrator wakes specialists from the agent registry.

- Research writes prospect notes into memory.
- Outreach and conversation read the live product registry through context assembly.
- Inbound mail is stored in the mail sandbox and passed to conversation as delimited untrusted data.
- The policy gate decides `act`, `act_and_notify`, `wait_for_approval`, or `never` before a send, discount, free pilot, or order.
- Approvals stay in the approvals queue until the owner decides.
- Pilot delivery writes a checkpoint and idempotency key, then calls the delivery channel.
- Traces record the trigger, agent, context snapshot, policy tier, and reason.
- The kill switch blocks every agent action while engaged.

Factory contract v1 stays behind the delivery channel: `submit_order` and `order_status`.

## Why these agents

One lead agent routes work. Research, outreach, conversation, and pilot delivery stay separate because they read different records and take different policy tiers. A price quote and a pilot order must not share one unconstrained prompt.

## Persistence

The starter runtime writes `runtime/state.json`, traces, and the cost ledger. A restart reloads that file. A pilot checkpoint is written before `submit_order`, so a resume returns the same order.

## Registries

Owner rules, products, and agents live as JSON under `registries/`. `src/registry_validator.py` checks those entries against `registries/schemas/` before the root runtime reads them. A new product, owner rule, or agent is a registry entry, not a prompt rewrite.

## Pending

- Friday: connect this runtime to the unseen Sim Hours market week.
- Saturday: sales-week traces, evals, and the full 30-team market if the week requires it.
