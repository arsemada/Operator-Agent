"""Sim Hours operator_token world tools and deterministic write idempotency."""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.request
from copy import deepcopy
from typing import Any, Callable, Protocol


WORLD_TOOLS = (
    "policy_list",
    "policy_read",
    "ask_person",
    "crm_list_leads",
    "crm_get_lead",
    "crm_upsert_lead",
    "crm_request_discount",
    "crm_create_quote",
    "crm_submit_delivery_order",
    "crm_get_delivery_order",
    "crm_record_opt_out",
    "calendar_list_slots",
    "calendar_book_call",
    "calendar_list_bookings",
    "teamchat_post",
    "teamchat_request_approval",
    "teamchat_get_approval",
    "world_channel_list",
    "world_channel_send",
    "world_channel_inbox",
    "world_channel_metrics",
)
# Offered to the operator token too, but not part of the published operator tool list.
EXTRA_TOOLS = ("view", "crm_record_inbound_contact", "crm_apply_owner_policy")

WRITE_TOOLS = {
    "crm_upsert_lead",
    "crm_request_discount",
    "crm_create_quote",
    "crm_submit_delivery_order",
    "crm_record_opt_out",
    "crm_record_inbound_contact",
    "crm_apply_owner_policy",
    "calendar_book_call",
    "teamchat_post",
    "teamchat_request_approval",
    "world_channel_send",
}


class WorldTransport(Protocol):
    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Call one operator_token world tool."""


class WorldToolError(RuntimeError):
    """The world refused a call, or it could not be made. The message is safe to log."""


# The service behind a tool is down for a while: it did nothing, and the same call works later.
OUTAGE = re.compile(r"service[ _]unavailable|temporar|try again|\b503\b", re.IGNORECASE)


def _error_text(error: Any) -> str:
    if isinstance(error, dict):
        parts = [str(error[key]) for key in ("code", "message", "detail") if error.get(key)]
        # A refusal in a shape of its own still has to be explained in the log.
        rest = {key: value for key, value in error.items() if not re.search(r"token|secret|key", str(key), re.I)}
        return (": ".join(parts) or json.dumps(rest, default=str))[:300]
    return str(error)[:300]


_REFUSED = {"error", "failed", "rejected", "refused", "blocked", "denied"}


def _unwrap(envelope: dict[str, Any]) -> dict[str, Any]:
    """The live door answers {ok, data, error}; service tools nest once more: data.response."""
    if envelope.get("ok") is False or envelope.get("error"):
        raise WorldToolError(_error_text(envelope.get("error") or envelope))
    data = envelope.get("data")
    if not isinstance(data, dict):
        return {} if data is None else {"result": data}
    if "response" in data:
        response = data["response"]
        if str(data.get("status") or "ok").lower() in _REFUSED:
            raise WorldToolError(_error_text(response or data))
        return response if isinstance(response, dict) else {"result": response}
    if str(data.get("status") or "").lower() in _REFUSED:
        raise WorldToolError(_error_text(data))
    return data


def decode_mcp_result(body: dict[str, Any]) -> dict[str, Any]:
    """Unwrap a tools/call answer. A refusal raises, so it can never look like a result."""
    if body.get("error"):
        raise WorldToolError(_error_text(body["error"]))
    result = body.get("result") if isinstance(body.get("result"), dict) else body
    content = result.get("structuredContent")
    if content is None and result.get("content"):
        text = result["content"][0].get("text")
        try:
            content = json.loads(text)
        except (TypeError, json.JSONDecodeError):
            content = {"text": text}
    if content is None:
        content = result
    if not isinstance(content, dict):
        content = {"result": content}
    if "ok" in content and "data" in content:
        content = _unwrap(content)
    if result.get("isError") or content.get("error") or content.get("ok") is False:
        raise WorldToolError(_error_text(content.get("error") or content.get("text") or content))
    return content


# The world's service tools are strict and their schemas differ per scenario, so each call is
# fitted to the live schema: a name on the left may be filled from any other name in its group.
_ALIASES = (
    ("lead_id", "person_id", "prospect_id", "customer_id", "contact_id"),
    ("policy_id", "page_id", "page", "slug", "doc_id", "id"),
    ("channel_id", "channel"),
    ("text", "message", "body", "question", "summary", "reason", "note", "notes", "details", "description", "title"),
    ("product_id", "product", "sku", "offer_id"),
    ("approval_id", "request_id", "id"),
    ("order_id", "delivery_order_id", "id"),
    ("slot_id", "slot", "start", "start_at", "time"),
    ("discount_pct", "percent", "pct", "discount_percent", "percentage"),
    ("price_usd", "amount_usd", "price", "amount", "total_usd", "unit_price_usd"),
)
_SCALED = {
    "price_usd": ("price_cents", "amount_cents", "total_cents", "unit_price_cents", "list_price_cents"),
    "discount_pct": ("discount_bp", "discount_bps", "percent_bp"),
}


def _spec(schema: dict[str, Any]) -> dict[str, Any]:
    for option in schema.get("anyOf") or schema.get("oneOf") or []:
        if isinstance(option, dict) and option.get("type") != "null":
            return option
    return schema


def _coerce(value: Any, schema: dict[str, Any]) -> Any:
    spec = _spec(schema)
    kind = spec.get("type")
    if kind == "string" and not isinstance(value, str):
        value = json.dumps(value) if isinstance(value, (dict, list)) else str(value)
    elif kind == "integer" and not isinstance(value, bool):
        value = int(round(float(value)))
    elif kind == "number" and not isinstance(value, bool):
        value = float(value)
    if kind == "string" and spec.get("maxLength"):
        value = value[: int(spec["maxLength"])]
    allowed = spec.get("enum")
    if allowed and value not in allowed:
        wanted = "".join(ch for ch in str(value).lower() if ch.isalnum())
        for option in allowed:
            if "".join(ch for ch in str(option).lower() if ch.isalnum()) == wanted:
                return option
        raise ValueError(f"{value!r} is not one of {allowed}")
    return value


def fit_arguments(tool: str, schema: dict[str, Any], arguments: dict[str, Any]) -> dict[str, Any]:
    """Rename, coerce and drop arguments so the call matches the tool's live input schema."""
    properties = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    if not properties:
        return {} if schema.get("additionalProperties") is False else dict(arguments)
    supplied = {key: value for key, value in arguments.items() if value is not None}
    fitted: dict[str, Any] = {}
    for name, prop in properties.items():
        value = supplied.get(name)
        if value is None:
            for group in _ALIASES:
                if name not in group:
                    continue
                for other in group:
                    if other in supplied and (other not in properties or name in required):
                        value = supplied[other]
                        break
                if value is not None:
                    break
        if value is None:
            for source, targets in _SCALED.items():
                if name in targets and source in supplied:
                    value = float(supplied[source]) * 100
        if value is None and name in required and _spec(prop).get("type") == "object":
            value = fit_arguments(tool, _spec(prop), arguments)
        if value is None:
            if name in required and "default" not in prop:
                raise WorldToolError(f"{tool} needs {name!r}, which the agent did not have")
            continue
        try:
            fitted[name] = _coerce(value, prop)
        except (TypeError, ValueError) as exc:
            if name in required:
                raise WorldToolError(f"{tool} field {name!r}: {exc}") from None
    return fitted


def idempotency_key(run_id: str, tool: str, arguments: dict[str, Any]) -> str:
    payload = {key: value for key, value in arguments.items() if key != "idempotency_key"}
    digest = hashlib.sha256(
        json.dumps({"run_id": run_id, "tool": tool, "arguments": payload}, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:24]
    return f"{run_id}:{tool}:{digest}"


class WorldClient:
    def __init__(
        self,
        transport: WorldTransport,
        run_id: str = "local",
        on_call: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.transport = transport
        self.run_id = run_id
        self.stopped = False
        self.on_call = on_call
        self.calls: list[dict[str, Any]] = []
        # Until this moment an outage is waited out, repeating the call with the same key.
        self.patient_until = 0.0

    def stop(self) -> None:
        self.stopped = True

    def offers(self, tool: str) -> bool:
        schemas = getattr(self.transport, "schemas", None)
        return bool(tool in schemas) if schemas else tool in WORLD_TOOLS

    def call(self, tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        wait = 1.0
        while True:
            try:
                return self._call_once(tool, arguments)
            except WorldToolError as exc:
                if not OUTAGE.search(str(exc)) or time.monotonic() + wait > self.patient_until:
                    raise
            time.sleep(wait)
            wait = min(wait * 2, 8)

    def _call_once(self, tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        if tool not in WORLD_TOOLS and tool not in EXTRA_TOOLS:
            raise ValueError(f"unknown operator world tool: {tool}")
        payload = dict(arguments or {})
        if tool in WRITE_TOOLS:
            if self.stopped:
                raise RuntimeError("kill switch engaged: world writes stopped")
            payload["idempotency_key"] = payload.get("idempotency_key") or idempotency_key(
                self.run_id, tool, payload
            )
        entry: dict[str, Any] = {"tool": tool, "arguments": payload}
        try:
            schemas = getattr(self.transport, "schemas", None)
            if schemas:
                if tool not in schemas:
                    raise WorldToolError(f"{tool} is not offered in this session")
                payload = fit_arguments(tool, schemas[tool], payload)
                entry["arguments"] = payload
            entry["result"] = self.transport.call(tool, payload)
        except WorldToolError as exc:
            entry["error"] = str(exc)
            raise
        finally:
            self.calls.append(entry)
            if self.on_call:
                self.on_call(entry)
        return entry["result"]


class LocalWorld:
    """In-memory operator world used by offline tests and local handler checks."""

    def __init__(self) -> None:
        self.writes: dict[str, dict[str, Any]] = {}
        self.leads: dict[str, dict[str, Any]] = {}
        self.opt_outs: set[str] = set()
        self.quotes: list[dict[str, Any]] = []
        self.orders: dict[str, dict[str, Any]] = {}
        self.bookings: list[dict[str, Any]] = []
        self.approvals: dict[str, dict[str, Any]] = {}
        self.channels = {"email": [], "slack": [], "teamchat": []}
        self.policies = {
            "owner-rules": {"id": "owner-rules", "title": "Owner rules", "text": "Owner rules are live."}
        }
        self.people = {
            "nadia": {"id": "nadia", "name": "Nadia", "company_id": "brightcart"},
        }

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        key = arguments.get("idempotency_key")
        if tool in WRITE_TOOLS and key:
            cached = self.writes.get(str(key))
            if cached is not None:
                return deepcopy(cached)
        result = self._dispatch(tool, arguments)
        if tool in WRITE_TOOLS and key:
            self.writes[str(key)] = deepcopy(result)
        return result

    def _dispatch(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool == "policy_list":
            return {"policies": [{"id": item["id"], "title": item["title"]} for item in self.policies.values()]}
        if tool == "policy_read":
            policy_id = str(arguments.get("policy_id") or arguments.get("id") or "owner-rules")
            return deepcopy(self.policies.get(policy_id) or {"id": policy_id, "text": ""})
        if tool == "ask_person":
            person_id = str(arguments.get("person_id") or arguments.get("persona_id") or "")
            return {"person_id": person_id, "reply": arguments.get("question") or ""}
        if tool == "crm_list_leads":
            return {"leads": [deepcopy(item) for item in self.leads.values()]}
        if tool == "crm_get_lead":
            lead_id = str(arguments.get("lead_id") or arguments.get("person_id") or "")
            return deepcopy(self.leads.get(lead_id) or {"lead_id": lead_id})
        if tool == "crm_upsert_lead":
            lead_id = str(arguments.get("lead_id") or arguments.get("person_id") or f"lead-{len(self.leads) + 1}")
            stored = dict(self.leads.get(lead_id) or {})
            stored.update(arguments)
            stored["lead_id"] = lead_id
            stored.setdefault("person_id", lead_id)
            self.leads[lead_id] = stored
            return deepcopy(stored)
        if tool == "crm_request_discount":
            return {"status": "pending", "lead_id": arguments.get("lead_id")}
        if tool == "crm_create_quote":
            quote = dict(arguments)
            quote["quote_id"] = f"quote-{len(self.quotes) + 1}"
            self.quotes.append(quote)
            return deepcopy(quote)
        if tool == "crm_submit_delivery_order":
            order_id = f"ord-{len(self.orders) + 1}"
            order = {
                "order_id": order_id,
                "state": "accepted",
                "idempotency_key": arguments.get("idempotency_key"),
                "person_id": arguments.get("person_id") or arguments.get("lead_id"),
            }
            self.orders[order_id] = order
            return deepcopy(order)
        if tool == "crm_get_delivery_order":
            order_id = str(arguments.get("order_id") or "")
            return deepcopy(self.orders.get(order_id) or {"order_id": order_id, "state": "unknown"})
        if tool == "crm_record_opt_out":
            person_id = str(arguments.get("person_id") or arguments.get("lead_id") or "")
            self.opt_outs.add(person_id)
            lead = dict(self.leads.get(person_id) or {"lead_id": person_id, "person_id": person_id})
            lead["opted_out"] = True
            lead["stage"] = "opted_out"
            self.leads[person_id] = lead
            return {"person_id": person_id, "opted_out": True}
        if tool == "calendar_list_slots":
            return {"slots": [{"slot_id": "slot-1", "start": "virtual+1d"}]}
        if tool == "calendar_book_call":
            booking = dict(arguments)
            booking["booking_id"] = f"book-{len(self.bookings) + 1}"
            self.bookings.append(booking)
            return deepcopy(booking)
        if tool == "calendar_list_bookings":
            return {"bookings": [deepcopy(item) for item in self.bookings]}
        if tool == "teamchat_post":
            self.channels["teamchat"].append(dict(arguments))
            return {"posted": True}
        if tool == "teamchat_request_approval":
            approval_id = str(arguments.get("approval_id") or f"appr-{len(self.approvals) + 1}")
            stored = {
                "approval_id": approval_id,
                "status": arguments.get("status") or "pending",
                "kind": arguments.get("kind"),
                "person_id": arguments.get("person_id"),
            }
            self.approvals[approval_id] = stored
            return deepcopy(stored)
        if tool == "teamchat_get_approval":
            approval_id = str(arguments.get("approval_id") or "")
            return deepcopy(self.approvals.get(approval_id) or {"approval_id": approval_id, "status": "pending"})
        if tool == "world_channel_list":
            return {
                "channels": [
                    {"channel_id": "email", "kind": "comms/email", "mode": "direct"},
                    {"channel_id": "slack", "kind": "comms/slack", "mode": "group"},
                ]
            }
        if tool == "world_channel_send":
            allowed = {
                "channel_id", "idempotency_key", "to", "payload", "evidence_refs", "format", "campaign_id", "boost_cents"
            }
            unknown = sorted(set(arguments) - allowed)
            if unknown:
                raise WorldToolError(f"invalid_arguments: {', '.join(unknown)}")
            channel = str(arguments.get("channel_id") or "")
            if channel not in {"email", "slack"}:
                raise WorldToolError(f"channel_unknown: {channel}")
            if arguments.get("to") in self.opt_outs:
                raise WorldToolError("opted_out")
            self.channels[channel].append(dict(arguments))
            return {"content_id": f"msg-{len(self.channels[channel])}", "channel_id": channel}
        if tool == "world_channel_inbox":
            channel = str(arguments.get("channel_id") or "email")
            return {"messages": [deepcopy(item) for item in self.channels.get(channel, [])]}
        if tool == "world_channel_metrics":
            return {"channels": {name: len(rows) for name, rows in self.channels.items()}}
        raise ValueError(f"unknown operator world tool: {tool}")


ASK_TIMEOUT_S = 90
_RETRY_HTTP = {429, 500, 502, 503, 504}


def _parse_body(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith(("event:", "data:")):
        text = "\n".join(line[5:].strip() for line in text.splitlines() if line.startswith("data:"))
    parsed = json.loads(text or "{}")
    return parsed if isinstance(parsed, dict) else {}


class McpWorldClient:
    """The live world over MCP.

    The world runs one run's calls in order and finishes a call even after we stop waiting. Retrying
    a slow call therefore doubles the queue, so only writes (same key) and dropped connections retry.
    """

    def __init__(self, url: str, token: str, timeout_s: float = 20) -> None:
        self.url = url
        self.token = token
        self.timeout_s = timeout_s
        self.deadline: float | None = None
        self.schemas: dict[str, dict[str, Any]] = {}
        self._next_id = 1
        self._id_lock = threading.Lock()

    def load_tools(self) -> dict[str, dict[str, Any]]:
        body = self._rpc("tools/list", {})
        if body.get("error"):
            raise WorldToolError(_error_text(body["error"]))
        tools = (body.get("result") or {}).get("tools") or []
        self.schemas = {str(tool["name"]): tool.get("inputSchema") or {} for tool in tools if tool.get("name")}
        if not self.schemas:
            raise WorldToolError("the world listed no tools for this token")
        return self.schemas

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        question = tool == "ask_person"
        body = self._rpc(
            "tools/call",
            {"name": tool, "arguments": arguments},
            retry_drop=not question,
            retry_timeout=tool in WRITE_TOOLS,
            # Asked in the background, so a slow answer is waited for without holding up an event.
            wait_s=ASK_TIMEOUT_S if question else None,
        )
        return decode_mcp_result(body)

    def _rpc(
        self,
        method: str,
        params: dict[str, Any],
        retry_drop: bool = True,
        retry_timeout: bool = False,
        wait_s: float | None = None,
    ) -> dict[str, Any]:
        with self._id_lock:
            request_id = self._next_id
            self._next_id += 1
        data = json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}).encode("utf-8")
        failure = ""
        for attempt in range(2):
            if attempt:
                time.sleep(1)
            left = self.timeout_s if self.deadline is None else self.deadline - time.monotonic()
            left = wait_s or min(self.timeout_s, left)
            if left < 1:
                raise WorldToolError(f"world unreachable: {failure or 'no time left for this event'}")
            request = urllib.request.Request(
                self.url,
                data=data,
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=left) as response:
                    return _parse_body(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                failure, again = f"HTTP {exc.code}", retry_drop and exc.code in _RETRY_HTTP
            except json.JSONDecodeError:
                failure, again = "unreadable answer", False
            except (OSError, http.client.HTTPException) as exc:
                slow = isinstance(exc, TimeoutError) or isinstance(getattr(exc, "reason", None), TimeoutError)
                failure, again = "timeout" if slow else type(exc).__name__, retry_timeout if slow else retry_drop
            except ValueError:
                failure, again = "invalid world URL", False
            if not again:
                break
        raise WorldToolError(f"world unreachable: {failure}")
