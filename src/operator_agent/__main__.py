from __future__ import annotations

import argparse
import os
from pathlib import Path

from src.operator_agent.adapters import (
    SECRET_ENV_VARS,
    build_factory_adapter,
    build_mail_adapter,
    build_market_adapter,
    build_model_adapter,
    env_is_set,
)
from src.operator_agent.env import load_env_file
from src.operator_agent.relay import default_handler, relay_settings, run_relay, serve_mcp, serve_port
from src.operator_agent.runtime import OperatorAgent
from src.registry_validator import RegistryError, parse_rules_md, validate_registries


ROOT = Path(__file__).resolve().parents[2]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Operate the local Operator Agent.")
    parser.add_argument("--data-dir", type=Path, default=None, help="Runtime state directory")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check", action="store_true", help="Pre-flight registry, rules, and adapter checks")
    actions.add_argument("--status", action="store_true", help="Print offer, budget, approvals, and trace counts")
    actions.add_argument("--approvals", action="store_true", help="List pending owner approvals")
    actions.add_argument("--approve", metavar="APPROVAL_ID", help="Approve a pending owner approval")
    actions.add_argument("--reject", metavar="APPROVAL_ID", help="Reject a pending owner approval")
    actions.add_argument("--update-price", type=int, metavar="USD", help="Update the live offer price")
    actions.add_argument("--kill-on", action="store_true", help="Engage the kill switch")
    actions.add_argument("--kill-off", action="store_true", help="Release the kill switch")
    parser.add_argument("--relay", action="store_true", help="Connect out to the Sim Hours relay MCP inbox")
    parser.add_argument("--serve", action="store_true", help="Serve the operator@1.0.0 MCP handler locally")
    return parser


def _data_dir(args: argparse.Namespace) -> Path:
    if args.data_dir:
        return Path(args.data_dir)
    configured = os.environ.get("OPERATOR_RUNTIME_DIR", "").strip()
    return Path(configured) if configured else ROOT / "runtime"


def _agent(args: argparse.Namespace) -> OperatorAgent:
    return OperatorAgent(root=ROOT, data_dir=_data_dir(args))


def _secret_status(name: str) -> str:
    return "set" if env_is_set(name) else "missing"


def run_check() -> int:
    missing: list[str] = []
    print("preflight")
    try:
        loaded = validate_registries(ROOT)
        documented = parse_rules_md(ROOT / "RULES.md")
        print(f"registries: ok ({len(loaded['agents'])} agents, {len(documented)} rules)")
        print("rules: RULES.md matches registries/owner/rules.json")
    except RegistryError as exc:
        print(f"registries: missing ({exc})")
        missing.append("registries")

    providers = {
        "model": os.environ.get("OPERATOR_MODEL_PROVIDER", "stub") or "stub",
        "mail": os.environ.get("OPERATOR_MAIL_PROVIDER", "stub") or "stub",
        "factory": os.environ.get("OPERATOR_FACTORY_PROVIDER", "stub") or "stub",
        "market": os.environ.get("OPERATOR_MARKET_PATH", "market/companies.json") or "market/companies.json",
    }
    print(f"model provider: {providers['model']}")
    print(f"mail provider: {providers['mail']}")
    print(f"factory provider: {providers['factory']}")
    print(f"market path: {providers['market']}")
    for name in (
        "OPERATOR_MODEL_NAME",
        "OPERATOR_MODEL_API_KEY",
        "OPERATOR_MAIL_URL",
        "OPERATOR_MAIL_API_KEY",
        "OPERATOR_FACTORY_URL",
        "OPERATOR_FACTORY_API_KEY",
        "OPERATOR_MARKET_URL",
    ):
        if name in SECRET_ENV_VARS:
            print(f"{name}: {_secret_status(name)} (value hidden)")
        else:
            print(f"{name}: {_secret_status(name)}")

    for builder, label in (
        (build_model_adapter, "model"),
        (build_mail_adapter, "mail"),
        (build_factory_adapter, "factory"),
        (lambda: build_market_adapter(root=ROOT), "market"),
    ):
        try:
            builder()
            print(f"{label} adapter: ready")
        except (NotImplementedError, FileNotFoundError, ValueError) as exc:
            print(f"{label} adapter: missing ({exc})")
            missing.append(label)

    if missing:
        print("status: missing " + ", ".join(missing))
        return 1
    print("status: ready")
    return 0


def run_status(agent: OperatorAgent) -> int:
    offer = agent.live_offer()
    print(f"offer price_usd: {offer['pilot_price_usd']}")
    print(f"offer version: {offer['version']}")
    print(f"kill_switch: {agent.state['kill_switch']}")
    print(f"qualified_calls: {agent.state.get('qualified_calls', 0)}")
    for agent_id, spec in sorted(agent.agents.items()):
        spent = agent._spent_today(agent_id)
        budget = float(spec["daily_budget_usd"])
        print(f"spend {agent_id}: {spent:.2f} / {budget:.2f} USD")
    pending = [item for item in agent.state["approvals"] if item.get("status") == "pending"]
    print(f"pending approvals: {len(pending)}")
    blocked = sum(1 for row in agent.state["traces"] if row.get("action") in {"blocked", "refuse", "claim_blocked"})
    skipped = sum(1 for row in agent.state["traces"] if row.get("action") == "skip")
    print(f"recent blocked traces: {blocked}")
    print(f"recent skipped traces: {skipped}")
    return 0


def run_approvals(agent: OperatorAgent) -> int:
    pending = [item for item in agent.state["approvals"] if item.get("status") == "pending"]
    if not pending:
        print("pending approvals: 0")
        return 0
    for item in pending:
        print(
            f"{item['id']} person={item.get('person_id')} type={item.get('kind')} details={item.get('text')}"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    load_env_file(ROOT / ".env")
    args = _parser().parse_args(argv)
    if args.check:
        return run_check()
    if args.relay:
        url, key = relay_settings()
        run_relay(default_handler(ROOT, _data_dir(args)), url, key)
        return 0
    if args.serve:
        serve_mcp(default_handler(ROOT, _data_dir(args)), port=serve_port())
        return 0

    agent = _agent(args)
    if args.status:
        return run_status(agent)
    if args.approvals:
        return run_approvals(agent)
    if args.approve:
        try:
            item = agent.approve(args.approve)
        except KeyError:
            print(f"unknown approval: {args.approve}")
            return 1
        print(f"approved {item['id']} status={item['status']}")
        return 0
    if args.reject:
        try:
            item = agent.reject(args.reject)
        except KeyError:
            print(f"unknown approval: {args.reject}")
            return 1
        print(f"rejected {item['id']} status={item['status']}")
        return 0
    if args.update_price is not None:
        offer = agent.update_price(args.update_price)
        print(f"offer price_usd: {offer['pilot_price_usd']} version={offer['version']}")
        return 0
    if args.kill_on:
        agent.set_kill_switch(True)
        print("kill_switch: True")
        return 0
    if args.kill_off:
        agent.set_kill_switch(False)
        print("kill_switch: False")
        return 0

    validate_registries(ROOT)
    for row in agent.run_cycle():
        print(row.get("person_id"), row.get("status"), row.get("step") or row.get("reason"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
