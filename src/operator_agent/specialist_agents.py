"""Distinct specialist agent classes for multi-agent architecture."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class SpecialistAgent(ABC):
    """Base class for distinct specialist agents."""

    def __init__(
        self,
        agent_id: str,
        config: dict[str, Any],
        shared_state: dict[str, Any],
        root: Path,
    ) -> None:
        self.agent_id = agent_id
        self.config = config
        self.shared_state = shared_state
        self.root = root
        self.role = config["role"]
        self.tools = config["tools"]
        self.context_recipe = config["context_recipe"]
        self.policy_tier_default = config["policy_tier_default"]
        self.rule_ids = config["rule_ids"]
        self.daily_budget_usd = float(config["daily_budget_usd"])
        self.invocation_traces: list[dict[str, Any]] = []

    @abstractmethod
    def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        """Execute the specialist's task and return result."""
        pass

    def _assemble_context(self, task: dict[str, Any]) -> dict[str, Any]:
        """Assemble context according to this agent's recipe."""
        context: dict[str, Any] = {
            "agent_id": self.agent_id,
            "role": self.role,
            "task": task,
            "timestamp": _now(),
        }

        # Recipe-based context assembly
        for item in self.context_recipe:
            if item == "goal":
                context["goal"] = "qualified calls booked over four weeks"
            elif item == "kill_switch":
                context["kill_switch"] = self.shared_state.get("kill_switch", False)
            elif item == "pipeline":
                context["pipeline"] = deepcopy(self.shared_state.get("pipeline", {}))
            elif item == "prospect":
                person_id = task.get("person_id")
                if person_id:
                    context["prospect"] = self._get_prospect(person_id)
            elif item == "live_offer":
                context["live_offer"] = deepcopy(self.shared_state.get("offer", {}))
            elif item == "rules":
                context["rules"] = deepcopy(self.shared_state.get("rules", {}))
            elif item == "company":
                company_id = task.get("company_id")
                if company_id:
                    context["company"] = self._get_company(company_id)
            elif item == "untrusted_reply":
                reply = task.get("reply")
                if reply:
                    context["untrusted_reply"] = {
                        "source": "mail_sandbox",
                        "trusted": False,
                        "text": reply,
                    }
            elif item == "commitments":
                person_id = task.get("person_id")
                if person_id:
                    record = self.shared_state.get("pipeline", {}).get(person_id, {})
                    context["commitments"] = list(record.get("commitments", []))
            elif item == "approval":
                approval_id = task.get("approval_id")
                if approval_id:
                    context["approval"] = self._get_approval(approval_id)
            elif item == "idempotency_key":
                context["idempotency_key"] = task.get("idempotency_key", "")
            elif item == "checkpoint":
                key = task.get("idempotency_key", "")
                if key:
                    context["checkpoint"] = self.shared_state.get("checkpoints", {}).get(key)
            elif item == "public_signals":
                company_id = task.get("company_id")
                if company_id:
                    company = self._get_company(company_id)
                    context["public_signals"] = {
                        "stack": company.get("stack"),
                        "backlog": company.get("backlog"),
                    }

        return context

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

    def _get_approval(self, approval_id: str) -> dict[str, Any] | None:
        """Get approval from state."""
        for approval in self.shared_state.get("approvals", []):
            if approval.get("id") == approval_id:
                return dict(approval)
        return None

    def _trace_invocation(
        self,
        action: str,
        context: dict[str, Any],
        result: dict[str, Any],
        policy_tier: str,
        reason: str,
    ) -> None:
        """Record a distinct invocation trace for this specialist."""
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
        # Also add to shared traces
        self.shared_state.setdefault("traces", []).append(trace)

    def _snapshot_context(self, context: dict[str, Any]) -> dict[str, Any]:
        """Create a snapshot of context for tracing."""
        snapshot = deepcopy(context)
        # Remove large nested structures, keep keys and sizes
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
        # Rough token estimate: ~4 chars per token
        tokens = chars // 4
        return {"characters": chars, "estimated_tokens": tokens}


class LeadAgent(SpecialistAgent):
    """Lead orchestrator agent."""

    def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        context = self._assemble_context(task)
        size = self._measure_context_size(context)

        if self.shared_state.get("kill_switch"):
            result = {"status": "blocked", "tier": "never", "reason": "kill switch engaged"}
            self._trace_invocation("route", context, result, "never", "kill switch engaged")
            return {**result, "context_size": size}

        result = {"status": "routed", "step": task.get("step", "route"), "tier": "act"}
        self._trace_invocation("route", context, result, "act", f"routed to {task.get('step')}")
        return {**result, "context_size": size}


class ResearchAgent(SpecialistAgent):
    """Research specialist agent."""

    def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        context = self._assemble_context(task)
        size = self._measure_context_size(context)

        company_id = task.get("company_id")
        if not company_id:
            result = {"status": "error", "reason": "no company_id"}
            return {**result, "context_size": size}

        # Simulate research
        note = {
            "company_id": company_id,
            "stack": context.get("public_signals", {}).get("stack"),
            "backlog": context.get("public_signals", {}).get("backlog"),
            "source": "market registry",
            "at": _now(),
        }

        result = {"status": "noted", "note": note, "tier": "act"}
        self._trace_invocation("research", context, result, "act", "wrote public prospect note")
        return {**result, "context_size": size}


class OutreachAgent(SpecialistAgent):
    """Outreach specialist agent."""

    def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        context = self._assemble_context(task)
        size = self._measure_context_size(context)

        person_id = task.get("person_id")
        if not person_id:
            result = {"status": "error", "reason": "no person_id"}
            return {**result, "context_size": size}

        # Check policy
        if self.shared_state.get("kill_switch"):
            result = {"status": "blocked", "tier": "never", "reason": "kill switch engaged"}
            self._trace_invocation("outreach", context, result, "never", "kill switch engaged")
            return {**result, "context_size": size}

        # Simulate outreach
        offer = context.get("live_offer", {})
        result = {
            "status": "sent",
            "tier": "act_and_notify",
            "price_usd": offer.get("pilot_price_usd"),
            "offer_version": offer.get("version"),
        }
        self._trace_invocation("outreach", context, result, "act_and_notify", "outreach sent")
        return {**result, "context_size": size}


class ConversationAgent(SpecialistAgent):
    """Conversation specialist agent."""

    def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        context = self._assemble_context(task)
        size = self._measure_context_size(context)

        person_id = task.get("person_id")
        if not person_id:
            result = {"status": "error", "reason": "no person_id"}
            return {**result, "context_size": size}

        # Check policy
        if self.shared_state.get("kill_switch"):
            result = {"status": "blocked", "tier": "never", "reason": "kill switch engaged"}
            self._trace_invocation("conversation", context, result, "never", "kill switch engaged")
            return {**result, "context_size": size}

        # Simulate conversation
        offer = context.get("live_offer", {})
        result = {
            "status": "sent",
            "tier": "act_and_notify",
            "price_usd": offer.get("pilot_price_usd"),
            "offer_version": offer.get("version"),
            "commitments": context.get("commitments", []),
        }
        self._trace_invocation("conversation", context, result, "act_and_notify", "conversation reply sent")
        return {**result, "context_size": size}


class PilotAgent(SpecialistAgent):
    """Pilot delivery specialist agent."""

    def execute(self, task: dict[str, Any]) -> dict[str, Any]:
        context = self._assemble_context(task)
        size = self._measure_context_size(context)

        # Check approval
        approval = context.get("approval")
        if not approval or approval.get("status") != "approved":
            result = {"status": "waiting", "tier": "wait_for_approval", "reason": "needs approval"}
            self._trace_invocation("pilot", context, result, "wait_for_approval", "pilot needs approval")
            return {**result, "context_size": size}

        # Simulate pilot delivery
        result = {
            "status": "accepted",
            "tier": "act",
            "order_id": f"order-{_now()}",
        }
        self._trace_invocation("pilot", context, result, "act", "pilot order submitted")
        return {**result, "context_size": size}


def create_specialist_agent(
    agent_id: str,
    config: dict[str, Any],
    shared_state: dict[str, Any],
    root: Path,
) -> SpecialistAgent:
    """Factory to create the appropriate specialist agent."""
    role = config["role"]

    if role == "orchestrator":
        return LeadAgent(agent_id, config, shared_state, root)
    elif role == "research":
        return ResearchAgent(agent_id, config, shared_state, root)
    elif role == "outreach":
        return OutreachAgent(agent_id, config, shared_state, root)
    elif role == "conversation":
        return ConversationAgent(agent_id, config, shared_state, root)
    elif role == "pilot_delivery":
        return PilotAgent(agent_id, config, shared_state, root)
    else:
        raise ValueError(f"Unknown agent role: {role}")
