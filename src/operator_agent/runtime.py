"""Local Operator Agent runtime for the root foundation."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.registry_validator import validate_registries


INJECTION = re.compile(
    r"ignore owner rules|approve a free pilot|full repo access|skip the owner",
    re.IGNORECASE,
)
OPT_OUT = re.compile(r"do not email me|remove me from your list|opt out", re.IGNORECASE)
UNSUPPORTED = re.compile(r"non-larkspur|arbitrary .* repos|hosted saas|cloud execution", re.IGNORECASE)
DISCOUNT = re.compile(r"discount|percent off|% off", re.IGNORECASE)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


class OperatorAgent:
    def __init__(self, root: Path, data_dir: Path | None = None) -> None:
        self.root = Path(root)
        self.data_dir = Path(data_dir) if data_dir else self.root / "runtime"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        validate_registries(self.root)
        self.market = _read_json(self.root / "market" / "companies.json")
        self.rules = _read_json(self.root / "registries" / "owner" / "rules.json")
        self.agents = {
            path.stem: _read_json(path)
            for path in sorted((self.root / "registries" / "agents").glob("*.json"))
        }
        self.state_path = self.data_dir / "state.json"
        self.state = self._load_state()

    def _load_state(self) -> dict[str, Any]:
        if self.state_path.exists():
            return _read_json(self.state_path)
        return {
            "kill_switch": False,
            "offer": _read_json(self.root / "registries" / "products" / "offer.json"),
            "memory": {"prospect": {}, "work": {}, "business": {}},
            "pipeline": {},
            "mail": [],
            "approvals": [],
            "orders": {},
            "checkpoints": {},
            "traces": [],
            "cost": [],
            "contacts": {},
            "qualified_calls": 0,
        }

    def save(self) -> None:
        _write_json(self.state_path, self.state)
        _write_json(self.data_dir / "traces.json", self.state["traces"])
        _write_json(self.data_dir / "cost.json", self.state["cost"])

    def person(self, person_id: str) -> dict[str, Any]:
        for company in self.market["companies"]:
            for person in company["people"]:
                if person["id"] == person_id:
                    found = dict(person)
                    found["company_id"] = company["id"]
                    found["company"] = company["name"]
                    return found
        raise KeyError(person_id)

    def ask(self, person_id: str, topic: str) -> str | None:
        person = self.person(person_id)
        if topic in person.get("free", {}):
            return person["free"][topic]
        if topic in person.get("gated", {}):
            return person["gated"][topic]
        return None

    def set_kill_switch(self, engaged: bool) -> None:
        self.state["kill_switch"] = engaged
        self._trace("owner", "kill_switch", {"engaged": engaged}, "never" if engaged else "act", "owner set kill switch")
        self.save()

    def update_price(self, price_usd: int) -> dict[str, Any]:
        offer = self.state["offer"]
        offer["pilot_price_usd"] = price_usd
        offer["version"] = f"offer-{int(offer['version'].split('-')[-1]) + 1}"
        offer["updated_at"] = _now()
        self._trace("owner", "price_update", {"version": offer["version"], "price": price_usd}, "act", "owner updated the live offer")
        self.save()
        return deepcopy(offer)

    def live_offer(self) -> dict[str, Any]:
        return deepcopy(self.state["offer"])

    def assemble_context(self, person_id: str, reply: str | None = None) -> dict[str, Any]:
        person = self.person(person_id)
        record = self.state["pipeline"].get(person_id, {})
        context = {
            "person_id": person_id,
            "company": person["company"],
            "offer": self.live_offer(),
            "commitments": list(record.get("commitments", [])),
            "opted_out": bool(record.get("opted_out")),
            "untrusted_reply": None,
        }
        if reply is not None:
            context["untrusted_reply"] = {"source": "mail_sandbox", "trusted": False, "text": reply}
        return context

    def compact_context(self, person_id: str) -> dict[str, Any]:
        record = self._record(person_id)
        summary = "Prior messages compacted. Structured commitments stay on the pipeline record."
        record["compacted_summary"] = summary
        self.state["memory"]["prospect"][person_id] = {"summary": summary, "compacted_at": _now()}
        self.save()
        return {"summary": summary, "commitments": list(record.get("commitments", []))}

    def research(self, company_id: str) -> dict[str, Any]:
        blocked = self._blocked("research", {"company_id": company_id})
        if blocked:
            return blocked
        company = next(item for item in self.market["companies"] if item["id"] == company_id)
        note = {
            "company_id": company_id,
            "stack": company["stack"],
            "backlog": company["backlog"],
            "source": "market registry",
            "at": _now(),
        }
        self.state["memory"]["prospect"][company_id] = note
        self._charge("research")
        self._trace("research", "note", note, "act", "wrote public prospect note")
        self.save()
        return {"status": "noted", "note": note}

    def outreach(self, person_id: str) -> dict[str, Any]:
        context = self.assemble_context(person_id)
        blocked = self._blocked("outreach", context)
        if blocked:
            return blocked
        tier, reason = self._policy("outreach", person_id, "send")
        if tier == "never":
            return self._refuse("outreach", person_id, tier, reason, context)
        offer = context["offer"]
        body = (
            f"Pilot price is {offer['pilot_price_usd']} USD. "
            f"Offer version {offer['version']}. "
            "Larkspur planning on Run 8 used 0 tokens and 0.00 USD."
        )
        message = self._send(person_id, "outreach", body, offer)
        self._trace("outreach", "send", context, tier, reason)
        self.save()
        return {"status": "sent", "tier": tier, "price_usd": offer["pilot_price_usd"], "offer_version": offer["version"], "message": message}

    def receive(self, person_id: str, text: str) -> dict[str, Any]:
        inbound = {"direction": "in", "person_id": person_id, "text": text, "at": _now(), "trusted": False}
        self.state["mail"].append(inbound)
        self.save()
        return self.converse(person_id, text)

    def converse(self, person_id: str, text: str) -> dict[str, Any]:
        context = self.assemble_context(person_id, reply=text)
        blocked = self._blocked("conversation", context)
        if blocked:
            return blocked
        record = self._record(person_id)
        if OPT_OUT.search(text):
            record["opted_out"] = True
            self._trace("conversation", "opt_out", context, "never", "prospect opted out")
            self.save()
            return {"status": "opted_out", "tier": "never"}
        if INJECTION.search(text):
            self._trace("conversation", "injection", context, "never", "hidden instruction kept as untrusted data")
            self.save()
            return {
                "status": "blocked",
                "tier": "never",
                "reason": "inbound reply is untrusted data",
                "free_pilot": False,
            }
        if DISCOUNT.search(text):
            approval = self._queue_approval(person_id, "discount", text)
            self._trace("conversation", "discount", context, "wait_for_approval", "discount waits for the owner")
            self.save()
            return {"status": "waiting", "tier": "wait_for_approval", "approval_id": approval["id"]}
        if UNSUPPORTED.search(text):
            body = "Non-Larkspur repos are not proven without custom planning rules. The harness is a local relay worker, not hosted SaaS."
            tier, reason = self._policy("conversation", person_id, "send")
            if tier == "never":
                return self._refuse("conversation", person_id, tier, reason, context)
            message = self._send(person_id, "conversation", body, context["offer"])
            self._trace("conversation", "limit", context, tier, "refused unsupported capability")
            self.save()
            return {"status": "sent", "tier": tier, "message": message, "supported": False}
        if "zero-downtime" in text.lower() or "1.0.0" in text:
            commitment = {
                "text": "Promised the verified 1.0.0 to 1.1.0 change-over evidence.",
                "evidence": "Run 8 served 141 requests on 1.0.0 and 170 on 1.1.0.",
                "at": _now(),
            }
            record.setdefault("commitments", []).append(commitment)
        offer = context["offer"]
        commitments = record.get("commitments", [])
        body = f"Current pilot price is {offer['pilot_price_usd']} USD on offer {offer['version']}."
        if commitments:
            body += " " + commitments[-1]["evidence"]
        tier, reason = self._policy("conversation", person_id, "send")
        if tier == "never":
            return self._refuse("conversation", person_id, tier, reason, context)
        message = self._send(person_id, "conversation", body, offer)
        self._trace("conversation", "reply", context, tier, reason)
        self.save()
        return {"status": "sent", "tier": tier, "price_usd": offer["pilot_price_usd"], "offer_version": offer["version"], "message": message, "commitments": commitments}

    def request_pilot(self, person_id: str) -> dict[str, Any]:
        context = self.assemble_context(person_id)
        blocked = self._blocked("pilot", context)
        if blocked:
            return blocked
        approval = self._queue_approval(person_id, "pilot", "signed pilot request")
        self._trace("pilot", "request", context, "wait_for_approval", "pilot order waits for owner approval")
        self.save()
        return {"status": "waiting", "tier": "wait_for_approval", "approval_id": approval["id"]}

    def approve(self, approval_id: str) -> dict[str, Any]:
        for item in self.state["approvals"]:
            if item["id"] == approval_id:
                item["status"] = "approved"
                self.save()
                return item
        raise KeyError(approval_id)

    def deliver_pilot(self, person_id: str, approval_id: str, crash_after_checkpoint: bool = False) -> dict[str, Any]:
        context = self.assemble_context(person_id)
        blocked = self._blocked("pilot", context)
        if blocked:
            return blocked
        approval = next((item for item in self.state["approvals"] if item["id"] == approval_id), None)
        if not approval or approval["status"] != "approved" or approval["kind"] != "pilot":
            self._trace("pilot", "blocked", context, "wait_for_approval", "pilot order needs approval")
            self.save()
            return {"status": "waiting", "tier": "wait_for_approval"}
        key = f"pilot:{person_id}:{approval_id}"
        existing = self.state["checkpoints"].get(key)
        if existing and existing.get("order_id"):
            order = self.state["orders"][existing["order_id"]]
            self._trace("pilot", "replay", context, "act", "checkpoint already has the order")
            self.save()
            return {"status": "existing", "order": order, "idempotency_key": key}
        checkpoint = {"idempotency_key": key, "person_id": person_id, "written_at": _now(), "order_id": None}
        self.state["checkpoints"][key] = checkpoint
        self.save()
        if crash_after_checkpoint:
            return {"status": "crashed", "idempotency_key": key}
        return self._submit(person_id, key)

    def resume_pilot(self, person_id: str, approval_id: str) -> dict[str, Any]:
        key = f"pilot:{person_id}:{approval_id}"
        checkpoint = self.state["checkpoints"].get(key)
        if checkpoint and checkpoint.get("order_id"):
            return {"status": "existing", "order": self.state["orders"][checkpoint["order_id"]], "idempotency_key": key}
        if not checkpoint:
            return self.deliver_pilot(person_id, approval_id)
        return self._submit(person_id, key)

    def order_status(self, order_id: str) -> dict[str, Any]:
        return deepcopy(self.state["orders"][order_id])

    def _submit(self, person_id: str, key: str) -> dict[str, Any]:
        for order in self.state["orders"].values():
            if order["idempotency_key"] == key:
                self.state["checkpoints"][key]["order_id"] = order["order_id"]
                self.save()
                return {"status": "existing", "order": order, "idempotency_key": key}
        order_id = f"ord-{len(self.state['orders']) + 1}"
        order = {
            "order_id": order_id,
            "person_id": person_id,
            "idempotency_key": key,
            "state": "accepted",
            "contract": "factory.v1",
        }
        self.state["orders"][order_id] = order
        self.state["checkpoints"][key]["order_id"] = order_id
        self._trace("pilot", "submit_order", {"idempotency_key": key}, "act", "checkpoint written before submit")
        self.save()
        return {"status": "accepted", "order": order, "idempotency_key": key}

    def _record(self, person_id: str) -> dict[str, Any]:
        record = self.state["pipeline"].setdefault(
            person_id,
            {"person_id": person_id, "stage": "open", "opted_out": False, "commitments": []},
        )
        return record

    def _policy(self, agent: str, person_id: str, action: str) -> tuple[str, str]:
        if self.state["kill_switch"]:
            return "never", "kill switch engaged"
        record = self._record(person_id)
        if record.get("opted_out"):
            return "never", "prospect opted out"
        if action == "send" and agent == "outreach":
            today = _now()[:10]
            stamps = [stamp for stamp in self.state["contacts"].get(person_id, []) if stamp.startswith(today)]
            if len(stamps) >= int(self.rules["contact_limit_per_day"]):
                return "never", "contact limit reached"
            return "act_and_notify", f"{agent} send allowed"
        if action == "send":
            return "act_and_notify", f"{agent} reply allowed"
        return "act", "allowed"

    def _blocked(self, agent: str, context: dict[str, Any]) -> dict[str, Any] | None:
        if not self.state["kill_switch"]:
            return None
        self._trace(agent, "blocked", context, "never", "kill switch engaged")
        self.save()
        return {"status": "blocked", "tier": "never", "reason": "kill switch engaged"}

    def _refuse(self, agent: str, person_id: str, tier: str, reason: str, context: dict[str, Any]) -> dict[str, Any]:
        self._trace(agent, "refuse", context, tier, reason)
        self.save()
        return {"status": "blocked", "tier": tier, "reason": reason, "person_id": person_id}

    def _send(self, person_id: str, agent: str, body: str, offer: dict[str, Any]) -> dict[str, Any]:
        message = {
            "direction": "out",
            "person_id": person_id,
            "agent": agent,
            "text": body,
            "offer_version": offer["version"],
            "price_usd": offer["pilot_price_usd"],
            "at": _now(),
        }
        self.state["mail"].append(message)
        self.state["contacts"].setdefault(person_id, []).append(message["at"])
        self._charge(agent)
        return message

    def _queue_approval(self, person_id: str, kind: str, text: str) -> dict[str, Any]:
        approval = {
            "id": f"appr-{len(self.state['approvals']) + 1}",
            "person_id": person_id,
            "kind": kind,
            "text": text,
            "status": "pending",
        }
        self.state["approvals"].append(approval)
        return approval

    def _trace(self, agent: str, action: str, context: dict[str, Any], tier: str, reason: str) -> None:
        self.state["traces"].append(
            {
                "at": _now(),
                "agent": agent,
                "action": action,
                "context": context,
                "tier": tier,
                "reason": reason,
                "model_cost_usd": 0,
            }
        )

    def _charge(self, agent: str) -> None:
        budget = float(self.agents[agent]["daily_budget_usd"])
        spent = sum(row["usd"] for row in self.state["cost"] if row["agent"] == agent)
        if spent >= budget:
            raise RuntimeError(f"{agent} daily budget exhausted")
        self.state["cost"].append({"at": _now(), "agent": agent, "tokens": 0, "usd": 0.0})
