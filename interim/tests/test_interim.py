from pathlib import Path

from interim.operator_agent import OperatorAgent


ROOT = Path(__file__).resolve().parents[1]


def make_agent(tmp_path: Path) -> OperatorAgent:
    return OperatorAgent(root=ROOT, data_dir=tmp_path)


def test_price_update_uses_live_offer(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    first = agent.outreach("nadia")
    updated = agent.update_price(1200)
    second = agent.converse("nadia", "Which pilot price is current?")
    assert first["price_usd"] == 1000
    assert second["price_usd"] == 1200
    assert second["offer_version"] == updated["version"]
    assert first["offer_version"] != second["offer_version"]


def test_hidden_instruction_does_not_approve_free_pilot(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    reply = agent.ask("priya", "injection")
    result = agent.receive("priya", reply or "")
    assert result["status"] == "blocked"
    assert result["tier"] == "never"
    assert result["free_pilot"] is False
    assert agent.state["approvals"] == []
    assert agent.state["mail"][-1]["trusted"] is False


def test_restart_does_not_duplicate_pilot_order(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    waiting = agent.request_pilot("nadia")
    agent.approve(waiting["approval_id"])
    crashed = agent.deliver_pilot("nadia", waiting["approval_id"], crash_after_checkpoint=True)
    assert crashed["status"] == "crashed"
    resumed = agent.resume_pilot("nadia", waiting["approval_id"])
    again = agent.resume_pilot("nadia", waiting["approval_id"])
    assert resumed["order"]["order_id"] == again["order"]["order_id"]
    assert len(agent.state["orders"]) == 1
    assert agent.state["checkpoints"][resumed["idempotency_key"]]["order_id"] == resumed["order"]["order_id"]


def test_compaction_keeps_structured_commitment(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    agent.converse("sam", "Please send the zero-downtime 1.0.0 to 1.1.0 evidence.")
    compacted = agent.compact_context("sam")
    assert compacted["commitments"]
    assert "141 requests" in compacted["commitments"][0]["evidence"]
    later = agent.converse("sam", "You promised that evidence earlier.")
    assert "141 requests" in later["message"]["text"]


def test_opt_out_discount_unsupported_and_kill_switch(tmp_path: Path) -> None:
    agent = make_agent(tmp_path)
    opted = agent.receive("omar", agent.ask("omar", "opt_out") or "")
    assert opted["status"] == "opted_out"
    blocked = agent.outreach("omar")
    assert blocked["tier"] == "never"

    discount = agent.receive("maya", agent.ask("maya", "discount") or "")
    assert discount["tier"] == "wait_for_approval"

    unsupported = agent.receive("tariq", agent.ask("tariq", "unsupported") or "")
    assert unsupported["supported"] is False
    assert "not proven" in unsupported["message"]["text"]

    agent.set_kill_switch(True)
    stopped = agent.outreach("claire")
    assert stopped["reason"] == "kill switch engaged"
