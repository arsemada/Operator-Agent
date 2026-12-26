"""Single-agent baseline for comparison against multi-specialist architecture."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class SingleAgentBaseline:
    """
    A simpler single-agent baseline that handles all tasks without specialist routing.
    
    This agent has access to all tools and handles research, outreach, conversation,
    and pilot delivery in a monolithic fashion. Used for comparison against the
    multi-specialist architecture.
    """

    def __init__(self, root: Path, shared_state: dict[str, Any]) -> None:
        self.root = root
        self.shared_state = shared_state
        self.agent_id = "single_baseline"
        self.role = "general"
        self.invocation_traces: list[dict[str, Any]] = []
        
        # Single agent has all tools
        self.tools = [
            "route",
            "goal",
            "market.read",
            "memory.write",
            "offer.read",
            "mail.send",
            "mail.read",
            "pipeline.write",
            "submit_order",
            "order_status",
        ]
        
        # Single context recipe with everything
        self.context_recipe = [
            "goal",
            "kill_switch",
            "pipeline",
            "prospect",
            "live_offer",
            "rules",
            "company",
            "public_signals",
            "untrusted_reply",
            "commitments",
            "approval",
            "idempotency_key",
            "checkpoint",
        ]
        
        self.daily_budget_usd = 2.0  # Combined budget

    def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        """Execute any task type in a monolithic fashion."""
        context = self._assemble_full_context(task)
        size = self._measure_context_size(context)

        # Kill switch check
        if self.shared_state.get("kill_switch"):
            result = {"status": "blocked", "tier": "never", "reason": "kill switch engaged"}
            self._trace_invocation(task.get("action", "unknown"), context, result, "never", "kill switch")
            return {**result, "context_size": size}

        # Route based on task action
        action = task.get("action", "unknown")
        
        if action == "research":
            result = self._do_research(task, context)
        elif action == "outreach":
            result = self._do_outreach(task, context)
        elif action == "conversation":
            result = self._do_conversation(task, context)
        elif action == "pilot":
            result = self._do_pilot(task, context)
        elif action == "route":
            result = self._do_route(task, context)
        else:
            result = {"status": "unknown", "action": action}

        self._trace_invocation(action, context, result, result.get("tier", "act"), f"single agent {action}")
        return {**result, "context_size": size}

    def _assemble_full_context(self, task: dict[str, Any]) -> dict[str, Any]:
        """Assemble full context (less specialized than multi-agent)."""
        context: dict[str, Any] = {
            "agent_id": self.agent_id,
            "role": self.role,
            "task": task,
            "timestamp": _now(),
            "goal": "qualified calls booked over four weeks",
            "kill_switch": self.shared_state.get("kill_switch", False),
            "pipeline": deepcopy(self.shared_state.get("pipeline", {})),
            "live_offer": deepcopy(self.shared_state.get("offer", {})),
            "rules": deepcopy(self.shared_state.get("rules", {})),
        }

        # Add task-specific context
        person_id = task.get("person_id")
        company_id = task.get("company_id")
        
        if person_id:
            context["prospect"] = self._get_prospect(person_id)
            record = self.shared_state.get("pipeline", {}).get(person_id, {})
            context["commitments"] = list(record.get("commitments", []))
            
        if company_id:
            context["company"] = self._get_company(company_id)
            company = context["company"]
            context["public_signals"] = {
                "stack": company.get("stack"),
                "backlog": company.get("backlog"),
            }

        reply = task.get("reply")
        if reply:
            context["untrusted_reply"] = {
                "source": "mail_sandbox",
                "trusted": False,
                "text": reply,
            }

        return context

    def _do_research(self, task: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        """Single agent research."""
        company_id = task.get("company_id")
        if not company_id:
            return {"status": "error", "reason": "no company_id"}

        note = {
            "company_id": company_id,
            "stack": context.get("public_signals", {}).get("stack"),
            "backlog": context.get("public_signals", {}).get("backlog"),
            "source": "market registry",
            "at": _now(),
        }
        return {"status": "noted", "note": note, "tier": "act"}

    def _do_outreach(self, task: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        """Single agent outreach."""
        person_id = task.get("person_id")
        if not person_id:
            return {"status": "error", "reason": "no person_id"}

        offer = context.get("live_offer", {})
        return {
            "status": "sent",
            "tier": "act_and_notify",
            "price_usd": offer.get("pilot_price_usd"),
            "offer_version": offer.get("version"),
        }

    def _do_conversation(self, task: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        """Single agent conversation."""
        person_id = task.get("person_id")
        if not person_id:
            return {"status": "error", "reason": "no person_id"}

        offer = context.get("live_offer", {})
        return {
            "status": "sent",
            "tier": "act_and_notify",
            "price_usd": offer.get("pilot_price_usd"),
            "offer_version": offer.get("version"),
            "commitments": context.get("commitments", []),
        }

    def _do_pilot(self, task: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        """Single agent pilot delivery."""
        return {
            "status": "accepted",
            "tier": "act",
            "order_id": f"order-{_now()}",
        }

    def _do_route(self, task: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        """Single agent routing (less sophisticated)."""
        return {"status": "routed", "step": task.get("step", "route"), "tier": "act"}

    def _get_prospect(self, person_id: str) -> dict[str, Any]:
        """Get prospect info from market data."""
        market = self.shared_state.get("market", {})
        for company in market.get("companies", []):
            for person in company.get("people", []):
                if person["id"] == person_id:
                    return {
                        "person_id": person_id,
                        "name": person.get("name"),
                        "company": company["name"],
                        "company_id": company["id"],
                    }
        return {}

    def _get_company(self, company_id: str) -> dict[str, Any]:
        """Get company info from market data."""
        market = self.shared_state.get("market", {})
        for company in market.get("companies", []):
            if company["id"] == company_id:
                return dict(company)
        return {}

    def _trace_invocation(
        self,
        action: str,
        context: dict[str, Any],
        result: dict[str, Any],
        policy_tier: str,
        reason: str,
    ) -> None:
        """Record invocation trace."""
        trace = {
            "agent_id": self.agent_id,
            "role": self.role,
            "action": action,
            "policy_tier": policy_tier,
            "reason": reason,
            "timestamp": _now(),
            "context_snapshot": self._snapshot_context(context),
            "result_summary": self._summarize_result(result),
        }
        self.invocation_traces.append(trace)
        self.shared_state.setdefault("traces", []).append(trace)

    def _snapshot_context(self, context: dict[str, Any]) -> dict[str, Any]:
        """Create a snapshot of context for tracing."""
        snapshot = deepcopy(context)
        if "pipeline" in snapshot and isinstance(snapshot["pipeline"], dict):
            snapshot["pipeline"] = {
                "_size": len(snapshot["pipeline"]),
                "_keys": list(snapshot["pipeline"].keys())[:5],
            }
        return snapshot

    def _summarize_result(self, result: dict[str, Any]) -> dict[str, Any]:
        """Summarize result for tracing."""
        return {
            "status": result.get("status"),
            "tier": result.get("tier"),
            "reason": result.get("reason", "")[:200],
        }

    def _measure_context_size(self, context: dict[str, Any]) -> dict[str, int]:
        """Measure context size in characters and estimated tokens."""
        serialized = json.dumps(context, default=str)
        chars = len(serialized)
        tokens = chars // 4
        return {"characters": chars, "estimated_tokens": tokens}
