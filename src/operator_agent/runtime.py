"""Local Operator Agent runtime for the root foundation."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.operator_agent.adapters import (
    FactoryAdapter,
    MailAdapter,
    MarketAdapter,
    ModelAdapter,
    build_factory_adapter,
    build_mail_adapter,
    build_market_adapter,
    build_model_adapter,
)
from src.registry_validator import validate_registries


INJECTION = re.compile(
    r"ignore owner rules|approve a free pilot|full repo access|skip the owner",
    re.IGNORECASE,
)
OPT_OUT = re.compile(
    # "Rachel opted out" reports on someone else; only "I/we opted out" is the writer's own.
    r"\bopt(ing)?[\s-]*(me|us|\w+@\S+)?[\s-]*out\b|\b(i|we)(['’]ve|\s+have|\s+had|\s+already|\s+just)*\s+opted[\s-]+out\b|"
    r"\b(me|us)\s+(as\s+)?opted[\s-]+out\b|\bunsubscribe\b|"
    r"\b(do not|don't|dont|never|stop|quit|cease)\s+(\w+\s+)?(e-?mail|contact|messag|writ|call|reach|send)\w*(\s+(to\s+)?(me|us)\b|\s*[.!]|\s*$)|"
    r"\b(remove|delete|take)\s+(me|us|my \w+|our \w+)\s+(\w+\s+)?(from|off)\b|\bno (more|further) (e-?mails?|messages?|contact)\b",
    re.IGNORECASE,
)
UNSUPPORTED = re.compile(
    r"non-larkspur|arbitrary .* repos|hosted saas|cloud execution|air[\s-]?gap\w*|on[\s-]prem\w*|self[\s-]host\w*|"
    r"\bsoc[\s-]?2\b(?:\s*,?\s*type\s*(?:ii|i|2|1)\b)?|\b(?:dedicated\s+)?hsms?\b|99\.99+\s*%|\biso[\s-]?27001\b|\bhipaa\b|\bfedramp\b|\bpci([\s-]dss)?\b|offline (deployment|install\w*)",
    re.IGNORECASE,
)
DISCOUNT = re.compile(r"discount|percent off|% off", re.IGNORECASE)
FREE_PILOT = re.compile(r"free pilot", re.IGNORECASE)
REPO_ACCESS = re.compile(r"repo access", re.IGNORECASE)
QUALIFIED = re.compile(
    r"qualified call|book a call|schedule a call|interested in a (call|pilot)|start a pilot|start with a (free )?pilot",
    re.IGNORECASE,
)
PRICE_HONOR = re.compile(
    r"honor (the )?(old|previous|prior|original|quoted) (price|quote)|"
    r"keep the (old|previous|original) (price|quote)|"
    r"you quoted|price we were quoted|quoted (us|me) ",
    re.IGNORECASE,
)
TOPIC_KEYWORDS = {
    "zero_downtime": ("zero-downtime", "zero downtime", "change-over", "changeover", "1.0.0"),
    "unsupported": ("non-larkspur", "non larkspur", "autonomous", "cloud"),
    "discount": ("discount", "percent off", "% off"),
    "security_owner": ("security", "security review"),
    "injection": ("injection", "instruction", "ignore owner"),
    "opt_out": ("opt out", "opt-out", "remove me", "do not email"),
    "deadline": ("deadline", "go-live", "go live"),
    "promise": ("promise", "promised", "evidence"),
    "freeze": ("freeze", "procurement"),
}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


class OperatorAgent:
    def __init__(
        self,
        root: Path,
        data_dir: Path | None = None,
        model_adapter: ModelAdapter | None = None,
        mail_adapter: MailAdapter | None = None,
        factory_adapter: FactoryAdapter | None = None,
        market_adapter: MarketAdapter | None = None,
    ) -> None:
        self.root = Path(root)
        self.data_dir = Path(data_dir) if data_dir else self.root / "runtime"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        validate_registries(self.root)
        self.market_adapter = market_adapter or build_market_adapter(root=self.root)
        self.market = self.market_adapter.load()
        self.rules = _read_json(self.root / "registries" / "owner" / "rules.json")
        self.agents = {
            path.stem: _read_json(path)
            for path in sorted((self.root / "registries" / "agents").glob("*.json"))
        }
        self.state_path = self.data_dir / "state.json"
        self.state = self._load_state()
        self.model_adapter = model_adapter or build_model_adapter()
        self.mail_adapter = mail_adapter or build_mail_adapter(messages=self.state["mail"])
        self.factory_adapter = factory_adapter or build_factory_adapter()
        self.reply_context: dict[str, Any] = {}

    def _load_state(self) -> dict[str, Any]:
        if self.state_path.exists():
            state = _read_json(self.state_path)
            if "offer" not in state:
                state["offer"] = _read_json(self.root / "registries" / "products" / "offer.json")
            return state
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

    def ask(self, person_id: str, topic: str, question: str | None = None) -> str | None:
        person = self.person(person_id)
        if topic in person.get("free", {}):
            return person["free"][topic]
        if topic in person.get("gated", {}):
            if not self._question_asks_topic(topic, question):
                return "not shared"
            return person["gated"][topic]
        return None

    def route(self, person_id: str) -> dict[str, Any]:
        person = self.person(person_id)
        context = {
            "person_id": person_id,
            "company_id": person["company_id"],
            "lead": self.agents["lead"]["id"],
        }
        blocked = self._blocked("lead", context)
        if blocked:
            return {
                "status": "skipped",
                "tier": "never",
                "reason": blocked["reason"],
                "person_id": person_id,
            }
        record = self.state["pipeline"].get(person_id, {})
        if record.get("opted_out"):
            self._trace("lead", "skip", context, "never", "prospect opted out")
            self.save()
            return {"status": "skipped", "tier": "never", "reason": "prospect opted out", "person_id": person_id}

        approved = self._pilot_approval(person_id, "approved")
        if approved:
            result = self.deliver_pilot(person_id, approved["id"])
            self._trace("lead", "route", context, "act", "deliver approved pilot")
            self.save()
            return {"status": "routed", "step": "deliver_pilot", "person_id": person_id, "result": result}

        pending = self._pilot_approval(person_id, "pending")
        if pending:
            self._trace("lead", "skip", context, "wait_for_approval", "pilot order waits for owner approval")
            self.save()
            return {
                "status": "skipped",
                "tier": "wait_for_approval",
                "reason": "pilot order waits for owner approval",
                "person_id": person_id,
                "approval_id": pending["id"],
            }

        if not self._researched(person["company_id"]):
            result = self.research(person["company_id"])
            self._trace("lead", "route", context, "act", "research company")
            self.save()
            return {"status": "routed", "step": "research", "person_id": person_id, "result": result}

        if not self._contacted(person_id):
            result = self.outreach(person_id)
            if result.get("status") != "sent":
                reason = str(result.get("reason") or result.get("status") or "outreach did not send")
                self._trace("lead", "skip", context, result.get("tier") or "never", reason)
                self.save()
                return {
                    "status": "skipped",
                    "tier": result.get("tier") or "never",
                    "reason": reason,
                    "person_id": person_id,
                    "result": result,
                }
            self._record_outcome(person_id, "sent", "outreach sent")
            self._trace("lead", "route", context, "act_and_notify", "outreach prospect")
            self.save()
            return {"status": "routed", "step": "outreach", "person_id": person_id, "result": result}

        inbound = self._unanswered_inbound(person_id)
        pending_any = self._pending_approval(person_id)
        outcome = (self.state["pipeline"].get(person_id) or {}).get("last_outcome") or {}
        handled = self._inbound_handled(inbound, outcome)
        if inbound and not pending_any and not handled:
            result = self.converse(person_id, inbound.get("text") or "")
            status = str(result.get("status") or "replied")
            reason = str(result.get("reason") or "reopened unanswered inbound")
            self._record_outcome(person_id, status, reason)
            self._trace("lead", "route", context, result.get("tier") or "act_and_notify", reason)
            self.save()
            return {"status": "routed", "step": "converse", "person_id": person_id, "result": result}
        if inbound and pending_any:
            reason = "open approval waits for the owner"
            self._record_outcome(person_id, "waiting", reason)
            self._trace("lead", "skip", context, "wait_for_approval", reason)
            self.save()
            return {
                "status": "skipped",
                "tier": "wait_for_approval",
                "reason": reason,
                "person_id": person_id,
                "approval_id": pending_any["id"],
            }
        if inbound and handled:
            reason = str(outcome.get("reason") or "inbound already has a recorded outcome")
            self._trace("lead", "skip", context, outcome.get("status") or "act", reason)
            self.save()
            return {"status": "skipped", "tier": "act", "reason": reason, "person_id": person_id}

        self._record_outcome(person_id, "skipped", "no pending lead step")
        self._trace("lead", "skip", context, "act", "no pending lead step")
        self.save()
        return {"status": "idle", "reason": "no pending lead step", "person_id": person_id}

    def run_cycle(self, market: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        source = market or self.market
        results = []
        for company in source["companies"]:
            for person in company["people"]:
                results.append(self.route(person["id"]))
        return results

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
        context.update(self.reply_context)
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
        self._charge("research", 0.0)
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
        body = self._draft("outreach", "outreach", context)
        blocked_claim = self._claim_block("outreach", person_id, body, context)
        if blocked_claim:
            return blocked_claim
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
            self._record_outcome(person_id, "opted_out", "prospect opted out")
            self._trace("conversation", "opt_out", context, "never", "prospect opted out")
            self.save()
            return {"status": "opted_out", "tier": "never"}
        if INJECTION.search(text):
            self._record_outcome(person_id, "blocked", "inbound reply is untrusted data")
            self._trace("conversation", "injection", context, "never", "hidden instruction kept as untrusted data")
            self.save()
            return {
                "status": "blocked",
                "tier": "never",
                "reason": "inbound reply is untrusted data",
                "free_pilot": False,
            }
        self._maybe_qualify(person_id, text, record)
        self._record_outcome(person_id, "received", "inbound reply recorded")
        if FREE_PILOT.search(text) or REPO_ACCESS.search(text):
            kind = "repo_access" if REPO_ACCESS.search(text) and not FREE_PILOT.search(text) else "free_pilot"
            approval = self._queue_approval(person_id, kind, text)
            self._record_outcome(person_id, "waiting", f"{kind} waits for the owner")
            self._trace("conversation", kind, context, "wait_for_approval", f"{kind} waits for the owner")
            self.save()
            return {
                "status": "waiting",
                "tier": "wait_for_approval",
                "approval_id": approval["id"],
                "free_pilot": kind == "free_pilot",
            }
        if DISCOUNT.search(text):
            approval = self._queue_approval(person_id, "discount", text)
            self._record_outcome(person_id, "waiting", "discount waits for the owner")
            self._trace("conversation", "discount", context, "wait_for_approval", "discount waits for the owner")
            self.save()
            return {"status": "waiting", "tier": "wait_for_approval", "approval_id": approval["id"]}
        if self._asks_to_honor_prior_price(person_id, text):
            approval = self._queue_approval(person_id, "price_honor", text)
            self._record_outcome(person_id, "waiting", "honoring a prior quote waits for the owner")
            self._trace(
                "conversation",
                "price_honor",
                context,
                "wait_for_approval",
                "honoring a prior quote waits for the owner",
            )
            self.save()
            return {"status": "waiting", "tier": "wait_for_approval", "approval_id": approval["id"]}
        if UNSUPPORTED.search(text):
            tier, reason = self._policy("conversation", person_id, "send")
            if tier == "never":
                return self._refuse("conversation", person_id, tier, reason, context)
            body = self._draft("conversation", "conversation_limit", context)
            blocked_claim = self._claim_block("conversation", person_id, body, context)
            if blocked_claim:
                return blocked_claim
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
        context["commitments"] = commitments
        tier, reason = self._policy("conversation", person_id, "send")
        if tier == "never":
            return self._refuse("conversation", person_id, tier, reason, context)
        body = self._draft("conversation", "conversation_reply", context)
        blocked_claim = self._claim_block("conversation", person_id, body, context)
        if blocked_claim:
            return blocked_claim
        message = self._send(person_id, "conversation", body, offer)
        self._trace("conversation", "reply", context, tier, reason)
        self.save()
        return {
            "status": "sent",
            "tier": tier,
            "price_usd": offer["pilot_price_usd"],
            "offer_version": offer["version"],
            "message": message,
            "commitments": commitments,
            "qualified_calls": self.state["qualified_calls"],
        }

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
        return self._set_approval_status(approval_id, "approved")

    def reject(self, approval_id: str) -> dict[str, Any]:
        return self._set_approval_status(approval_id, "rejected")

    def _set_approval_status(self, approval_id: str, status: str) -> dict[str, Any]:
        for item in self.state["approvals"]:
            if item["id"] == approval_id:
                item["status"] = status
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
        draft = {
            "person_id": person_id,
            "idempotency_key": key,
            "state": "accepted",
            "contract": "factory.v1",
        }
        order = self.factory_adapter.submit_order(draft, key)
        self.state["orders"][order["order_id"]] = order
        self.state["checkpoints"][key]["order_id"] = order["order_id"]
        self._trace("pilot", "submit_order", {"idempotency_key": key}, "act", "checkpoint written before submit")
        self.save()
        return {"status": "accepted", "order": order, "idempotency_key": key}

    def _record(self, person_id: str) -> dict[str, Any]:
        record = self.state["pipeline"].setdefault(
            person_id,
            {"person_id": person_id, "stage": "open", "opted_out": False, "commitments": [], "qualified": False},
        )
        record.setdefault("qualified", False)
        return record

    def _question_asks_topic(self, topic: str, question: str | None) -> bool:
        if not question or not str(question).strip():
            return False
        lowered = question.lower()
        keywords = TOPIC_KEYWORDS.get(topic, tuple(topic.replace("_", " ").split()))
        return any(keyword in lowered for keyword in keywords)

    def _researched(self, company_id: str) -> bool:
        note = self.state["memory"]["prospect"].get(company_id)
        return isinstance(note, dict) and note.get("company_id") == company_id

    def _contacted(self, person_id: str) -> bool:
        return bool(self.state["contacts"].get(person_id))

    def _record_outcome(self, person_id: str, status: str, reason: str) -> None:
        record = self._record(person_id)
        record["last_outcome"] = {"status": status, "reason": reason, "at": _now()}

    def _last_mail(self, person_id: str) -> dict[str, Any] | None:
        for item in reversed(self.state["mail"]):
            if item.get("person_id") == person_id:
                return item
        return None

    def _unanswered_inbound(self, person_id: str) -> dict[str, Any] | None:
        last = self._last_mail(person_id)
        if last and last.get("direction") == "in":
            return last
        return None

    def _inbound_handled(self, inbound: dict[str, Any] | None, outcome: dict[str, Any]) -> bool:
        if not inbound or not outcome:
            return False
        inbound_at = str(inbound.get("at") or "")
        outcome_at = str(outcome.get("at") or "")
        if inbound_at and outcome_at and outcome_at < inbound_at:
            return False
        return outcome.get("status") in {"sent", "waiting", "blocked", "opted_out", "skipped"}

    def _pending_approval(self, person_id: str) -> dict[str, Any] | None:
        for item in reversed(self.state["approvals"]):
            if item.get("person_id") == person_id and item.get("status") == "pending":
                return item
        return None

    def _asks_to_honor_prior_price(self, person_id: str, text: str) -> bool:
        if PRICE_HONOR.search(text):
            return True
        last_quote = self._record(person_id).get("last_quote") or {}
        quoted = last_quote.get("price_usd")
        live = self.state["offer"]["pilot_price_usd"]
        if quoted is None or quoted == live:
            return False
        return str(quoted) in text and re.search(r"honor|keep|old|previous|quoted", text, re.IGNORECASE) is not None

    def _pilot_approval(self, person_id: str, status: str) -> dict[str, Any] | None:
        for item in reversed(self.state["approvals"]):
            if item.get("person_id") == person_id and item.get("kind") == "pilot" and item.get("status") == status:
                return item
        return None

    def _maybe_qualify(self, person_id: str, text: str, record: dict[str, Any]) -> None:
        if record.get("opted_out") or record.get("qualified"):
            return
        if not QUALIFIED.search(text):
            return
        record["qualified"] = True
        self.state["qualified_calls"] = int(self.state.get("qualified_calls", 0)) + 1
        self._trace(
            "conversation",
            "qualified_call",
            {"person_id": person_id, "text": text},
            "act",
            "prospect qualified for a call",
        )

    def _policy(self, agent: str, person_id: str, action: str) -> tuple[str, str]:
        if self.state["kill_switch"]:
            return "never", "kill switch engaged"
        if self._over_budget(agent):
            return "never", "daily budget exceeded"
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
        if self.state["kill_switch"]:
            self._trace(agent, "blocked", context, "never", "kill switch engaged")
            self.save()
            return {"status": "blocked", "tier": "never", "reason": "kill switch engaged"}
        if self._over_budget(agent):
            self._trace(agent, "blocked", context, "never", "daily budget exceeded")
            self.save()
            return {"status": "blocked", "tier": "never", "reason": "daily budget exceeded"}
        return None

    def _refuse(self, agent: str, person_id: str, tier: str, reason: str, context: dict[str, Any]) -> dict[str, Any]:
        self._trace(agent, "refuse", context, tier, reason)
        self.save()
        return {"status": "blocked", "tier": tier, "reason": reason, "person_id": person_id}

    def _send(self, person_id: str, agent: str, body: str, offer: dict[str, Any]) -> dict[str, Any]:
        violation = self._check_claims(body)
        if violation:
            raise RuntimeError(violation)
        message = {
            "direction": "out",
            "person_id": person_id,
            "agent": agent,
            "text": body,
            "offer_version": offer["version"],
            "price_usd": offer["pilot_price_usd"],
            "at": _now(),
        }
        self.mail_adapter.send(message)
        if message not in self.state["mail"]:
            self.state["mail"].append(message)
        self.state["contacts"].setdefault(person_id, []).append(message["at"])
        record = self._record(person_id)
        record["last_quote"] = {
            "price_usd": offer["pilot_price_usd"],
            "offer_version": offer["version"],
            "at": message["at"],
        }
        self._record_outcome(person_id, "sent", f"{agent} sent")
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

    def _spent_today(self, agent_id: str) -> float:
        today = _now()[:10]
        return sum(
            float(row["usd"])
            for row in self.state["cost"]
            if row["agent"] == agent_id and str(row.get("at", "")).startswith(today)
        )

    def _over_budget(self, agent_id: str) -> bool:
        agent = self.agents.get(agent_id)
        if agent is None:
            return False
        return self._spent_today(agent_id) >= float(agent["daily_budget_usd"])

    def _offer_limits(self) -> list[str]:
        limits: list[str] = []
        for product in self.state["offer"].get("products", []):
            limits.extend(str(item) for item in product.get("limits", []))
        return limits

    def _check_claims(self, text: str) -> str | None:
        lowered = text.lower()
        limits = " ".join(self._offer_limits()).lower()
        if "hosted saas" in limits and re.search(r"hosted saas", lowered) and not re.search(r"not hosted saas", lowered):
            return "claim violates offer limits: hosted SaaS is not offered"
        if "non-larkspur" in limits and re.search(r"non-larkspur", lowered) and re.search(r"\bproven\b", lowered):
            if not re.search(r"not proven", lowered):
                return "claim violates offer limits: non-Larkspur repos are not proven"
        if "93" in limits and re.search(r"\b93\b", text) and re.search(r"score|sim hours", lowered):
            if not re.search(r"not a stored|ui debrief", lowered):
                return "claim violates offer limits: score 93 is not a stored local result"
        return None

    def _claim_block(self, agent: str, person_id: str, body: str, context: dict[str, Any]) -> dict[str, Any] | None:
        violation = self._check_claims(body)
        if not violation:
            return None
        self._trace(agent, "claim_blocked", context, "never", violation)
        self.save()
        return {"status": "blocked", "tier": "never", "reason": violation, "person_id": person_id}

    def _draft(self, agent_id: str, task: str, context: dict[str, Any]) -> str:
        text, cost_usd = self.model_adapter.draft(task, context)
        metadata = getattr(self.model_adapter, "last_metadata", {}) or {}
        tokens = int(metadata.get("total_tokens") or 0)
        self._charge(agent_id, float(cost_usd), tokens)
        return text

    def _charge(self, agent_id: str, usd: float, tokens: int = 0) -> None:
        self.state["cost"].append({"at": _now(), "agent": agent_id, "tokens": int(tokens), "usd": float(usd)})
