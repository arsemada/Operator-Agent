"""Test context snapshot logging and budget enforcement."""

import json
from pathlib import Path

import pytest

from src.operator_agent.context_logger import ContextLogger
from src.operator_agent.specialist_agents import create_specialist_agent
from src.registry_validator import validate_registries


ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts" / "context_snapshots"


def test_context_snapshots_with_budget_enforcement(tmp_path: Path) -> None:
    """
    Test that context snapshots are logged pre- and post-compaction,
    with measured budgets and verification that structured data survives.
    """
    logger = ContextLogger(snapshot_dir=ARTIFACTS)

    # Load registries
    loaded = validate_registries(ROOT)
    market_data = json.loads((ROOT / "market" / "companies.json").read_text(encoding="utf-8"))

    # Create shared state
    shared_state = {
        "kill_switch": False,
        "offer": loaded["offer"],
        "rules": loaded["owner"],
        "market": market_data,
        "pipeline": {
            "nadia": {
                "person_id": "nadia",
                "commitments": [
                    {
                        "text": "Promised evidence for 1.0.0 to 1.1.0 changeover",
                        "evidence": "Run 8 served 141 requests on 1.0.0 and 170 on 1.1.0",
                        "at": "2024-01-01T00:00:00Z",
                    }
                ],
                "stage": "open",
            },
        },
        "approvals": [],
        "checkpoints": {},
        "traces": [],
    }

    # Create conversation agent
    conversation_config = next(a for a in loaded["agents"] if a["id"] == "conversation")
    conversation = create_specialist_agent("conversation", conversation_config, shared_state, ROOT)

    # Assemble context (pre-compaction)
    task = {"action": "conversation", "person_id": "nadia", "reply": "What about that evidence?"}
    pre_context = conversation._assemble_context(task)

    # Log pre-compaction snapshot
    pre_snapshot = logger.log_pre_compaction("conversation", pre_context, "inv001")

    # Verify budget measurement
    assert pre_snapshot["size"]["characters"] > 0
    assert pre_snapshot["size"]["estimated_tokens"] > 0
    assert pre_snapshot["budget"]["limit_characters"] == logger.budgets["conversation"]
    
    # Enforce budget
    within_budget, reason = logger.enforce_budget("conversation", pre_context)
    assert within_budget, reason

    # Simulate compaction (preserve commitments)
    post_context = dict(pre_context)
    if "prospect" in post_context:
        post_context["prospect"] = {"_compacted": True, "_id": post_context["prospect"].get("person_id")}

    # Log post-compaction snapshot
    post_snapshot = logger.log_post_compaction(
        "conversation",
        post_context,
        "inv001",
        "Compacted prospect details, kept commitments",
    )

    # Verify structured data survived compaction
    survival = logger.verify_structured_data_survives(
        pre_snapshot,
        post_snapshot,
        required_keys=["commitments", "live_offer"],
    )

    assert survival["commitments"] is True
    assert survival["live_offer"] is True

    # Verify snapshots were written
    pre_path = ARTIFACTS / "conversation_inv001_pre.json"
    post_path = ARTIFACTS / "conversation_inv001_post.json"
    assert pre_path.exists()
    assert post_path.exists()

    # Verify snapshot contents
    saved_pre = json.loads(pre_path.read_text(encoding="utf-8"))
    assert saved_pre["agent_id"] == "conversation"
    assert saved_pre["phase"] == "pre_compaction"
    assert saved_pre["context"]["commitments"] == pre_context["commitments"]

    saved_post = json.loads(post_path.read_text(encoding="utf-8"))
    assert saved_post["agent_id"] == "conversation"
    assert saved_post["phase"] == "post_compaction"
    assert saved_post["context"]["commitments"] == post_context["commitments"]


def test_context_budget_table(tmp_path: Path) -> None:
    """Test measured budget table generation."""
    logger = ContextLogger(snapshot_dir=tmp_path / "snapshots")

    budget_table = logger.get_budget_table()

    assert "budgets" in budget_table
    assert "lead" in budget_table["budgets"]
    assert "research" in budget_table["budgets"]
    assert "outreach" in budget_table["budgets"]
    assert "conversation" in budget_table["budgets"]
    assert "pilot" in budget_table["budgets"]

    # Verify each agent has limits
    for agent_id, budget in budget_table["budgets"].items():
        assert "limit_characters" in budget
        assert "limit_estimated_tokens" in budget
        assert budget["limit_characters"] > 0
        assert budget["limit_estimated_tokens"] > 0

    # Save budget table artifact
    budget_artifact_path = ARTIFACTS.parent / "context_budget_table.json"
    budget_artifact_path.parent.mkdir(parents=True, exist_ok=True)
    budget_artifact_path.write_text(json.dumps(budget_table, indent=2) + "\n", encoding="utf-8")

    assert budget_artifact_path.exists()


def test_all_agents_context_snapshots(tmp_path: Path) -> None:
    """
    Log context snapshots for all specialist agents to verify recipes.
    """
    logger = ContextLogger(snapshot_dir=ARTIFACTS)
    loaded = validate_registries(ROOT)
    market_data = json.loads((ROOT / "market" / "companies.json").read_text(encoding="utf-8"))

    shared_state = {
        "kill_switch": False,
        "offer": loaded["offer"],
        "rules": loaded["owner"],
        "market": market_data,
        "pipeline": {"nadia": {"commitments": [], "stage": "open"}},
        "approvals": [{"id": "appr-1", "status": "approved", "kind": "pilot"}],
        "checkpoints": {},
        "traces": [],
    }

    test_cases = [
        ("lead", {"action": "route", "person_id": "nadia"}),
        ("research", {"action": "research", "company_id": "brightcart"}),
        ("outreach", {"action": "outreach", "person_id": "nadia"}),
        ("conversation", {"action": "conversation", "person_id": "nadia", "reply": "Hello"}),
        ("pilot", {"action": "pilot", "person_id": "nadia", "approval_id": "appr-1", "idempotency_key": "k1"}),
    ]

    for agent_id, task in test_cases:
        agent_config = next(a for a in loaded["agents"] if a["id"] == agent_id)
        agent = create_specialist_agent(agent_id, agent_config, shared_state, ROOT)
        
        context = agent._assemble_context(task)
        
        # Log snapshot
        snapshot = logger.log_pre_compaction(agent_id, context, f"inv_{agent_id}")
        
        # Verify budget
        within_budget, reason = logger.enforce_budget(agent_id, context)
        assert within_budget, f"{agent_id} exceeded budget: {reason}"

    # Summarize all snapshots
    summary = logger.summarize_snapshots()
    
    assert summary["total_snapshots"] >= 5
    assert len(summary["by_agent"]) >= 5

    # Save summary artifact
    summary_path = ARTIFACTS.parent / "context_snapshots_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    assert summary_path.exists()
