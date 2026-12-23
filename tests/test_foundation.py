import json
from pathlib import Path

import pytest

from src.operator_agent import OperatorAgent
from src.registry_validator import (
    RegistryError,
    parse_rules_md,
    validate_agent,
    validate_product,
    validate_registries,
)


ROOT = Path(__file__).resolve().parents[1]


def make_agent(tmp_path: Path) -> OperatorAgent:
    return OperatorAgent(root=ROOT, data_dir=tmp_path)


def test_registries_pass_schemas() -> None:
    loaded = validate_registries(ROOT)
    assert len(loaded["owner"]["rules"]) == 12
    assert {agent["id"] for agent in loaded["agents"]} == {
        "lead",
        "research",
        "outreach",
        "conversation",
        "pilot",
    }


def test_bad_registry_entry_fails_cleanly() -> None:
    loaded = validate_registries(ROOT)
    product_schema = json.loads((ROOT / "registries" / "schemas" / "product.schema.json").read_text(encoding="utf-8"))
    agent_schema = json.loads((ROOT / "registries" / "schemas" / "agent.schema.json").read_text(encoding="utf-8"))
    known = {rule["id"] for rule in loaded["owner"]["rules"]}

    bad_offer = dict(loaded["offer"])
    bad_offer["pilot_price_usd"] = -25
    with pytest.raises(RegistryError, match="pilot_price_usd"):
        validate_product(bad_offer, product_schema, known)

    missing = dict(loaded["agents"][0])
    missing.pop("tools")
    with pytest.raises(RegistryError, match="tools"):
        validate_agent(missing, agent_schema, known)

    mismatched = dict(loaded["agents"][0])
    mismatched["rule_ids"] = ["rule-99"]
    with pytest.raises(RegistryError, match="unknown rules"):
        validate_agent(mismatched, agent_schema, known)


def test_rules_md_matches_owner_registry() -> None:
    documented = parse_rules_md(ROOT / "RULES.md")
    stored = validate_registries(ROOT)["owner"]["rules"]
    assert len(documented) == 12
    assert len(stored) == 12
    assert [rule["text"] for rule in documented] == [rule["text"] for rule in stored]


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
