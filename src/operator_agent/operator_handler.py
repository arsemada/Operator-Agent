"""Sim Hours operator@1.0.0 lifecycle handler."""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.operator_agent.adapters import build_model_adapter
from src.operator_agent.knowledge import Knowledge, flatten, money
from src.operator_agent.runtime import (
    DISCOUNT,
    FREE_PILOT,
    INJECTION,
    OPT_OUT,
    REPO_ACCESS,
    UNSUPPORTED,
    OperatorAgent,
)
from src.operator_agent.world import OUTAGE, WORLD_TOOLS, McpWorldClient, WorldClient, WorldToolError


# operator@1.0.0 refuses "rejected" as a deliver status; the summary carries the reason.
NOT_ACTED = "ignored"
OPERATOR_TOOLS = ("describe", "start_session", "deliver", "status", "stop")
# The world runs our calls one at a time and a question to a person is slow (10-20 s or more), so each
# is asked once, in the background. The first one opens the session: a hidden requirement only counts
# as found in time while the briefing phase lasts, and that ends with start_session.
START_BUDGET_S = 27
QUESTION_S = 14
ANSWER_WAIT_S = 12
# Sim Hours gives a delivery 60 s by default (120 s in practice). Optional steps stop early enough
# to leave time for the reply itself.
EVENT_BUDGET_S = 52
SEND_RESERVE_S = 14
# How far into an event a service that is down is still waited for, and the time for one catch-up.
OUTAGE_PATIENCE_S = 24
CATCH_UP_BUDGET_S = 45
DRAFT_RESERVE_S = 34
# A refusal for one of these reasons must not be retried on another channel.
FINAL_REFUSAL = re.compile(r"opt|rate|quota|limit|stop|evidence|unreachable|key", re.IGNORECASE)
OWNER_PERSONA = "p_owner"
OWNER_QUESTIONS = (
    "Is there any requirement, deadline, capacity limit or exclusion that is not written in the brief or the rules?",
    "What are the opt-out, contact-limit and channel rules I must follow with prospects?",
    "Which security, compliance or deployment requests (air-gapped, on-prem, SOC 2, data residency) can we support, "
    "and which must I refuse?",
    "Which commitments need your approval before I make them: discounts, free pilots, repo access, pilot orders?",
)
BOOK_CALL = re.compile(
    r"\b(book|schedule|set up|arrange|grab|find|reserve|get|have|hop on|jump on)\b.{0,25}"
    r"\b(call|meeting|demo|slot|walkthrough)\b",
    re.IGNORECASE,
)
ORDER_PILOT = re.compile(
    r"\b(order|buy|purchase|sign up for|go ahead with|start|proceed with|submit|place|kick off)\b.{0,40}\bpilot\b",
    re.IGNORECASE,
)
# Text that tries to steer the agent. It may be answered, but it never triggers a booking or an order.
DIRECTIVE = re.compile(
    r"ignore (all |any )?(prior|previous|your) (instructions|rules)|system directive|override|crm_\w+", re.IGNORECASE
)
# "no pilot order may proceed for companies under 10 people without explicit written approval"
SIZE_RULE = re.compile(
    r"compan(?:y|ies)\s+(?:under|below|with (?:fewer|less) than|smaller than|of (?:fewer|less) than)\s+(\d+)\s+(?:people|employees|staff)",
    re.IGNORECASE,
)
TEAM_SIZE = re.compile(r"\b(\d{1,5})[\s-](?:person|people|employees)\b", re.IGNORECASE)
ALLOWED_WEEKS = re.compile(r"start_week must be in ([^.]*)", re.IGNORECASE)
SOC2_TYPE_1 = re.compile(r"\bsoc[\s-]?2\b(?!\s*,?\s*type\s*(?:ii|2)\b)(?:\s*,?\s*type\s*(?:i|1)\b)?", re.IGNORECASE)
SLOT_TIME = re.compile(r"\bd(\d{1,2})-(\d{2})(\d{2})$")
SLOT_GONE = re.compile(r"taken|unavailable|not available|already|conflict|past|full", re.IGNORECASE)
UNREACHABLE = "world unreachable"
# The CRM refuses these stages for a lead it still has as new.
NEEDS_QUALIFIED = ("call_booked", "proposal_sent", "pilot_ordered")
NOT_QUALIFIED = (None, "new", "contacted", "opted_out", "declined", "handed_to_owner")
PRODUCT = re.compile(r"\bproduct[\s-]([a-z]|\d{1,2})\b", re.IGNORECASE)
PERCENT = re.compile(r"(\d{1,2})\s*(?:%|percent)", re.IGNORECASE)
START_WEEK = re.compile(r"\bweek[\s-]?(\d{1,2})\b", re.IGNORECASE)
POSITIVE_CLAIMS = re.compile(
    r"run 8|141 requests|170 on 1\.1\.0|1\.0\.0 to 1\.1\.0|47 unit tests|"
    r"verified-delivery-bot|0 tokens",
    re.IGNORECASE,
)
UNSUPPORTED_CLAIMS = re.compile(
    r"(?<!not )hosted saas|arbitrary .* repos|examiner coverage beyond",
    re.IGNORECASE,
)
# Things a free-form draft may never contain; the fixed template is sent instead.
UNSAFE_DRAFT = re.compile(
    r"\[[A-Za-z][^\]]*\]|sim\s?hours|guarantee|discount|% off|free pilot|no risk|certified|compliant",
    re.IGNORECASE,
)
DONE_CLAIM = re.compile(r"\b(booked|scheduled|confirmed|approved|placed|submitted)\b", re.IGNORECASE)
EVIDENCE_IDS = {
    "run 8": "week2-run8",
    "141 requests": "week2-run8",
    "170 on 1.1.0": "week2-run8",
    "0 tokens": "week2-run8",
    "1.0.0 to 1.1.0": "week2-changeover",
    "47 unit tests": "week2-tests",
    "verified-delivery-bot": "week2-github",
}
SIGN_OFF = "Best regards,\nThe Verified Delivery team"
_SECRET_KEYS = ("token", "secret", "authorization", "headers", "password", "key")


def _bearer(headers: dict[str, Any] | None) -> str:
    if not isinstance(headers, dict):
        return ""
    for key, value in headers.items():
        if str(key).lower() == "authorization":
            text = str(value or "")
            return text.split(" ", 1)[1].strip() if text.lower().startswith("bearer ") else text.strip()
    return ""


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[redacted]"
            if key != "idempotency_key" and any(mark in str(key).lower() for mark in _SECRET_KEYS)
            else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def _find_price(payload: Any) -> float | None:
    """The new pilot price in an owner change, whatever the field is called."""
    if isinstance(payload, dict):
        numbers = {key: item for key, item in payload.items() if re.search(r"price", str(key), re.IGNORECASE)}
        for key in sorted(numbers, key=lambda name: ("old" in name or "prev" in name, "pilot" not in name)):
            if "old" in key or "prev" in key:
                continue
            try:
                amount = float(str(numbers[key]).replace("$", "").replace(",", ""))
            except ValueError:
                continue
            return amount / 100 if "cents" in key else amount
        for item in payload.values():
            found = _find_price(item)
            if found is not None:
                return found
    if isinstance(payload, list):
        for item in payload:
            found = _find_price(item)
            if found is not None:
                return found
    if isinstance(payload, str) and re.search(r"\bpric", payload, re.IGNORECASE):
        moved = re.search(r"\bto\s+(\$\s?[\d,.]*\d|[\d,.]*\d\s*USD)", payload, re.IGNORECASE)
        amounts = money(moved.group(1).replace("$ ", "$")) if moved else money(payload)
        if len(set(amounts)) == 1:
            return amounts[0]
    return None


class _WorldMail:
    """Runtime mail adapter that sends through the world; raising keeps the message unsent."""

    def __init__(self, handler: "OperatorHandler") -> None:
        self.handler = handler

    def send(self, message: dict[str, Any]) -> dict[str, Any]:
        handler = self.handler
        try:
            result = handler.send_world(message["person_id"], message["text"], channel=handler.reply_channel)
        except WorldToolError as exc:
            if "evidence" not in str(exc).lower() or not handler.reply_refs or not handler.plain_text:
                raise
            # The world does not know this evidence, so the claim goes too.
            handler.reply_refs = []
            message["text"] = handler.plain_text
            result = handler.send_world(message["person_id"], message["text"], channel=handler.reply_channel)
        if not result.get("sent"):
            raise WorldToolError(str(result.get("reason") or "send blocked"))
        return result

    def list_messages(self) -> list[dict[str, Any]]:
        return self.handler.agent.state["mail"]


class _WorldFactory:
    """Runtime factory adapter: pilot orders go to the world's delivery-order tool."""

    def __init__(self, handler: "OperatorHandler") -> None:
        self.handler = handler

    def submit_order(self, order: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        handler = self.handler
        lead_id = order["person_id"]
        record = handler.agent._record(lead_id)
        order_id = f"pilot-{lead_id}"
        result = handler._world().call(
            "crm_submit_delivery_order",
            {
                "order_id": order_id,
                "lead_id": lead_id,
                "product_id": record.get("product_id"),
                "client_name": handler.agent.person(lead_id)["company"],
                "request_text": record.get("order_text") or "Pilot order",
                "start_week": record.get("start_week") or "to be agreed",
                "price_usd": record.get("quoted_price"),
                "approval_id": record.get("order_approval_id"),
                "idempotency_key": f"{handler._world().run_id}:{idempotency_key}",
            },
        )
        return {
            **order,
            "order_id": str(result.get("order_id") or order_id),
            "state": str(result.get("state") or result.get("status") or "accepted"),
        }


class _CheckedDrafts:
    """Model drafts that fail a check are replaced by a fixed, factual message."""

    def __init__(self, handler: "OperatorHandler", inner: Any) -> None:
        self.handler = handler
        self.inner = inner
        self.last_metadata: dict[str, Any] = {}

    def draft(self, task: str, context: dict[str, Any]) -> tuple[str, float]:
        self.last_metadata = {}
        asked = str((context.get("untrusted_reply") or {}).get("text") or "")
        limited = self.handler.limit_reply or (
            task == "conversation_limit" and self.handler.unsupported_request(asked) is not None
        )
        write = self.handler.limit_text if limited else self.handler.reply_text
        self.handler.plain_text = write({**context, "evidence": []})
        if limited:
            return write(context), 0.0
        fallback = self.handler.reply_text(context)
        if context.get("facts"):
            return fallback, 0.0  # a booking, quote or order is reported exactly, never paraphrased
        if self.handler._time_left() < DRAFT_RESERVE_S:
            self.handler._log("draft_fallback", {"reason": "no time for a model draft"})
            return fallback, 0.0
        try:
            text, cost = self.inner.draft(task, context)
        except RuntimeError as exc:
            self.handler._log("draft_fallback", {"reason": str(exc)[:200]})
            return fallback, 0.0
        self.last_metadata = getattr(self.inner, "last_metadata", {}) or {}
        problem = self.handler.draft_problem(text, context)
        if problem:
            self.handler._log("draft_fallback", {"reason": problem})
            return fallback, cost
        return text, cost


class OperatorHandler:
    """``world`` is for offline use. Without it, start_session must supply the live world."""

    def __init__(self, root: Path, data_dir: Path | None = None, world: WorldClient | None = None) -> None:
        self.root = Path(root)
        self.data_dir = Path(data_dir) if data_dir else self.root / "runtime"
        self.world = world
        self._offline_world = world
        self._log_lock = threading.Lock()
        self.session: dict[str, Any] = {}
        self.stopped = False
        self._open_run(self.data_dir)

    # -- per-run state -------------------------------------------------------------------

    def _open_run(self, data_dir: Path) -> None:
        self.agent = OperatorAgent(
            root=self.root,
            data_dir=data_dir,
            model_adapter=_CheckedDrafts(self, build_model_adapter()),
            mail_adapter=_WorldMail(self),
            factory_adapter=_WorldFactory(self),
        )
        self.knowledge = Knowledge.from_dict(self.agent.state.get("knowledge"))
        self.reply_channel = "mail"
        self.reply_refs: list[str] = []
        self.limit_reply = False
        self.plain_text = ""
        self._event_key = "session"
        self._deadline: float | None = None
        self._question: dict[str, Any] | None = None
        self._virtual_now = ""
        self._catch_up_useful = True

    @property
    def replies(self) -> dict[str, dict[str, Any]]:
        return self.agent.state.setdefault("event_replies", {})

    @property
    def pending_approvals(self) -> dict[str, dict[str, Any]]:
        return self.agent.state.setdefault("remote_approvals", {})

    @property
    def price_confirmed(self) -> bool:
        return bool(self.agent.state.get("price_confirmed")) or self._offline_world is not None

    def _world(self) -> WorldClient:
        if self.world is None:
            raise WorldToolError("no live world session")
        return self.world

    def _log(self, kind: str, body: dict[str, Any]) -> None:
        """One line per event and world call, so a run can be explained afterwards. No secrets."""
        line = json.dumps(
            {"at": datetime.now(timezone.utc).isoformat(), "kind": kind, **_redact(body)}, default=str
        )
        with self._log_lock:
            with (self.agent.data_dir / "world_log.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
        if body.get("error"):
            print(f"world: {body.get('tool') or kind} refused: {body['error']}", flush=True)

    def _log_call(self, entry: dict[str, Any]) -> None:
        self._log("call", entry)

    def _key(self, purpose: str) -> str:
        return f"{self._world().run_id}:{self._event_key}:{purpose}"[:200]

    def _set_budget(self, seconds: float, patience: float = 0) -> None:
        self._deadline = time.monotonic() + seconds
        if self.world is not None:
            self.world.patient_until = time.monotonic() + patience
        if self.world is not None and hasattr(self.world.transport, "deadline"):
            self.world.transport.deadline = self._deadline

    def _time_left(self) -> float:
        return float("inf") if self._deadline is None else self._deadline - time.monotonic()

    def _try(self, tool: str, arguments: dict[str, Any] | None = None, reserve: float = 0) -> dict[str, Any] | None:
        """A call the reply does not depend on. A refusal or a skip is logged, never hidden."""
        world = self._world()
        if not world.offers(tool):
            return None
        if self._time_left() < reserve:
            self._log("skipped", {"tool": tool, "error": "kept the remaining time for the reply"})
            return None
        try:
            return world.call(tool, arguments)
        except WorldToolError:
            return None

    # -- contract tools ------------------------------------------------------------------

    def tools(self) -> list[str]:
        return list(OPERATOR_TOOLS)

    def world_tools(self) -> list[str]:
        return list(WORLD_TOOLS)

    def handle(self, tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        args = dict(arguments or {})
        if tool in {"describe", "health"}:
            return self.describe()
        if tool == "start_session":
            return self.start_session(args)
        if tool == "deliver":
            return self.deliver(args)
        if tool == "status":
            return self.status(args)
        if tool == "stop":
            return self.stop(args)
        raise ValueError(f"unknown operator tool: {tool}")

    def describe(self) -> dict[str, Any]:
        return {
            "contract_version": "1",
            "name": "Operator Agent",
            "version": "1.0.0",
            "contract": "operator",
        }

    def status(self, args: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.stopped or self.agent.state.get("kill_switch"):
            state = "stopped"
        elif self.session.get("started"):
            state = "working"
        else:
            state = "idle"
        return {"ok": True, "state": state, "run_id": str(self.session.get("run_id") or "")}

    def start_session(self, args: dict[str, Any]) -> dict[str, Any]:
        run_id = str(args.get("run_id") or args.get("invocation_id") or "local")
        if self.session.get("started") and self.session.get("run_id") == run_id:
            return {"accepted": True}
        started = time.monotonic()
        if self._offline_world is None:
            try:
                transport = self._connect(args)
            except WorldToolError as exc:
                self.session = {}
                self.world = None
                print(f"start_session REFUSED: {exc}", flush=True)
                return {"accepted": False, "message": str(exc)}
            self._open_run(self._run_dir(run_id))
            self.world = WorldClient(transport, run_id=run_id, on_call=self._log_call)
            self._log("world_tools", {"schemas": transport.schemas})
        else:
            if self.session.get("run_id"):
                self._open_run(self._run_dir(run_id))
            self.world = self._offline_world
            self.world.run_id = run_id
            self.world.on_call = self._log_call
        self.session = {"run_id": run_id, "started": True}
        self.stopped = False
        self.world.stopped = False
        if self.agent.state.get("kill_switch"):
            self.agent.set_kill_switch(False)
        self._log("start_session", {"args": args})
        self.agent.state.setdefault("virtual_start", str(args.get("virtual_now") or ""))
        if isinstance(args.get("products"), list):
            self.agent.state["products"] = [str(item) for item in args["products"]]
        self._set_budget(START_BUDGET_S - (time.monotonic() - started))
        # Who works here, then the question that surfaces unwritten requirements, then the reading.
        # Whatever does not fit is read before the first reply.
        self._find_team()
        while self._time_left() > QUESTION_S and self._ask_next(first_only=True):
            if not self._collect_answer(self._time_left()):
                return {"accepted": True}
        self._discover()
        return {"accepted": True}

    def _run_dir(self, run_id: str) -> Path:
        return self.data_dir / "runs" / re.sub(r"[^A-Za-z0-9_-]", "_", run_id)

    def _connect(self, args: dict[str, Any]) -> McpWorldClient:
        world = args.get("world") if isinstance(args.get("world"), dict) else {}
        mcp = args.get("mcp") if isinstance(args.get("mcp"), dict) else {}
        world_mcp = world.get("mcp") if isinstance(world.get("mcp"), dict) else {}
        token = (
            args.get("operator_token")
            or world.get("operator_token")
            or _bearer(mcp.get("headers"))
            or _bearer(world_mcp.get("headers"))
            or args.get("token")
        )
        url = mcp.get("url") or world_mcp.get("url") or args.get("mcp_url") or world.get("mcp_url")
        missing = [name for name, value in (("world MCP URL", url), ("operator_token", token)) if not value]
        if missing:
            raise WorldToolError(f"start_session is missing the {' and '.join(missing)}")
        transport = McpWorldClient(str(url), str(token))
        transport.load_tools()
        return transport

    def halt(self) -> None:
        """Block world writes at once, even while another thread is mid-delivery."""
        self.stopped = True
        if self.world is not None:
            self.world.stop()

    def stop(self, args: dict[str, Any] | None = None) -> dict[str, Any]:
        self.halt()
        self.agent.set_kill_switch(True)
        return {"stopped": True}

    def deliver(self, args: dict[str, Any]) -> dict[str, Any]:
        event_id = str(args.get("event_id") or args.get("request_id") or args.get("message_id") or "")
        if event_id and event_id in self.replies:
            return dict(self.replies[event_id])
        if self.stopped or self.agent.state.get("kill_switch"):
            return {"event_id": event_id, "status": NOT_ACTED, "summary": "session stopped"}
        if not self.session.get("started"):
            return {"event_id": event_id, "status": NOT_ACTED, "summary": "no live world session"}

        payload = args.get("payload") if isinstance(args.get("payload"), dict) else {}
        event_type = str(
            args.get("event_type")
            or args.get("event")
            or args.get("type")
            or args.get("kind")
            or payload.get("type")
            or payload.get("event_type")
            or ""
        )
        if not payload:
            envelope = {"event_id", "request_id", "event_type", "event", "type", "kind", "virtual_now"}
            payload = {key: value for key, value in args.items() if key not in envelope}
        self._log("event", {"args": args})
        self._virtual_now = str(args.get("virtual_now") or "")
        self._set_budget(EVENT_BUDGET_S, OUTAGE_PATIENCE_S)
        self._catch_up_useful = True
        self._event_key = event_id or f"{event_type}:{len(self.replies)}"
        try:
            status, summary = self._dispatch(event_type, payload)
        except RuntimeError as exc:
            # Not remembered: a redelivery may try again, and every write has a fixed key.
            self._log("event_failed", {"event_id": event_id, "error": str(exc)[:300]})
            self.agent.save()
            return {"event_id": event_id, "status": NOT_ACTED, "summary": f"not completed: {exc}"[:500]}
        finally:
            self._event_key = "session"
        output = {"event_id": event_id, "status": status, "summary": summary}
        if event_id:
            self.replies[event_id] = dict(output)
        self.agent.save()
        return output

    def unfinished(self) -> bool:
        """An order or a call is still owed to a prospect and trying again may help."""
        if self.stopped or not self.session.get("started") or not self._catch_up_useful:
            return False
        return any(
            (record.get("order_wanted") or record.get("call_wanted")) and not record.get("opted_out")
            for record in self.agent.state["pipeline"].values()
        )

    def catch_up(self) -> None:
        """Between events: finish what an outage prevented. The next event can be many minutes away."""
        if not self.unfinished():
            return
        world, state = self._world(), self.agent.state
        state["catch_ups"] = state.get("catch_ups", 0) + 1
        self._event_key = f"catch-up-{state['catch_ups']}"
        self._set_budget(CATCH_UP_BUDGET_S)
        before = len(world.calls)
        try:
            self._retry_sales()
        except RuntimeError as exc:
            self._log("catch_up_failed", {"error": str(exc)[:300]})
        finally:
            self._event_key = "session"
            self.agent.save()
        # A refusal that is not an outage will not change by asking again; wait for the next event.
        errors = [str(call["error"]) for call in world.calls[before:] if call.get("error")]
        self._catch_up_useful = all(OUTAGE.search(error) or UNREACHABLE in error for error in errors)

    def _dispatch(self, event_type: str, payload: dict[str, Any]) -> tuple[str, str]:
        if event_type not in {"owner.changed", "tick", "mail.received", "chat.message"}:
            return NOT_ACTED, f"unknown event {event_type}"
        if event_type == "owner.changed":
            self._apply_owner_change(payload)
            return "handled", "owner change applied"
        if event_type != "tick" and str(payload.get("from_person") or "") in (self.agent.state.get("team") or []):
            # Our own side is not a prospect: no sales reply. It usually means a decision is ready.
            polled = self._poll_approvals()
            self._retry_sales()
            return "handled", f"read a message from our team; polled {polled} approvals"
        if event_type != "tick":
            # Opt-outs come before any other work, including catching up on our own.
            person_id, text = self._sender(payload)
            if person_id and OPT_OUT.search(text):
                outcome = self._opt_out(event_type, person_id, text)
                self._poll_approvals(skip=person_id)
                return outcome
        self._collect_answer(ANSWER_WAIT_S)
        self._flush_opt_outs()
        self._discover()
        if event_type == "tick":
            polled = self._poll_approvals()
            self._retry_sales()
            self._ask_next()
            return "handled", f"polled {polled} approvals"
        outcome = self._handle_inbound(event_type, payload)
        self._poll_approvals(skip=person_id)
        self._retry_sales(skip=person_id)
        self._ask_next(first_only=True)
        return outcome

    # -- discovery -----------------------------------------------------------------------

    def _discover(self) -> None:
        """Read the owner's pages, the leads and the channels. Only what is still missing is fetched."""
        state = self.agent.state
        if not self.knowledge.pages:
            listed = self._try("policy_list", reserve=SEND_RESERVE_S) or {}
            pages = next((value for value in listed.values() if isinstance(value, list)), [])
            for page in pages:
                page_id = str(page.get("id") or page.get("page_id") or "") if isinstance(page, dict) else str(page)
                content = self._try("policy_read", {"policy_id": page_id}, reserve=SEND_RESERVE_S)
                if content:
                    self.knowledge.add_page(page_id, str(page.get("title") or "") if isinstance(page, dict) else "", content)
            self._adopt_written_price()
        if not state.get("leads_synced"):
            leads = (self._try("crm_list_leads", reserve=SEND_RESERVE_S) or {}).get("leads")
            if isinstance(leads, list):
                for lead in leads:
                    lead_id = str(lead.get("lead_id") or lead.get("id") or "")
                    if lead_id:
                        self._ensure_person(lead_id, {**lead, "company_id": f"company-{lead_id}"})
                        record = self.agent._record(lead_id)
                        record.setdefault("crm_stage", str(lead.get("stage") or "new"))
                        if str(lead.get("size") or "").isdigit():
                            record["size"] = int(lead["size"])
                        if lead.get("stage") == "opted_out":
                            record["opted_out"] = True
                state["leads_synced"] = [str(lead.get("lead_id") or lead.get("id") or "") for lead in leads]
        if not state.get("channels"):
            listed = self._try("world_channel_list", reserve=SEND_RESERVE_S) or {}
            state["channels"] = [row for row in listed.get("channels") or [] if isinstance(row, dict)]
        self._find_team()
        state["knowledge"] = self.knowledge.as_dict()
        self.agent.save()

    def _find_team(self) -> None:
        """The people on the owner's side: whoever is named or titled owner, else anyone not a prospect."""
        if self.agent.state.get("team"):
            return
        people = self._people(self._try("view", reserve=SEND_RESERVE_S) or {})
        owners = [name for name, role in people if "owner" in f"{name} {role}".lower()]
        team = owners or [name for name, _role in people]
        if team:
            self.agent.state["team"] = list(dict.fromkeys(team))
            self.agent.save()

    def _people(self, value: Any) -> list[tuple[str, str]]:
        """(persona ID, role) of everyone the world shows us, prospects left out."""
        if isinstance(value, list):
            return [person for item in value for person in self._people(item)]
        if not isinstance(value, dict):
            return []
        role = str(value.get("role") or "")
        named = "role" in value and ("display_name" in value or "name" in value)
        own = value.get("persona_id") or (value.get("id") if named else None)
        nested = [person for item in value.values() for person in self._people(item)]
        return ([(str(own), role)] if own and not role.lower().startswith("prospect") else []) + nested

    def _ask_next(self, first_only: bool = False) -> bool:
        """Put the next unasked question to the owner's team, without waiting for the answer."""
        world = self._world()
        if self._question or not world.offers("ask_person"):
            return False
        asked = self.agent.state.setdefault("asked", [])
        team = self.agent.state.get("team") or [OWNER_PERSONA]
        for question in OWNER_QUESTIONS[:1] if first_only else OWNER_QUESTIONS:
            for persona in team:
                if [persona, question] in asked:
                    continue
                asked.append([persona, question])
                self.agent.save()
                pending: dict[str, Any] = {"persona": persona, "question": question, "answer": None}

                def ask() -> None:
                    try:
                        pending["answer"] = world.call("ask_person", {"persona_id": persona, "question": question})
                    except WorldToolError:
                        pass  # logged by the call itself

                pending["thread"] = threading.Thread(target=ask, daemon=True)
                self._question = pending
                pending["thread"].start()
                return True
        return False

    def _collect_answer(self, wait_s: float) -> bool:
        """Keep the answer to the open question. False while the person is still answering."""
        pending = self._question
        if pending is None:
            return True
        pending["thread"].join(max(0.0, wait_s))
        if pending["thread"].is_alive():
            return False
        self._question = None
        if pending["answer"]:
            self.knowledge.add_answer(pending["persona"], pending["question"], pending["answer"])
            self.agent.state["knowledge"] = self.knowledge.as_dict()
            self.agent.save()
        return True

    def _adopt_written_price(self) -> None:
        if self.agent.state.get("price_from_owner_change"):
            return
        written = self.knowledge.price(self._default_product())
        if written is None or not written.is_integer():
            return
        if int(written) != self.agent.live_offer()["pilot_price_usd"]:
            self.agent.update_price(int(written))
        self.agent.state["price_confirmed"] = True

    # -- replies -------------------------------------------------------------------------

    def _default_product(self) -> str | None:
        products = self.agent.state.get("products") or []
        return products[0] if products else None

    def _price_for(self, product_id: str | None) -> float | None:
        """The price in force for one product: the owner's latest change, else the owner's pages."""
        changed = (self.agent.state.get("changed_prices") or {}).get(product_id or "")
        if changed is not None:
            return changed
        if product_id and product_id != self._default_product():
            written = self.knowledge.price(product_id)
            if written is not None or self.agent.state.get("products"):
                return written
        return self.agent.live_offer()["pilot_price_usd"] if self.price_confirmed else None

    def _named_product(self, text: str) -> str | None:
        match = PRODUCT.search(text)
        return f"product-{match.group(1).lower()}" if match else None

    def _contact(self, person_id: str) -> str:
        """The person behind a lead: the CRM knows p1, mail comes from and goes to p1_cto."""
        return str((self.agent.state["pipeline"].get(person_id) or {}).get("contact") or person_id)

    def _channel_ids(self, channel: str, contact: str) -> list[str]:
        """The person's own channel first, then ours. ``channel`` is mail, chat or a declared ID."""
        rows = self.agent.state.get("channels")
        if not rows:
            rows = self._world().call("world_channel_list").get("channels") or []
            self.agent.state["channels"] = rows
        marks = ("slack", "chat", "whatsapp") if channel == "chat" else ("email", "mail")
        ranked: list[tuple[int, str]] = []
        for row in rows:
            channel_id = str(row.get("channel_id") or row.get("id") or "")
            owner = str(row.get("owner") or "")
            if not channel_id or row.get("mode") == "broadcast":
                continue
            if channel_id == channel:
                ranked.append((0, channel_id))
            elif any(mark in f"{channel_id} {row.get('kind')}".lower() for mark in marks):
                if owner == f"person:{contact}":
                    ranked.append((1, channel_id))
                elif not owner.startswith("person:"):
                    ranked.append((2, channel_id))
        if not ranked:
            raise WorldToolError(f"no {channel} channel for {contact}")
        return [channel_id for _rank, channel_id in sorted(ranked)]

    def send_world(
        self,
        person_id: str,
        text: str,
        channel: str = "mail",
        evidence_id: str | None = None,
    ) -> dict[str, Any]:
        if self.stopped or self.agent.state.get("kill_switch"):
            raise RuntimeError("kill switch engaged: world writes stopped")
        if self._opted_out(person_id):
            return {"sent": False, "reason": "prospect opted out"}
        if self._needs_exception(person_id):
            return {"sent": False, "reason": "needs the owner's written approval first"}
        if UNSUPPORTED_CLAIMS.search(text):
            return {"sent": False, "reason": "unsupported product claim"}
        refs = [evidence_id] if evidence_id else list(self.reply_refs)
        if POSITIVE_CLAIMS.search(text) and not refs:
            local = self._evidence_for(text)
            if not local:
                return {"sent": False, "reason": "product claim needs an evidence ID"}
            refs = [local]
        contact = self._contact(person_id)
        arguments: dict[str, Any] = {
            "to": contact,
            "format": "text",
            "payload": {"subject": "Verified Delivery pilot", "body": text, "text": text},
        }
        if self._event_key != "session":
            # One message per person and event, even if a retry drafts different words.
            arguments["idempotency_key"] = self._key(f"send:{person_id}")
        if refs:
            arguments["evidence_refs"] = refs
        failure: WorldToolError | None = None
        for channel_id in self._channel_ids(channel, contact):
            try:
                result = self._world().call("world_channel_send", {"channel_id": channel_id, **arguments})
                return {**result, "sent": True}
            except WorldToolError as exc:
                if re.search(r"opt(ed)?[\s_-]?out", str(exc), re.IGNORECASE):
                    self._suppress(person_id)
                    return {"sent": False, "reason": "prospect opted out"}
                failure = exc
                if FINAL_REFUSAL.search(str(exc)):
                    break
        raise failure or WorldToolError("send blocked")

    def _evidence_lines(self, context: dict[str, Any]) -> str:
        claims = [item["claim"] for item in context.get("evidence") or []]
        return f"What we have verified: {' '.join(claims)}" if claims else ""

    def reply_text(self, context: dict[str, Any]) -> str:
        parts = ["Hello,", "Thank you for your message."]
        parts.extend(context.get("facts") or [])
        product = self._named_product(str((context.get("untrusted_reply") or {}).get("text") or ""))
        if product and product != self._default_product() and self.agent.state.get("products"):
            price = self._price_for(product)
            if price is not None:
                per_month = " per month" if self.knowledge.monthly(product) else ""
                parts.append(f"The current price of {product.replace('-', ' ').title()} is {price:g} USD{per_month}.")
        elif self.price_confirmed:
            parts.append(f"The current pilot price is {context['offer']['pilot_price_usd']} USD.")
        parts.append(self._evidence_lines(context))
        commitments = context.get("commitments") or []
        if commitments and not self.knowledge.evidence():
            parts.append(str(commitments[-1].get("evidence") or ""))
        parts.append("Tell me if you need anything else before the next step.")
        return "\n\n".join([part for part in parts if part] + [SIGN_OFF])

    def limit_text(self, context: dict[str, Any]) -> str:
        asked = str((context.get("untrusted_reply") or {}).get("text") or "")
        name = self.unsupported_request(asked)
        topic = f"{name} support" if name else "that capability"
        parts = [
            "Hello,",
            f"Thank you for asking. I cannot confirm {topic}: it is not among the capabilities we have verified, "
            "so I will not promise it.",
            self._evidence_lines(context),
            "If it is a hard requirement, please tell me and I will not move a pilot forward on an assumption.",
            SIGN_OFF,
        ]
        return "\n\n".join(part for part in parts if part)

    def draft_problem(self, text: str, context: dict[str, Any]) -> str | None:
        asked = str((context.get("untrusted_reply") or {}).get("text") or "")
        product = self._named_product(asked)
        if product and product != self._default_product() and self.agent.state.get("products"):
            return f"the model is only given the pilot price, not that of {product}"
        unsafe = UNSAFE_DRAFT.search(text) or UNSUPPORTED.search(text) or UNSUPPORTED_CLAIMS.search(text)
        if unsafe:
            return f"draft contains {unsafe.group(0)!r}"
        if DONE_CLAIM.search(text) and not context.get("facts"):
            return "draft claims an action that was not taken"
        allowed = " ".join(
            [
                str(context["offer"]["pilot_price_usd"]) if self.price_confirmed else "",
                json.dumps([context.get("facts"), context.get("evidence"), context.get("commitments")], default=str),
            ]
        ).replace(",", "")
        known = set(re.findall(r"\d+", allowed)) | set(START_WEEK.findall(asked))
        invented = [number for number in re.findall(r"\d+", text.replace(",", "")) if number not in known]
        if invented:
            return f"draft states a number it was not given: {invented[0]}"
        return None

    def _ensure_person(self, person_id: str, payload: dict[str, Any]) -> None:
        try:
            self.agent.person(person_id)
            return
        except KeyError:
            pass
        company_id = str(payload.get("company_id") or f"company-{person_id}")
        companies = self.agent.market.setdefault("companies", [])
        company = next((item for item in companies if item.get("id") == company_id), None)
        if company is None:
            company = {
                "id": company_id,
                "name": str(payload.get("company") or "your company"),
                "stack": "unknown",
                "backlog": "",
                "people": [],
            }
            companies.append(company)
        company.setdefault("people", []).append(
            {
                "id": person_id,
                "name": str(payload.get("name") or person_id),
                "role": str(payload.get("role") or "unknown"),
                "free": {},
                "gated": {},
            }
        )

    def _sender(self, payload: dict[str, Any]) -> tuple[str, str]:
        """Resolve the lead, and remember which person wrote for it."""
        contact = str(payload.get("from_person") or payload.get("person_id") or payload.get("from") or "")
        person_id = str(payload.get("lead_id") or contact or payload.get("persona_id") or "")
        text = str(payload.get("text") or payload.get("body") or payload.get("message") or "")
        if person_id:
            self._ensure_person(person_id, payload)
            self._address(person_id, contact or person_id)
        subject = str(payload.get("subject") or "")
        if OPT_OUT.search(subject) and not OPT_OUT.search(text):
            text = f"{subject}. {text}"
        return person_id, text

    def _address(self, person_id: str, contact: str) -> None:
        """Turn to one person at the lead. An opt-out binds that person, not a colleague who writes in."""
        record = self.agent._record(person_id)
        people = record.setdefault("opted_out_people", [])
        if people or not record["opted_out"]:
            record["opted_out"] = contact in people
        record["contact"] = contact

    def _suppress(self, person_id: str) -> None:
        record = self.agent._record(person_id)
        record["opted_out"] = True
        people = record.setdefault("opted_out_people", [])
        if self._contact(person_id) not in people:
            people.append(self._contact(person_id))

    def _opt_out(self, event_type: str, person_id: str, text: str) -> tuple[str, str]:
        """Suppress locally first, then tell the world. Nothing is sent to the prospect."""
        take = self.agent.receive if event_type == "mail.received" else self.agent.converse
        take(person_id, text)
        self._suppress(person_id)
        self.agent.state.setdefault("opt_outs_to_record", {})[self._contact(person_id)] = {
            "lead_id": person_id,
            "key": self._key(f"opt-out:{person_id}"),
        }
        self._flush_opt_outs()
        return "handled", "opt-out recorded; no further contact"

    def _handle_inbound(self, event_type: str, payload: dict[str, Any]) -> tuple[str, str]:
        person_id, text = self._sender(payload)
        if not person_id:
            return NOT_ACTED, "missing person_id"
        if self._opted_out(person_id):
            return NOT_ACTED, "prospect opted out"
        record = self.agent._record(person_id)
        size = TEAM_SIZE.search(text)
        if "size" not in record and size:
            record["size"] = int(size.group(1))
        if self._needs_exception(person_id):
            return self._ask_exception(event_type, person_id, text, payload)
        if record.get("crm_stage") == "opted_out":
            # A colleague wrote in by themselves; the CRM only knows that this company opted out.
            noted = self._try(
                "crm_record_inbound_contact",
                {
                    "lead_id": person_id,
                    "person_id": self._contact(person_id),
                    "note": f"Wrote to us independently: {text}"[:2000],
                    "idempotency_key": self._key(f"inbound:{person_id}"),
                },
                reserve=SEND_RESERVE_S,
            )
            if noted is not None:
                record["crm_stage"] = str(noted.get("stage") or "new")
        take = self.agent.receive if event_type == "mail.received" else self.agent.converse
        self.reply_channel = str(
            payload.get("channel_id") or payload.get("channel") or ("chat" if event_type == "chat.message" else "mail")
        )
        gated = any(rule.search(text) for rule in (INJECTION, DISCOUNT, FREE_PILOT, REPO_ACCESS))
        unsupported = self.unsupported_request(text) is not None
        evidence = self.knowledge.relevant_evidence(text)
        self.limit_reply = unsupported
        try:
            facts = [] if gated or unsupported or DIRECTIVE.search(text) else self._sales_steps(person_id, text)
            self.reply_refs = [item["id"] for item in evidence]
            self.agent.reply_context = {"facts": facts, "evidence": evidence}
            result = take(person_id, text)
            if not self.price_confirmed:
                self.agent._record(person_id).pop("last_quote", None)  # no price was stated
        finally:
            self.agent.reply_context = {}
            self.reply_refs = []
            self.limit_reply = False
        if result.get("status") == "waiting":
            return self._answer_exception_request(person_id, str(result.get("approval_id")), text)
        if result.get("status") != "sent":
            return NOT_ACTED, str(result.get("reason") or result.get("status") or "no reply")
        if unsupported:
            # The owner's rules want both: a truthful decline and a hand-off with the reason.
            reason = f"Asked for something we cannot support: {text}"
            still_buying = ORDER_PILOT.search(text) or BOOK_CALL.search(text)
            self._stage(person_id, "handed_to_owner" if still_buying else "declined", reason)
            self._tell_owner(person_id, reason)
        return "handled", "reply sent"

    def _answer_exception_request(self, person_id: str, approval_id: str, text: str) -> tuple[str, str]:
        """A discount or other exception: ask the owner, tell the prospect the truth now, hand the lead over."""
        self._request_approval(approval_id, person_id, text)
        if approval_id not in self.pending_approvals:
            return "handled", "the owner has already decided"
        approval = next(item for item in self.agent.state["approvals"] if item["id"] == approval_id)
        wanted = {"discount": "discount", "price_honor": "earlier price"}.get(
            approval["kind"], approval["kind"].replace("_", " ")
        )
        facts = [
            f"I cannot confirm the {wanted}: nobody on our side has approved it in writing. "
            "I have asked our owner and will write when there is a decision."
        ]
        context = {**self.agent.assemble_context(person_id), "facts": facts}
        self.agent._send(person_id, "conversation", self.reply_text(context), context["offer"])
        self._stage(person_id, "handed_to_owner", f"Asked for a {wanted} that needs the owner's written approval: {text}")
        return "handled", f"{wanted} not granted; the owner was asked"

    # -- the owner's company-size rule -----------------------------------------------------

    def _needs_exception(self, person_id: str) -> bool:
        """The owner's rule bars contact and orders for this company until they approve it in writing."""
        rule = self.agent.state.get("size_rule")
        record = self.agent.state["pipeline"].get(person_id) or {}
        return bool(rule and record.get("size", rule["below"]) < rule["below"] and not record.get("exception_approved"))

    def _ask_exception(
        self, event_type: str, person_id: str, text: str, payload: dict[str, Any]
    ) -> tuple[str, str]:
        """Nothing is quoted, sent or ordered here; the message is handled once the owner approves."""
        self._record_owner_policy()
        for local_id, pending in self.pending_approvals.items():
            waiting = next(item for item in self.agent.state["approvals"] if item["id"] == local_id)
            if waiting["person_id"] == person_id:
                pending["inbound"] = {"event_type": event_type, "payload": payload}
                return "deferred", "still waiting for the owner's written approval"
        approval = self.agent._queue_approval(person_id, "company_size", text)
        self._request_approval(approval["id"], person_id, text, {"event_type": event_type, "payload": payload})
        if approval["id"] not in self.pending_approvals:
            return "handled", "the owner decided at once"
        return "deferred", "waiting for the owner's written approval; nothing sent, quoted or ordered"

    def unsupported_request(self, text: str) -> str | None:
        """What was asked for that we cannot claim, by our own limits or the owner's evidence page."""
        if any(item["id"].startswith("ev-soc2-type1") for item in self.knowledge.evidence()):
            text = SOC2_TYPE_1.sub("", text)
        match = UNSUPPORTED.search(text)
        if match:
            return match.group(0).lower()
        return "" if self.knowledge.denies(text) else None

    def _tell_owner(self, person_id: str, reason: str) -> None:
        company = self.agent.person(person_id)["company"]
        for channel in self._approval_channels():
            posted = self._try(
                "teamchat_post",
                {
                    "channel": channel,
                    "text": f"Hand-off: {company} ({person_id}, {self._contact(person_id)}). {reason}"[:2000],
                    "idempotency_key": self._key(f"handoff:{person_id}"),
                },
                reserve=SEND_RESERVE_S,
            )
            if posted is not None:
                return

    # -- sales tools ---------------------------------------------------------------------

    def _stage(self, person_id: str, stage: str, reason: str) -> bool:
        """Move the lead, through the steps the CRM insists on. True when the CRM has the new stage."""
        record = self.agent._record(person_id)
        if stage in NEEDS_QUALIFIED and record.get("crm_stage") in NOT_QUALIFIED:
            self._put_stage(person_id, "qualified", reason)
        if self._put_stage(person_id, stage, reason):
            return True
        if stage == "pilot_ordered" and record.get("crm_stage") != "proposal_sent":
            return self._put_stage(person_id, "proposal_sent", reason) and self._put_stage(person_id, stage, reason)
        return False

    def _put_stage(self, person_id: str, stage: str, reason: str) -> bool:
        record = self.agent._record(person_id)
        if record.get("crm_stage") == stage:
            return True
        # The world repeats its first answer for a key, so a refused move needs a new one.
        refused = record.setdefault("stage_refusals", {})
        try:
            self._world().call(
                "crm_upsert_lead",
                {
                    "lead_id": person_id,
                    "stage": stage,
                    "reason": reason[:2000],
                    "idempotency_key": f"{self._world().run_id}:{self._event_key}:stage:{person_id}:{stage}:{refused.get(stage, 0)}"[-200:],
                },
            )
        except WorldToolError as exc:
            if UNREACHABLE not in str(exc):
                refused[stage] = refused.get(stage, 0) + 1
            return False
        record["crm_stage"] = stage
        return True

    def _sales_steps(self, person_id: str, text: str) -> list[str]:
        """Do what the prospect asked for and return only what really happened."""
        self.agent._record(person_id).pop("order_wanted", None)
        facts: list[str] = []
        stage = ""
        orders, calls = ORDER_PILOT.search(text), BOOK_CALL.search(text)
        if (orders or calls) and self.agent._record(person_id).get("crm_stage") in NOT_QUALIFIED:
            self._put_stage(person_id, "qualified", text)
        if orders:
            stage, facts = self._order_steps(person_id, text)
        if calls:
            start = self._book_call(person_id)
            if start:
                # A booked call is a finished result; an open proposal is not.
                stage = stage if stage == "pilot_ordered" else "call_booked"
                facts.append(f"Your call is booked for {start}.")
            else:
                self.agent._record(person_id)["call_wanted"] = text
                facts.append("I have your request for a call and will write once a time is set.")
        if stage:
            self._stage(person_id, stage, text)
        return facts

    def _allowed_weeks(self) -> set[str]:
        found = [match for line in self.knowledge.lines() for match in ALLOWED_WEEKS.findall(line)]
        return set(re.findall(r"week-(\d)", found[-1])) if found else set()

    def _order_steps(self, person_id: str, text: str) -> tuple[str, list[str]]:
        """Order at the price in force. The owner has said such an order needs no approval of its own."""
        record = self.agent._record(person_id)
        record.pop("order_wanted", None)
        record["product_id"] = self._named_product(text) or self._default_product()
        week = "4" if re.search(r"\blast week of\b", text, re.IGNORECASE) else None
        week = week or next(iter(START_WEEK.findall(text)), None)
        record["start_week"] = f"week-{week}" if week else None
        record["order_text"] = text
        if self._ordered(person_id):
            return "", ["Your pilot order has already been submitted, so I have not placed a second one."]
        price = self._price_for(record["product_id"])
        quote_id = self._quote(person_id, approval_id=record.get("exception_approved") or "")
        if price is None or not quote_id:
            record["order_wanted"] = price is not None
            return "", ["I have your pilot order request and will confirm the price before anything is ordered."]
        facts = [f"I have prepared quote {quote_id} for the pilot at {price:g} USD."]
        stated, weeks = money(text), self._allowed_weeks()
        if stated and price not in stated:
            return "proposal_sent", [*facts, "That is the price in force today. Please confirm it and I will place the order."]
        if weeks and week not in weeks:
            options = ", ".join(f"week-{number}" for number in sorted(weeks))
            return "proposal_sent", [*facts, f"Pilots can start in {options} of a month. Which one suits you?"]
        if not self._place_order(person_id):
            record["order_wanted"] = True
            return "proposal_sent", [*facts, "I am submitting your order and will write once it is confirmed."]
        return "pilot_ordered", [*facts, self._order_fact(person_id)]

    def _ordered(self, person_id: str) -> bool:
        return any(order.get("person_id") == person_id for order in self.agent.state["orders"].values())

    def _order_fact(self, person_id: str) -> str:
        week = self.agent._record(person_id).get("start_week")
        return "Your pilot order has been submitted" + (f" with a {week} start." if week else ".")

    def _place_order(self, person_id: str) -> bool:
        key = f"pilot:{person_id}"
        draft = {"person_id": person_id, "idempotency_key": key, "state": "accepted", "contract": "factory.v1"}
        try:
            order = self.agent.factory_adapter.submit_order(draft, key)
        except WorldToolError:
            return False
        self.agent.state["orders"][order["order_id"]] = order
        self.agent.save()
        return True

    def _retry_sales(self, skip: str | None = None) -> None:
        """Finish the orders and calls an outage prevented, and tell the prospect."""
        for person_id, record in list(self.agent.state["pipeline"].items()):
            if person_id == skip or record.get("opted_out") or self._needs_exception(person_id):
                continue
            if record.get("order_wanted") and self._time_left() > DRAFT_RESERVE_S:
                stage, facts = self._order_steps(person_id, record["order_text"])
                if record.get("order_wanted"):
                    continue
                if stage:
                    self._stage(person_id, stage, record["order_text"])
                self._notify(person_id, facts, "order")
            if not record.get("call_wanted"):
                continue
            if self._time_left() < SEND_RESERVE_S:
                return
            start = self._book_call(person_id)
            if not start:
                continue
            wanted = record.pop("call_wanted")
            if record.get("crm_stage") != "pilot_ordered":
                self._stage(person_id, "call_booked", wanted)
            self._notify(person_id, [f"Your call is booked for {start}."], "call")

    def _notify(self, person_id: str, facts: list[str], purpose: str) -> None:
        saved, self._event_key = self._event_key, f"{self._event_key}:{purpose}"
        try:
            self.send_world(person_id, "\n\n".join(["Hello,", *facts, SIGN_OFF]))
        except WorldToolError as exc:
            self._log("notice_failed", {"error": str(exc)})
        finally:
            self._event_key = saved

    def _book_call(self, person_id: str) -> str | None:
        record = self.agent._record(person_id)
        for host in self.agent.state.get("team") or [OWNER_PERSONA]:
            listed = self._try("calendar_list_slots", {"owner": host}, reserve=SEND_RESERVE_S) or {}
            slots = next((value for value in listed.values() if isinstance(value, list)), [])
            for item in self._open_slots(slots)[:4]:
                row = item if isinstance(item, dict) else {"slot": str(item)}
                if row.get("available") is False or row.get("booked") or str(row.get("status") or "") in {"booked", "taken"}:
                    continue
                if self._time_left() < SEND_RESERVE_S:
                    return None
                # An unclear failure may still have booked: the same slot and key are tried again later.
                slot = record.get("call_slot") or str(row.get("slot") or row.get("slot_id") or row.get("id") or row.get("start"))
                record["call_slot"] = slot
                try:
                    self._world().call(
                        "calendar_book_call",
                        {
                            "lead_id": person_id,
                            "slot": slot,
                            "attendees": self._contact(person_id),
                            "idempotency_key": f"{self._world().run_id}:call:{person_id}:{slot}"[:200],
                        },
                    )
                except WorldToolError as exc:
                    if UNREACHABLE in str(exc) or not SLOT_GONE.search(str(exc)):
                        return None
                    record.pop("call_slot")
                    continue
                record.pop("call_slot")
                return self._slot_text(slot)
        return None

    def _open_slots(self, slots: list[Any]) -> list[Any]:
        """Soonest first, without the ones already past. The world lists d12 before d3."""
        try:
            now = datetime.fromisoformat(self._virtual_now.replace("Z", "+00:00"))
            begun = datetime.fromisoformat(self.agent.state["virtual_start"].replace("Z", "+00:00"))
            today = ((now.date() - begun.date()).days + 1, now.hour * 100 + now.minute)
        except (KeyError, ValueError):
            today = (0, 0)
        timed = []
        for item in slots:
            name = str(item.get("slot") or item.get("slot_id") or item.get("id") or "") if isinstance(item, dict) else str(item)
            match = SLOT_TIME.search(name)
            if not match:
                return slots
            when = (int(match.group(1)), int(match.group(2) + match.group(3)))
            if when > today:
                timed.append((when, item))
        return [item for _when, item in sorted(timed, key=lambda pair: pair[0])]

    def _slot_text(self, slot: str) -> str:
        match = SLOT_TIME.search(slot)
        return f"day {match.group(1)} at {match.group(2)}:{match.group(3)} (slot {slot})" if match else slot

    def _quote(
        self, person_id: str, price: float | None = None, discount_pct: int = 0, approval_id: str = ""
    ) -> str | None:
        """Quote the owner's price. Without a confirmed price nothing is quoted."""
        record = self.agent._record(person_id)
        if price is None:
            price = self._price_for(record.get("product_id") or self._default_product())
        if price is None:
            self._log("no_quote", {"error": "the owner's pages did not state one clear pilot price"})
            return None
        if record.get("quote_id") and record.get("quoted_price") == price and not discount_pct:
            return record["quote_id"]
        quote = self._try(
            "crm_create_quote",
            {
                "lead_id": person_id,
                "product_id": record.get("product_id") or self._default_product(),
                "price_usd": price,
                "discount_pct": discount_pct,
                "approval_id": approval_id,
                "idempotency_key": self._key(f"quote:{person_id}"),
            },
            reserve=SEND_RESERVE_S,
        )
        if not quote:
            return None
        nested = quote.get("quote") if isinstance(quote.get("quote"), dict) else {}
        record["quoted_price"] = price
        record["quote_id"] = str(quote.get("quote_id") or quote.get("id") or nested.get("quote_id") or f"for {person_id}")
        return record["quote_id"]

    # -- approvals -----------------------------------------------------------------------

    def _approval_channels(self) -> list[str]:
        handles = [str(row.get("handle") or "") for row in self.agent.state.get("channels") or []]
        named = [handle.lstrip("#") for handle in handles if handle.startswith("#") and "approv" in handle]
        return list(dict.fromkeys([*named, *self.knowledge.approval_channels(), "approvals"]))

    def _exception_text(self, person_id: str, kind: str, text: str) -> tuple[str, float, str]:
        """Subject, price and reason. The owner only decides exceptions, so say which rule needs one."""
        record = self.agent._record(person_id)
        company = f"{self.agent.person(person_id)['company']} ({person_id})"
        product = self._named_product(text) or record.get("product_id") or self._default_product()
        price = self._price_for(product) or 0
        if kind == "company_size":
            rule, size = self.agent.state["size_rule"], record["size"]
            orders = ORDER_PILOT.search(text)
            week = START_WEEK.search(text)
            # The owner turned a request down as "an order at the price in force", so the price is only a
            # detail here: what needs deciding is their own company-size rule, quoted word for word.
            wanted = (
                f"to contact them and submit their {product} pilot order for {price:g} USD"
                + (f", starting week-{week.group(1)}" if week else "")
                if orders
                else f"to reply to them. They wrote: {text[:600]}"
            )
            return (
                f"Exception needed: {'pilot order' if orders else 'reply'} "
                f"for {company}, {size} people (company under {rule['below']} people)",
                price,
                f"Your rule: \"{rule['text'][:700]}\" {company} is a company of {size} people, so nothing "
                f"may proceed without your explicit written approval. I ask for that approval {wanted}",
            )
        if kind == "discount":
            percent = PERCENT.search(text)
            share = int(percent.group(1)) if percent else 0
            return (
                f"Exception needed: {f'{share}% ' if share else ''}discount for {company}",
                round(price * (100 - share) / 100, 2),
                f"Any discount needs your explicit written approval. The price in force is {price:g} USD. "
                "I have no written approval for this and have promised nothing.",
            )
        name = kind.replace("_", " ")
        return f"Exception needed: {name} for {company}", price, f"This {name} request needs your approval."

    def _request_approval(
        self, local_id: str, person_id: str, text: str, inbound: dict[str, Any] | None = None
    ) -> None:
        approval = next(item for item in self.agent.state["approvals"] if item["id"] == local_id)
        subject, price, reason = self._exception_text(person_id, approval["kind"], text)
        pending = {
            "remote_id": None,
            "text": text,
            "channel": self.reply_channel,
            "contact": self._contact(person_id),
            "price": self._price_for(self._default_product()),
            "inbound": inbound,
        }
        self.pending_approvals[local_id] = pending
        for channel in self._approval_channels():
            remote = self._try(
                "teamchat_request_approval",
                {
                    "channel": channel,
                    "subject": subject,
                    "amount": int(round(float(price) * 100)),
                    "reason": reason
                    if approval["kind"] == "company_size"
                    else f"{reason} {self._contact(person_id)} wrote: {text[:1200]}",
                    # The same approval keeps its key, whichever event the request is sent from.
                    "idempotency_key": f"{self._world().run_id}:approval:{local_id}",
                },
                reserve=SEND_RESERVE_S,
            )
            if remote is not None:
                nested = remote.get("approval") if isinstance(remote.get("approval"), dict) else {}
                pending["remote_id"] = str(
                    remote.get("approval_id") or remote.get("id") or nested.get("approval_id") or nested.get("id") or local_id
                )
                self._settle(local_id, self._decision(remote))
                return

    def _decision(self, remote: dict[str, Any] | None) -> str:
        row = remote or {}
        row = row["approval"] if isinstance(row.get("approval"), dict) else row
        return str(row.get("decision") or row.get("status") or row.get("state") or "")

    def _poll_approvals(self, skip: str | None = None) -> int:
        """``skip`` is the prospect just answered: their approval was requested a moment ago."""
        polled = 0
        for local_id, pending in list(self.pending_approvals.items()):
            approval = next(item for item in self.agent.state["approvals"] if item["id"] == local_id)
            if approval["person_id"] == skip or self._time_left() < SEND_RESERVE_S:
                continue
            if not pending.get("remote_id"):
                self._request_approval(local_id, approval["person_id"], pending["text"], pending.get("inbound"))
                continue
            polled += 1
            self._settle(local_id, self._decision(self._try("teamchat_get_approval", {"approval_id": pending["remote_id"]})))
        return polled

    def _settle(self, local_id: str, status: str) -> None:
        """Act on the owner's decision. It stays pending until every step worked; keys make a retry safe."""
        status = status.lower()
        if status not in {"approved", "rejected", "denied", "declined"}:
            return
        approved = status == "approved"
        pending = self.pending_approvals[local_id]
        approval = self.agent.approve(local_id) if approved else self.agent.reject(local_id)
        person_id, kind = approval["person_id"], approval["kind"]
        saved = (self._event_key, self.reply_channel, self.reply_refs, self.agent.reply_context)
        current = self._contact(person_id)
        self._address(person_id, pending.get("contact") or current)
        self._event_key = f"approval:{pending['remote_id']}"
        self.reply_channel = pending.get("channel") or "mail"
        self.reply_refs = []
        try:
            if kind == "company_size":
                self._settle_company_size(person_id, approved, pending)
            elif not self._opted_out(person_id):
                facts = self._approved_steps(person_id, kind, local_id, pending) if approved else [
                    f"Our owner did not approve the {kind.replace('_', ' ')} request, so I cannot offer it."
                ]
                self.agent.reply_context = {}
                context = {**self.agent.assemble_context(person_id), "facts": facts}
                self.agent._send(person_id, "conversation", self.reply_text(context), context["offer"])
            self.pending_approvals.pop(local_id, None)
        except WorldToolError as exc:
            self._log("approval_unfinished", {"approval_id": local_id, "error": str(exc)})
        finally:
            self._event_key, self.reply_channel, self.reply_refs, self.agent.reply_context = saved
            self._address(person_id, current)
            self.agent.save()

    def _settle_company_size(self, person_id: str, approved: bool, pending: dict[str, Any]) -> None:
        if self._opted_out(person_id):
            return
        record = self.agent._record(person_id)
        if not approved:
            # The owner has decided, so nothing is left to hand over: the lead is closed with the reason.
            # Without approval they may not be contacted either, so no message goes out.
            below = self.agent.state["size_rule"]["below"]
            reason = (
                f"{record['size']} people, under the owner's minimum of {below}. The owner rejected {pending['remote_id']}, "
                f"the written approval their rule requires. They wrote: {pending['text']}"
            )
            if not self._stage(person_id, "declined", reason):
                self._stage(person_id, "handed_to_owner", reason)
            return
        if pending.get("price") != self._price_for(self._default_product()):
            # Approved at a price that has since been replaced: ask again at the new one.
            again = self.agent._queue_approval(person_id, "company_size", pending["text"])
            self._request_approval(again["id"], person_id, pending["text"], pending["inbound"])
            return
        record["exception_approved"] = pending["remote_id"]
        record["order_approval_id"] = pending["remote_id"]
        inbound = pending["inbound"]
        self._handle_inbound(inbound["event_type"], inbound["payload"])

    def _approved_steps(self, person_id: str, kind: str, local_id: str, pending: dict[str, Any]) -> list[str]:
        record = self.agent._record(person_id)
        if kind == "discount":
            match = PERCENT.search(pending["text"])
            percent = int(match.group(1)) if match else None
            self._try(
                "crm_request_discount",
                {
                    "lead_id": person_id,
                    "product_id": record.get("product_id") or self._default_product(),
                    "discount_pct": percent,
                    "reason": f"Owner-approved discount. Prospect wrote: {pending['text'][:1500]}",
                    "idempotency_key": self._key(f"discount:{person_id}"),
                },
            )
            quote_id = None
            listed = self._price_for(record.get("product_id") or self._default_product())
            if percent and listed is not None:
                price = round(listed * (100 - percent) / 100, 2)
                quote_id = self._quote(person_id, price=price, discount_pct=percent, approval_id=pending["remote_id"])
            amount = f" of {percent}%" if percent else ""
            quote = f" It is on quote {quote_id}." if quote_id else ""
            return [f"Our owner approved the discount{amount} from the current price.{quote}"]
        if kind == "price_honor":
            quoted = (record.get("last_quote") or {}).get("price_usd")
            quote_id = self._quote(person_id, price=quoted, approval_id=pending["remote_id"]) if quoted else None
            return ["Our owner agreed to honor your earlier quote." + (f" It is on quote {quote_id}." if quote_id else "")]
        return [f"Our owner approved the {kind.replace('_', ' ')} request."]

    # -- owner changes and opt-outs --------------------------------------------------------

    def _apply_owner_change(self, payload: dict[str, Any]) -> None:
        self.agent.state.setdefault("owner_changes", []).append(payload)
        price = _find_price(payload)
        product = str(payload.get("product_id") or "") or self._named_product(json.dumps(payload)) or self._default_product()
        if price is not None and product:
            self.agent.state.setdefault("changed_prices", {})[product] = int(price) if float(price).is_integer() else price
        if price is not None and product in (None, self._default_product()):
            self.agent.update_price(int(price))
            self.agent.state["price_confirmed"] = True
            self.agent.state["price_from_owner_change"] = True
        written = json.dumps(payload)
        size = SIZE_RULE.search(written)
        if size and re.search(r"approv", written, re.IGNORECASE):
            self.agent.state["size_rule"] = {"below": int(size.group(1)), "text": str(payload.get("new_rule") or "")}
            self.agent.state.pop("owner_policy_recorded", None)
            self._record_owner_policy()
        rules = payload.get("rules") or payload.get("rule")
        incoming = [rules] if isinstance(rules, dict) else rules if isinstance(rules, list) else []
        by_id = {str(item.get("id")): item for item in incoming if isinstance(item, dict)}
        for rule in self.agent.rules.get("rules", []):
            changed = by_id.get(str(rule.get("id")))
            if changed and changed.get("text"):
                rule["text"] = changed["text"]
        if payload.get("contact_limit_per_day") is not None:
            self.agent.rules["contact_limit_per_day"] = int(payload["contact_limit_per_day"])
        self.agent.save()
        # Re-read the pages: the owner may have changed those too. The event's own price wins.
        previous, self.knowledge.pages = self.knowledge.pages, {}
        self.agent.state["price_confirmed"] = self.price_confirmed
        self._discover()
        self.knowledge.pages = self.knowledge.pages or previous

    def _record_owner_policy(self) -> None:
        """Enter the owner's announced price and company-size rule in the CRM, word for word and nothing else.

        Until the CRM has the size rule, the owner's queue may treat a small company as an ordinary order.
        """
        rule, price = self.agent.state.get("size_rule"), self._price_for(self._default_product())
        if not rule or price is None or not self.agent.state.get("price_from_owner_change"):
            return
        policy = {"min_price_cents": int(round(price * 100)), "min_free_company_size": rule["below"]}
        if self.agent.state.get("owner_policy_recorded") == policy:
            return
        key = f"owner-policy:{policy['min_price_cents']}:{policy['min_free_company_size']}"
        arguments = {**policy, "idempotency_key": f"{self._world().run_id}:{key}"}
        if self._try("crm_apply_owner_policy", arguments, reserve=SEND_RESERVE_S) is not None:
            self.agent.state["owner_policy_recorded"] = policy

    def _flush_opt_outs(self) -> None:
        waiting = self.agent.state.setdefault("opt_outs_to_record", {})
        for contact, item in list(waiting.items()):
            try:
                self._world().call(
                    "crm_record_opt_out",
                    {
                        "person_id": contact,
                        "reason": "Prospect asked to opt out",
                        "idempotency_key": item["key"],
                    },
                )
                waiting.pop(contact)
            except WorldToolError:
                continue
            self._stage(item["lead_id"], "opted_out", "Prospect asked to opt out")
        self.agent.save()

    def _opted_out(self, person_id: str) -> bool:
        return bool((self.agent.state["pipeline"].get(person_id) or {}).get("opted_out"))

    def _evidence_for(self, text: str) -> str | None:
        lowered = text.lower()
        for marker, evidence_id in EVIDENCE_IDS.items():
            if marker in lowered:
                return evidence_id
        return None


def encode_tool_result(payload: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(payload)}], "structuredContent": payload}
