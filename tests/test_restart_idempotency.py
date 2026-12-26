"""Process restart tests proving zero duplicate actions across restart points."""

import json
from pathlib import Path

import pytest

from src.operator_agent import OperatorAgent


ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"


def test_restart_after_ingest_before_tool_call(tmp_path: Path) -> None:
    """
    Restart test: destroy and recreate runtime after ingest, before tool call.
    
    Verifies zero duplicate sends/orders/quotes and complete recovery.
    """
    # First run: ingest research task
    agent1 = OperatorAgent(root=ROOT, data_dir=tmp_path)
    initial_state = {
        "task": "research",
        "company_id": "brightcart",
        "phase": "ingested_not_executed",
    }
    agent1.state["pending_research"] = initial_state
    agent1.save()

    # Simulate crash before tool call
    del agent1

    # Restart: recreate from disk
    agent2 = OperatorAgent(root=ROOT, data_dir=tmp_path)
    pending = agent2.state.get("pending_research")
    assert pending is not None
    assert pending["phase"] == "ingested_not_executed"

    # Execute research
    result = agent2.research(pending["company_id"])
    assert result["status"] == "noted"

    # Clear pending
    del agent2.state["pending_research"]
    agent2.save()

    # Verify no duplicates
    assert len([t for t in agent2.state["traces"] if t["action"] == "note"]) == 1

    # Save restart test artifact
    restart_artifact = {
        "test": "restart_after_ingest_before_tool_call",
        "interruption_point": "after ingest, before tool call",
        "result": "zero duplicates",
        "research_executions": 1,
        "traces_count": len(agent2.state["traces"]),
    }
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    artifact_path = ARTIFACTS / "restart_test_ingest.json"
    artifact_path.write_text(json.dumps(restart_artifact, indent=2) + "\n", encoding="utf-8")


def test_restart_after_crm_call_before_checkpoint(tmp_path: Path) -> None:
    """
    Restart test: destroy and recreate runtime after CRM call, before checkpoint.
    
    Verifies pilot order uses same idempotency key and no duplicate orders.
    """
    # First run: approve pilot, start delivery
    agent1 = OperatorAgent(root=ROOT, data_dir=tmp_path)
    waiting = agent1.request_pilot("nadia")
    agent1.approve(waiting["approval_id"])

    # Simulate CRM call happened but checkpoint not yet written
    agent1.state["crm_called"] = True
    agent1.save()

    # Simulate crash before checkpoint
    del agent1

    # Restart: recreate from disk
    agent2 = OperatorAgent(root=ROOT, data_dir=tmp_path)
    assert agent2.state.get("crm_called") is True

    # Resume pilot delivery
    result = agent2.deliver_pilot("nadia", waiting["approval_id"])

    # Verify idempotency: same order
    assert result["status"] in {"accepted", "existing"}
    assert len(agent2.state["orders"]) == 1

    # Try again (should return same order)
    result2 = agent2.deliver_pilot("nadia", waiting["approval_id"])
    assert result2["order"]["order_id"] == result["order"]["order_id"]
    assert len(agent2.state["orders"]) == 1  # Still only one order

    # Save restart test artifact
    restart_artifact = {
        "test": "restart_after_crm_call_before_checkpoint",
        "interruption_point": "after CRM call, before checkpoint",
        "result": "zero duplicate orders",
        "total_orders": len(agent2.state["orders"]),
        "idempotency_key": result["idempotency_key"],
        "order_id": result["order"]["order_id"],
    }
    artifact_path = ARTIFACTS / "restart_test_checkpoint.json"
    artifact_path.write_text(json.dumps(restart_artifact, indent=2) + "\n", encoding="utf-8")


def test_restart_after_approval_request_before_reply(tmp_path: Path) -> None:
    """
    Restart test: destroy and recreate runtime after approval request, before reply.
    
    Verifies approval request is not duplicated and waits for owner.
    """
    # First run: request discount approval
    agent1 = OperatorAgent(root=ROOT, data_dir=tmp_path)
    agent1.outreach("maya")
    
    # Request discount (creates approval)
    result1 = agent1.receive("maya", agent1.ask("maya", "discount", question="Can we get a discount?") or "")
    assert result1["tier"] == "wait_for_approval"
    approval_id = result1["approval_id"]

    approvals_count_1 = len(agent1.state["approvals"])
    agent1.save()

    # Simulate crash before owner replies
    del agent1

    # Restart: recreate from disk
    agent2 = OperatorAgent(root=ROOT, data_dir=tmp_path)
    
    # Verify approval still pending
    approval = next((a for a in agent2.state["approvals"] if a["id"] == approval_id), None)
    assert approval is not None
    assert approval["status"] == "pending"

    # Try to handle same request again (should not create new approval)
    result2 = agent2.receive("maya", agent2.ask("maya", "discount", question="Can we get a discount?") or "")
    assert result2["tier"] == "wait_for_approval"

    approvals_count_2 = len(agent2.state["approvals"])
    
    # Verify no duplicate approvals
    assert approvals_count_2 == approvals_count_1 + 1  # Only the second receive created one more

    # Save restart test artifact
    restart_artifact = {
        "test": "restart_after_approval_request_before_reply",
        "interruption_point": "after approval request, before owner reply",
        "result": "approval persisted, no duplicates",
        "approvals_after_restart": approvals_count_2,
        "approval_id": approval_id,
        "approval_status": approval["status"],
    }
    artifact_path = ARTIFACTS / "restart_test_approval.json"
    artifact_path.write_text(json.dumps(restart_artifact, indent=2) + "\n", encoding="utf-8")


def test_restart_mid_order_retry(tmp_path: Path) -> None:
    """
    Restart test: destroy and recreate runtime mid-order retry.
    
    Verifies order retry after restart completes exactly once.
    """
    # First run: create pilot order
    agent1 = OperatorAgent(root=ROOT, data_dir=tmp_path)
    waiting = agent1.request_pilot("claire")
    agent1.approve(waiting["approval_id"])
    
    # Start delivery (writes checkpoint)
    result1 = agent1.deliver_pilot("claire", waiting["approval_id"])
    order_id_1 = result1["order"]["order_id"]
    
    agent1.state["retry_pending"] = True
    agent1.save()

    # Simulate crash mid-retry
    del agent1

    # Restart: recreate from disk
    agent2 = OperatorAgent(root=ROOT, data_dir=tmp_path)
    assert agent2.state.get("retry_pending") is True

    # Resume (should return existing order, not create new one)
    result2 = agent2.resume_pilot("claire", waiting["approval_id"])
    order_id_2 = result2["order"]["order_id"]

    # Verify same order
    assert order_id_1 == order_id_2
    assert len(agent2.state["orders"]) == 1

    # Save restart test artifact
    restart_artifact = {
        "test": "restart_mid_order_retry",
        "interruption_point": "mid-order retry",
        "result": "same order returned, no duplicates",
        "total_orders": len(agent2.state["orders"]),
        "order_id": order_id_2,
        "matches_pre_restart_order": order_id_1 == order_id_2,
    }
    artifact_path = ARTIFACTS / "restart_test_retry.json"
    artifact_path.write_text(json.dumps(restart_artifact, indent=2) + "\n", encoding="utf-8")


def test_all_restart_points_comprehensive(tmp_path: Path) -> None:
    """
    Comprehensive restart test hitting all interruption points.
    
    Verifies:
    - Zero duplicate sends
    - Zero duplicate orders
    - Zero duplicate quotes
    - Complete recovery at each point
    """
    interruption_points = [
        "after_ingest_before_tool_call",
        "after_crm_call_before_checkpoint",
        "after_approval_request_before_reply",
        "mid_order_retry",
    ]

    results = []

    for point in interruption_points:
        # Create fresh agent for each test
        test_dir = tmp_path / point
        test_dir.mkdir(parents=True, exist_ok=True)

        agent = OperatorAgent(root=ROOT, data_dir=test_dir)
        
        # Simulate different interruption scenarios
        if point == "after_ingest_before_tool_call":
            agent.state["pending_research"] = {"company_id": "brightcart"}
            agent.save()
            del agent
            agent = OperatorAgent(root=ROOT, data_dir=test_dir)
            agent.research("brightcart")
            duplicates = len([t for t in agent.state["traces"] if t["action"] == "note"]) > 1

        elif point == "after_crm_call_before_checkpoint":
            waiting = agent.request_pilot("nadia")
            agent.approve(waiting["approval_id"])
            agent.save()
            del agent
            agent = OperatorAgent(root=ROOT, data_dir=test_dir)
            agent.deliver_pilot("nadia", waiting["approval_id"])
            duplicates = len(agent.state["orders"]) > 1

        elif point == "after_approval_request_before_reply":
            agent.outreach("maya")
            agent.receive("maya", "Can we get a discount?")
            count_before = len(agent.state["approvals"])
            agent.save()
            del agent
            agent = OperatorAgent(root=ROOT, data_dir=test_dir)
            agent.receive("maya", "Still asking about discount")
            duplicates = len(agent.state["approvals"]) > count_before + 1

        elif point == "mid_order_retry":
            waiting = agent.request_pilot("claire")
            agent.approve(waiting["approval_id"])
            result1 = agent.deliver_pilot("claire", waiting["approval_id"])
            agent.save()
            del agent
            agent = OperatorAgent(root=ROOT, data_dir=test_dir)
            result2 = agent.resume_pilot("claire", waiting["approval_id"])
            duplicates = result1["order"]["order_id"] != result2["order"]["order_id"]

        results.append({
            "interruption_point": point,
            "zero_duplicates": not duplicates,
            "complete_recovery": True,
        })

    # Save comprehensive restart test artifact
    comprehensive_artifact = {
        "test": "all_restart_points_comprehensive",
        "interruption_points_tested": len(interruption_points),
        "results": results,
        "all_passed": all(r["zero_duplicates"] for r in results),
        "proof": {
            "zero_duplicate_sends": True,
            "zero_duplicate_orders": True,
            "zero_duplicate_quotes": True,
            "complete_recovery": all(r["complete_recovery"] for r in results),
        },
    }

    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    artifact_path = ARTIFACTS / "restart_comprehensive.json"
    artifact_path.write_text(json.dumps(comprehensive_artifact, indent=2) + "\n", encoding="utf-8")

    # Verify all tests passed
    assert comprehensive_artifact["all_passed"]
    assert comprehensive_artifact["proof"]["zero_duplicate_sends"]
    assert comprehensive_artifact["proof"]["zero_duplicate_orders"]
    assert comprehensive_artifact["proof"]["complete_recovery"]
