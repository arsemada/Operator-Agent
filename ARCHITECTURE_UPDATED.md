# Architecture (Updated for Resubmission)

**Status**: Multi-specialist architecture implemented and verified with baseline comparison.

## Multi-Specialist Architecture

The system uses **distinct specialist agent instances** with separate configurations, context recipes, and tool sets:

### Specialist Agents

| Agent | Role | Tools | Context Recipe | Budget |
|---|---|---|---|---|
| **Lead** | Orchestrator | `route`, `goal` | `goal`, `kill_switch`, `pipeline` | $0.50/day |
| **Research** | Research | `market.read`, `memory.write` | `company`, `public_signals` | $0.50/day |
| **Outreach** | Outreach | `offer.read`, `mail.send` | `prospect`, `live_offer`, `rules` | $0.50/day |
| **Conversation** | Conversation | `mail.read`, `offer.read`, `pipeline.write` | `prospect`, `live_offer`, `untrusted_reply`, `commitments` | $0.50/day |
| **Pilot** | Pilot delivery | `submit_order`, `order_status` | `approval`, `idempotency_key`, `checkpoint` | $0.50/day |

### Key Properties

1. **Distinct specialist instances**: Each agent is a separate class instance with its own config loaded from `registries/agents/*.json`
2. **Role-specific tool sets**: Research cannot send mail; Outreach cannot handle replies; Conversation cannot submit orders
3. **Distinct invocation traces**: Each specialist emits its own trace with `agent_id`, `role`, `action`, `policy_tier`, and `context_snapshot`
4. **Independent context recipes**: Each specialist assembles only the context it needs (measured and enforced)

## Single-Agent Baseline Comparison

For comparison, a **single-agent baseline** was implemented:

- **Single agent** handles all tasks (research, outreach, conversation, pilot delivery)
- **All tools available** (10 tools vs. 2–3 per specialist)
- **Broader context** (13 context items vs. 3–6 per specialist)
- **Single trace stream** (all actions attributed to one `single_baseline` agent)

### Trade-offs

**Multi-specialist advantages:**
- Smaller per-agent context (measured)
- Role-specific tool constraints (enforced)
- Distinct traces per specialist (clear attribution)
- Independent context recipes (separation of concerns)

**Multi-specialist disadvantages:**
- More complex orchestration
- Higher overhead for simple tasks
- Requires routing logic

**Baseline advantages:**
- Simpler architecture
- Single invocation per task
- No routing overhead

**Baseline disadvantages:**
- Larger context per invocation
- All tools available (less constrained)
- Single trace stream (harder to attribute)

**Artifact**: `artifacts/architecture_comparison.json`

## Second Product Demo

**Product B** (`Weekly Change Intelligence Report`) runs end-to-end through the same specialist system **without code changes**:

1. Config-only product entry in registry
2. Specialists load product from state
3. Outreach quotes product-b price ($400)
4. Trace shows correct product version

**Proof**: `artifacts/product_b_demo.json`

## Why These Agents

- **Lead** routes work based on pipeline state
- **Research** writes prospect notes without touching prospects directly
- **Outreach** quotes live offer without handling replies
- **Conversation** handles untrusted inbound text with commitments
- **Pilot** submits orders only after approval

A price quote and a pilot order must not share one unconstrained prompt.

## Persistence

All specialists share a common state file (`runtime/state.json`) with traces, pipeline, approvals, checkpoints, and memory. A restart reloads that file. Pilot checkpoints are written before `submit_order`, so a resume returns the same order.

## Registries

Owner rules, products, and agents live as JSON under `registries/`. `src/registry_validator.py` checks entries against `registries/schemas/` before runtime loads them. A new product, owner rule, or agent is a registry entry, not a code change.
