"""Fail-loud checks for the owner, product, and agent registries."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator


class RegistryError(ValueError):
    """Raised when a registry entry is missing, invalid, or out of sync."""


RULE_LINE = re.compile(r"^(\d+)\.\s+(.+)$")
SCOPE_LINE = re.compile(r"^\s+-\s+Scope:\s+(business|product|agent)\s*$")
OWNER_LINE = re.compile(r"^\s+-\s+Owner:\s+(.+)$")


def _read_json(path: Path) -> Any:
    if not path.exists():
        raise RegistryError(f"missing registry file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RegistryError(f"invalid JSON in {path}: {exc}") from exc


def _schema(root: Path, name: str) -> dict[str, Any]:
    return _read_json(root / "registries" / "schemas" / name)


def _validate(instance: Any, schema: dict[str, Any], label: str) -> None:
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(instance), key=lambda err: list(err.path))
    if not errors:
        return
    details = "; ".join(
        f"{label}: {'/'.join(str(part) for part in error.path) or '<root>'}: {error.message}"
        for error in errors
    )
    raise RegistryError(details)


def parse_rules_md(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        raise RegistryError(f"missing rules document: {path}")
    rules: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        match = RULE_LINE.match(raw)
        if match:
            if current:
                rules.append(current)
            current = {"number": match.group(1), "text": match.group(2).strip()}
            continue
        if current is None:
            continue
        owner = OWNER_LINE.match(raw)
        if owner:
            current["owner"] = owner.group(1).strip()
            continue
        scope = SCOPE_LINE.match(raw)
        if scope:
            current["scope"] = scope.group(1)
    if current:
        rules.append(current)
    if not rules:
        raise RegistryError(f"{path} has no numbered owner rules")
    for rule in rules:
        missing = [field for field in ("owner", "scope") if field not in rule]
        if missing:
            raise RegistryError(f"{path} rule {rule['number']} is missing {', '.join(missing)}")
    return rules


def _rule_ids(owner: dict[str, Any]) -> set[str]:
    ids = [rule["id"] for rule in owner["rules"]]
    if len(ids) != len(set(ids)):
        raise RegistryError("owner registry has duplicate rule ids")
    numbers = [rule["number"] for rule in owner["rules"]]
    if numbers != list(range(1, 13)):
        raise RegistryError("owner registry rule numbers must be 1 through 12")
    return set(ids)


def _check_rule_refs(rule_ids: list[str], known: set[str], label: str) -> None:
    unknown = [rule_id for rule_id in rule_ids if rule_id not in known]
    if unknown:
        raise RegistryError(f"{label} references unknown rules: {', '.join(unknown)}")


def _check_price(value: Any, label: str) -> None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        raise RegistryError(f"{label} must be a price greater than 0")


def validate_owner(owner: dict[str, Any], schema: dict[str, Any]) -> None:
    _validate(owner, schema, "owner")
    _rule_ids(owner)


def validate_product(offer: dict[str, Any], schema: dict[str, Any], known_rules: set[str] | None = None) -> None:
    _validate(offer, schema, "product")
    _check_price(offer.get("pilot_price_usd"), "pilot_price_usd")
    if known_rules is None:
        return
    for product in offer["products"]:
        _check_rule_refs(product["rule_ids"], known_rules, f"product {product['id']}")


def validate_agent(agent: dict[str, Any], schema: dict[str, Any], known_rules: set[str] | None = None) -> None:
    _validate(agent, schema, f"agent {agent.get('id', '<unknown>')}")
    _check_price(agent.get("daily_budget_usd"), f"agent {agent.get('id', '<unknown>')} daily_budget_usd")
    if known_rules is None:
        return
    _check_rule_refs(agent["rule_ids"], known_rules, f"agent {agent['id']}")


def validate_registries(root: Path) -> dict[str, Any]:
    root = Path(root)
    owner = _read_json(root / "registries" / "owner" / "rules.json")
    offer = _read_json(root / "registries" / "products" / "offer.json")
    agent_dir = root / "registries" / "agents"
    agent_paths = sorted(path for path in agent_dir.glob("*.json"))
    if not agent_paths:
        raise RegistryError(f"no agent registry entries in {agent_dir}")

    validate_owner(owner, _schema(root, "owner.schema.json"))
    known = _rule_ids(owner)
    validate_product(offer, _schema(root, "product.schema.json"), known)

    agents = []
    agent_schema = _schema(root, "agent.schema.json")
    for path in agent_paths:
        agent = _read_json(path)
        validate_agent(agent, agent_schema, known)
        if agent["id"] != path.stem:
            raise RegistryError(f"{path.name} id {agent['id']} does not match the file name")
        agents.append(agent)

    documented = parse_rules_md(root / "RULES.md")
    if len(documented) != len(owner["rules"]):
        raise RegistryError(
            f"RULES.md has {len(documented)} rules and registries/owner/rules.json has {len(owner['rules'])}"
        )
    for doc, stored in zip(documented, owner["rules"], strict=True):
        if int(doc["number"]) != stored["number"] or doc["text"] != stored["text"]:
            raise RegistryError(f"RULES.md rule {doc['number']} does not match the owner registry")
        if doc["owner"] != stored["owner"] or doc["scope"] != stored["scope"]:
            raise RegistryError(f"RULES.md rule {doc['number']} owner or scope does not match the owner registry")

    return {"owner": owner, "offer": offer, "agents": agents}
