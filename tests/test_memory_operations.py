"""Test memory operations with replace() and forget() support."""

import json
from pathlib import Path

import pytest

from src.operator_agent.memory_operations import MemoryStore


ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"


def test_memory_write_read_replace_forget(tmp_path: Path) -> None:
    """Test all memory operations with audit trail."""
    audit_path = tmp_path / "memory_audit.jsonl"
    state: dict = {}
    memory = MemoryStore(state, audit_log_path=audit_path)

    # Test write
    result = memory.write("prospect", "brightcart", {"stack": "React", "backlog": 40})
    assert result["status"] == "written"
    assert result["scope"] == "prospect"
    assert result["key"] == "brightcart"

    # Test read
    value = memory.read("prospect", "brightcart")
    assert value == {"stack": "React", "backlog": 40}

    # Test replace
    result = memory.replace("prospect", "brightcart", {"stack": "Vue", "backlog": 35})
    assert result["status"] == "replaced"
    
    value = memory.read("prospect", "brightcart")
    assert value == {"stack": "Vue", "backlog": 35}

    # Test replace on non-existent key fails
    with pytest.raises(KeyError, match="Cannot replace non-existent"):
        memory.replace("prospect", "nonexistent", {"data": "value"})

    # Test forget specific key
    result = memory.forget(scope="prospect", key="brightcart")
    assert result["status"] == "forgotten"
    assert result["count"] == 1
    assert "prospect:brightcart" in result["keys"]

    value = memory.read("prospect", "brightcart")
    assert value is None

    # Verify audit trail
    audit_trail = memory.get_audit_trail()
    assert len(audit_trail) == 3  # write, replace, forget
    assert audit_trail[0]["operation"] == "write"
    assert audit_trail[1]["operation"] == "replace"
    assert audit_trail[2]["operation"] == "forget"

    # Verify audit file was written
    assert audit_path.exists()
    lines = audit_path.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 3


def test_memory_forget_by_namespace(tmp_path: Path) -> None:
    """Test forgetting all entries in a namespace."""
    state: dict = {}
    memory = MemoryStore(state)

    # Write entries in namespace
    memory.write("prospect", "note1", {"data": "a"}, namespace="company1")
    memory.write("prospect", "note2", {"data": "b"}, namespace="company1")
    memory.write("prospect", "note3", {"data": "c"}, namespace="company2")

    # Forget company1 namespace
    result = memory.forget(scope="prospect", namespace="company1")
    assert result["status"] == "forgotten"
    assert result["count"] == 2

    # Verify company1 entries are gone
    assert memory.read("prospect", "note1", namespace="company1") is None
    assert memory.read("prospect", "note2", namespace="company1") is None

    # Verify company2 entries remain
    assert memory.read("prospect", "note3", namespace="company2") == {"data": "c"}


def test_memory_forget_by_company_or_person(tmp_path: Path) -> None:
    """Test forgetting all entries related to a company or person."""
    state: dict = {}
    memory = MemoryStore(state)

    # Write entries related to companies and people
    memory.write("prospect", "brightcart_research", {"stack": "React"})
    memory.write("prospect", "brightcart_nadia", {"role": "CTO"})
    memory.write("work", "brightcart_pipeline", {"stage": "open"})
    memory.write("prospect", "ledgerloop_research", {"stack": "Django"})

    # Forget all brightcart entries
    result = memory.forget(company="brightcart")
    assert result["status"] == "forgotten"
    assert result["count"] == 3

    # Verify brightcart entries are gone
    assert memory.read("prospect", "brightcart_research") is None
    assert memory.read("prospect", "brightcart_nadia") is None
    assert memory.read("work", "brightcart_pipeline") is None

    # Verify ledgerloop remains
    assert memory.read("prospect", "ledgerloop_research") == {"stack": "Django"}

    # Write person-specific entries
    memory.write("prospect", "nadia_notes", {"contact": "initial"})
    memory.write("business", "nadia_opt_out", {"opted_out": True})

    # Forget all nadia entries
    result = memory.forget(person="nadia")
    assert result["status"] == "forgotten"
    assert result["count"] == 2

    # Verify tombstones in audit
    audit_trail = memory.get_audit_trail(operation="forget")
    nadia_forget = [e for e in audit_trail if e.get("person") == "nadia"][0]
    assert len(nadia_forget["tombstones"]) == 2


def test_memory_list_keys(tmp_path: Path) -> None:
    """Test listing memory keys."""
    state: dict = {}
    memory = MemoryStore(state)

    memory.write("prospect", "key1", {"a": 1})
    memory.write("prospect", "key2", {"b": 2}, namespace="ns1")
    memory.write("work", "key3", {"c": 3})

    # List all keys
    all_keys = memory.list_keys()
    assert "prospect" in all_keys
    assert "work" in all_keys
    assert "key1" in all_keys["prospect"]
    assert "ns1:key2" in all_keys["prospect"]
    assert "key3" in all_keys["work"]

    # List keys in specific scope
    prospect_keys = memory.list_keys(scope="prospect")
    assert len(prospect_keys) == 1
    assert "prospect" in prospect_keys

    # List keys in namespace
    ns_keys = memory.list_keys(scope="prospect", namespace="ns1")
    assert "ns1:key2" in ns_keys["prospect"]
    assert "key1" not in ns_keys["prospect"]


def test_memory_audit_filtering(tmp_path: Path) -> None:
    """Test filtering audit trail."""
    state: dict = {}
    memory = MemoryStore(state)

    memory.write("prospect", "key1", {"a": 1})
    memory.replace("prospect", "key1", {"a": 2})
    memory.forget(scope="prospect", key="key1")
    memory.write("work", "key2", {"b": 1})

    # Filter by operation
    writes = memory.get_audit_trail(operation="write")
    assert len(writes) == 2
    assert all(e["operation"] == "write" for e in writes)

    replaces = memory.get_audit_trail(operation="replace")
    assert len(replaces) == 1

    forgets = memory.get_audit_trail(operation="forget")
    assert len(forgets) == 1

    # Filter by scope
    prospect_ops = memory.get_audit_trail(scope="prospect")
    assert len(prospect_ops) == 3  # write, replace, forget

    work_ops = memory.get_audit_trail(scope="work")
    assert len(work_ops) == 1

    # Save audit artifact
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    audit_artifact_path = ARTIFACTS / "memory_audit_demo.json"
    audit_artifact = {
        "total_operations": len(memory.state["memory_audit"]),
        "operations_by_type": {
            "write": len(memory.get_audit_trail(operation="write")),
            "replace": len(memory.get_audit_trail(operation="replace")),
            "forget": len(memory.get_audit_trail(operation="forget")),
        },
        "operations_by_scope": {
            "prospect": len(memory.get_audit_trail(scope="prospect")),
            "work": len(memory.get_audit_trail(scope="work")),
            "business": len(memory.get_audit_trail(scope="business")),
        },
        "sample_audit_entries": memory.state["memory_audit"],
    }
    audit_artifact_path.write_text(json.dumps(audit_artifact, indent=2) + "\n", encoding="utf-8")

    assert audit_artifact_path.exists()
    saved = json.loads(audit_artifact_path.read_text(encoding="utf-8"))
    assert saved["total_operations"] == 4
    assert saved["operations_by_type"]["write"] == 2
    assert saved["operations_by_type"]["replace"] == 1
    assert saved["operations_by_type"]["forget"] == 1
