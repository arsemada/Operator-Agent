import http.client
import threading
from pathlib import Path

from src.operator_agent.operator_handler import OperatorHandler
from src.operator_agent.relay import _Inbox, _process, run_relay
from src.operator_agent.world import WRITE_TOOLS, LocalWorld, WorldClient, idempotency_key


ROOT = Path(__file__).resolve().parents[1]


def make_handler(tmp_path: Path) -> tuple[OperatorHandler, LocalWorld]:
    world = LocalWorld()
    handler = OperatorHandler(root=ROOT, data_dir=tmp_path, world=WorldClient(world, run_id="run-1"))
    handler.start_session({"run_id": "run-1"})
    return handler, world


def test_describe_is_ready_for_health_check(tmp_path: Path) -> None:
    handler, _world = make_handler(tmp_path)
    health = handler.handle("describe")
    assert health == {
        "contract_version": "1",
        "name": "Operator Agent",
        "version": "1.0.0",
        "contract": "operator",
    }
    assert set(handler.tools()) == {"describe", "start_session", "deliver", "status", "stop"}
    assert handler.world_tools() == [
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
    ]


def test_start_session_returns_accepted(tmp_path: Path) -> None:
    handler, _world = make_handler(tmp_path)
    assert handler.start_session({"run_id": "run-1"}) == {"accepted": True}


def test_write_tools_use_deterministic_idempotency_keys(tmp_path: Path) -> None:
    handler, world = make_handler(tmp_path)
    first = handler.world.call("crm_upsert_lead", {"person_id": "nadia", "stage": "open"})
    second = handler.world.call("crm_upsert_lead", {"person_id": "nadia", "stage": "open"})
    assert first["lead_id"] == second["lead_id"]
    assert len(world.leads) == 1
    key = idempotency_key("run-1", "crm_upsert_lead", {"person_id": "nadia", "stage": "open"})
    assert key.startswith("run-1:crm_upsert_lead:")
    assert "crm_upsert_lead" in WRITE_TOOLS


def test_owner_changed_applies_price_immediately(tmp_path: Path) -> None:
    handler, _world = make_handler(tmp_path)
    result = handler.deliver(
        {
            "event_id": "del-1",
            "event_type": "owner.changed",
            "payload": {"pilot_price_usd": 1200},
        }
    )
    assert result["status"] == "handled"
    assert handler.agent.live_offer()["pilot_price_usd"] == 1200


def test_tick_polls_pending_teamchat_approvals(tmp_path: Path) -> None:
    handler, world = make_handler(tmp_path)
    waiting = handler.deliver(
        {
            "event_id": "del-mail",
            "event_type": "mail.received",
            "payload": {"person_id": "maya", "text": "We need 30 percent off the pilot."},
        }
    )
    assert waiting["status"] == "handled"
    approval_id = next(iter(handler.pending_approvals))
    world.approvals[approval_id]["status"] = "approved"
    tick = handler.deliver({"event_id": "del-tick", "event_type": "tick"})
    assert tick["status"] == "handled"
    assert handler.agent.state["approvals"][-1]["status"] == "approved"


def test_send_checks_opt_out_and_requires_evidence_for_claims(tmp_path: Path) -> None:
    handler, world = make_handler(tmp_path)
    handler.world.call("crm_record_opt_out", {"person_id": "omar"})
    blocked = handler.send_world("omar", "Checking in on the pilot.")
    assert blocked["sent"] is False
    assert blocked["reason"] == "prospect opted out"

    refused = handler.send_world("nadia", "Our platform is hosted SaaS for every repo.")
    assert refused["sent"] is False

    allowed = handler.send_world("nadia", "The harness is a local relay worker, not hosted SaaS.")
    assert allowed["sent"] is True

    sent = handler.send_world("nadia", "Run 8 served 141 requests on 1.0.0 and 170 on 1.1.0.")
    assert sent["sent"] is True
    assert world.channels["email"][-1]["evidence_refs"] == ["week2-run8"]
    assert world.channels["email"][-1]["idempotency_key"]


def test_stop_engages_kill_switch_and_blocks_writes(tmp_path: Path) -> None:
    handler, _world = make_handler(tmp_path)
    stopped = handler.stop()
    assert stopped == {"stopped": True}
    assert handler.status()["state"] == "stopped"
    assert handler.agent.state["kill_switch"] is True
    ignored = handler.deliver(
        {
            "event_id": "del-after-stop",
            "event_type": "mail.received",
            "payload": {"person_id": "nadia", "text": "Hello"},
        }
    )
    assert ignored["status"] == "ignored"
    assert ignored["summary"] == "session stopped"
    try:
        handler.world.call("world_channel_send", {"person_id": "nadia", "text": "nope"})
        raised = False
    except RuntimeError as exc:
        raised = "world writes stopped" in str(exc)
    assert raised is True


def test_chat_message_and_unknown_person_are_handled(tmp_path: Path) -> None:
    handler, world = make_handler(tmp_path)
    chat = handler.deliver(
        {
            "event_id": "chat-1",
            "event_type": "chat.message",
            "payload": {"person_id": "nadia", "text": "Which pilot price is current?"},
        }
    )
    assert chat["status"] == "handled"
    unseen = handler.deliver(
        {
            "event_id": "mail-unseen",
            "event_type": "mail.received",
            "payload": {"person_id": "ravi", "company_id": "unseen", "text": "Hello"},
        }
    )
    assert unseen["status"] == "handled"
    assert any(item.get("to") == "ravi" for item in world.channels["email"])


def test_run_relay_survives_remote_disconnected_poll(tmp_path: Path) -> None:
    handler, _world = make_handler(tmp_path)
    sleeps: list[float] = []

    class FlakyClient:
        def __init__(self) -> None:
            self.polls = 0
            self.replies: list[dict] = []

        def connect(self) -> None:
            return None

        def call(self, name: str, arguments: dict | None = None) -> dict:
            if name == "endpoint_inbox_next":
                self.polls += 1
                if self.polls == 1:
                    raise http.client.RemoteDisconnected("closed")
                return {
                    "item": {
                        "message_id": "msg-health",
                        "kind": "health",
                        "tool": "describe",
                        "args": {},
                    }
                }
            if name == "endpoint_reply":
                self.replies.append(dict(arguments or {}))
            return {"status": "accepted"}

    client = FlakyClient()
    run_relay(
        handler,
        "https://example.invalid/relay",
        "relay-key",
        once=True,
        client=client,
        sleeper=sleeps.append,
    )
    assert client.polls == 2
    assert sleeps == [1]
    assert client.replies[0]["message_id"] == "msg-health"
    assert client.replies[0]["output"] == {
        "contract_version": "1",
        "name": "Operator Agent",
        "version": "1.0.0",
        "contract": "operator",
    }


def test_duplicate_deliver_returns_first_answer(tmp_path: Path) -> None:
    handler, _world = make_handler(tmp_path)
    first = handler.deliver({"event_id": "same", "event_type": "tick"})
    second = handler.deliver({"event_id": "same", "event_type": "owner.changed", "payload": {"pilot_price_usd": 1}})
    assert second == first
    assert handler.agent.live_offer()["pilot_price_usd"] != 1


def test_deliver_answers_with_the_event_id(tmp_path: Path) -> None:
    handler, _world = make_handler(tmp_path)
    assert handler.status()["state"] == "working"
    result = handler.deliver({"event_id": "evt-1", "kind": "tick", "payload": {}, "virtual_now": "2026-01-05"})
    assert result["event_id"] == "evt-1"
    assert result["status"] == "handled"


class RecordingClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def call(self, name: str, arguments: dict | None = None) -> dict:
        self.calls.append((name, dict(arguments or {})))
        return {"status": "accepted"}


def _call(message_id: str, tool: str, args: dict | None = None) -> dict:
    return {"message_id": message_id, "kind": "call", "tool": tool, "args": args or {}}


def test_relay_keeps_serving_after_stop(tmp_path: Path) -> None:
    handler, _world = make_handler(tmp_path)
    inbox, client = _Inbox(), RecordingClient()
    for item in (_call("m1", "stop"), _call("m2", "start_session", {"run_id": "run-2"}), _call("m3", "status")):
        _process(handler, inbox, client, item, lambda _s: None)
    replies = [args["output"] for name, args in client.calls if name == "endpoint_reply"]
    assert replies[0] == {"stopped": True}
    assert replies[1] == {"accepted": True}
    assert replies[2]["state"] == "working"
    assert replies[2]["run_id"] == "run-2"


def test_health_and_halt_do_not_wait_for_a_slow_delivery(tmp_path: Path) -> None:
    handler, _world = make_handler(tmp_path)
    inbox, client = _Inbox(), RecordingClient()
    with inbox.handler_lock:
        _process(handler, inbox, client, {"message_id": "h1", "kind": "health", "tool": "describe"}, lambda _s: None)
        assert [name for name, _args in client.calls] == ["endpoint_reply"]
        stopper = threading.Thread(target=_process, args=(handler, inbox, client, _call("s1", "stop"), lambda _s: None))
        stopper.start()
        for _ in range(200):
            if handler.world.stopped:
                break
            threading.Event().wait(0.01)
        assert handler.world.stopped is True
    stopper.join(timeout=5)
    assert not stopper.is_alive()


def test_duplicate_message_is_processed_once(tmp_path: Path) -> None:
    handler, _world = make_handler(tmp_path)
    inbox, client = _Inbox(), RecordingClient()
    for _ in range(2):
        _process(handler, inbox, client, _call("same", "status"), lambda _s: None)
    assert [name for name, _args in client.calls] == ["endpoint_reply"]
