# Architecture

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
