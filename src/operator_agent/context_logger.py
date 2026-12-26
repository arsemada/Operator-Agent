"""Context snapshot logging and measurement for each specialist agent."""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class ContextLogger:
    """
    Log exact serialized input sent to each specialist agent.
    
    Captures:
    - Pre-compaction context
    - Post-compaction context
    - Measured token/character budgets
    - Budget enforcement
    """

    def __init__(self, snapshot_dir: Path) -> None:
        self.snapshot_dir = snapshot_dir
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        
        # Per-agent context budgets (characters)
        self.budgets = {
            "lead": 5000,
            "research": 3000,
            "outreach": 4000,
            "conversation": 6000,
            "pilot": 3000,
        }

    def log_pre_compaction(
        self,
        agent_id: str,
        context: dict[str, Any],
        invocation_id: str,
    ) -> dict[str, Any]:
        """Log context before compaction."""
        serialized = json.dumps(context, default=str, indent=2)
        chars = len(serialized)
        tokens_estimate = chars // 4

        snapshot = {
            "agent_id": agent_id,
            "invocation_id": invocation_id,
            "phase": "pre_compaction",
            "timestamp": _now(),
            "context": context,
            "size": {
                "characters": chars,
                "estimated_tokens": tokens_estimate,
            },
            "budget": {
                "limit_characters": self.budgets.get(agent_id, 10000),
                "within_budget": chars <= self.budgets.get(agent_id, 10000),
            },
        }

        snapshot_path = self.snapshot_dir / f"{agent_id}_{invocation_id}_pre.json"
        snapshot_path.write_text(json.dumps(snapshot, indent=2, default=str) + "\n", encoding="utf-8")

        return snapshot

    def log_post_compaction(
        self,
        agent_id: str,
        context: dict[str, Any],
        invocation_id: str,
        compaction_summary: str,
    ) -> dict[str, Any]:
        """Log context after compaction."""
        serialized = json.dumps(context, default=str, indent=2)
        chars = len(serialized)
        tokens_estimate = chars // 4

        snapshot = {
            "agent_id": agent_id,
            "invocation_id": invocation_id,
            "phase": "post_compaction",
            "timestamp": _now(),
            "context": context,
            "compaction_summary": compaction_summary,
            "size": {
                "characters": chars,
                "estimated_tokens": tokens_estimate,
            },
            "budget": {
                "limit_characters": self.budgets.get(agent_id, 10000),
                "within_budget": chars <= self.budgets.get(agent_id, 10000),
            },
        }

        snapshot_path = self.snapshot_dir / f"{agent_id}_{invocation_id}_post.json"
        snapshot_path.write_text(json.dumps(snapshot, indent=2, default=str) + "\n", encoding="utf-8")

        return snapshot

    def verify_structured_data_survives(
        self,
        pre_snapshot: dict[str, Any],
        post_snapshot: dict[str, Any],
        required_keys: list[str],
    ) -> dict[str, bool]:
        """
        Verify that structured commitments, owner rules, and prospect state
        survive compaction.
        """
        survival = {}

        pre_context = pre_snapshot["context"]
        post_context = post_snapshot["context"]

        for key in required_keys:
            pre_value = pre_context.get(key)
            post_value = post_context.get(key)

            if isinstance(pre_value, list) and isinstance(post_value, list):
                # For lists (like commitments), check length is preserved
                survival[key] = len(pre_value) == len(post_value)
            elif isinstance(pre_value, dict) and isinstance(post_value, dict):
                # For dicts, check keys are preserved
                survival[key] = set(pre_value.keys()) == set(post_value.keys())
            else:
                # For other types, check equality
                survival[key] = pre_value == post_value

        return survival

    def enforce_budget(
        self,
        agent_id: str,
        context: dict[str, Any],
    ) -> tuple[bool, str]:
        """
        Enforce budget limits and return (within_budget, reason).
        """
        serialized = json.dumps(context, default=str)
        chars = len(serialized)
        limit = self.budgets.get(agent_id, 10000)

        within_budget = chars <= limit

        if not within_budget:
            reason = f"Context size {chars} chars exceeds budget {limit} chars for {agent_id}"
        else:
            reason = f"Within budget: {chars}/{limit} chars"

        return within_budget, reason

    def get_budget_table(self) -> dict[str, Any]:
        """Get measured budget table for all agents."""
        return {
            "budgets": {
                agent_id: {
                    "limit_characters": limit,
                    "limit_estimated_tokens": limit // 4,
                }
                for agent_id, limit in self.budgets.items()
            },
            "enforcement": "hard",
            "unit": "characters (1 token ≈ 4 chars)",
        }

    def summarize_snapshots(self) -> dict[str, Any]:
        """Summarize all logged snapshots."""
        snapshots = list(self.snapshot_dir.glob("*.json"))

        summary = {
            "total_snapshots": len(snapshots),
            "by_agent": {},
            "by_phase": {"pre_compaction": 0, "post_compaction": 0},
        }

        for snapshot_path in snapshots:
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
            agent_id = snapshot["agent_id"]
            phase = snapshot["phase"]

            if agent_id not in summary["by_agent"]:
                summary["by_agent"][agent_id] = {
                    "pre_compaction": 0,
                    "post_compaction": 0,
                    "total_chars_pre": 0,
                    "total_chars_post": 0,
                }

            summary["by_agent"][agent_id][phase] += 1
            summary["by_phase"][phase] += 1

            if phase == "pre_compaction":
                summary["by_agent"][agent_id]["total_chars_pre"] += snapshot["size"]["characters"]
            else:
                summary["by_agent"][agent_id]["total_chars_post"] += snapshot["size"]["characters"]

        return summary
