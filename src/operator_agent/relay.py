"""Relay inbox loop and a local MCP HTTP surface for operator@1.0.0."""

from __future__ import annotations

import http.client
import json
import os
import queue
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from src.operator_agent.operator_handler import OPERATOR_TOOLS, OperatorHandler, encode_tool_result
from src.operator_agent.world import decode_mcp_result


class RelayClient:
    def __init__(self, url: str, relay_key: str) -> None:
        self.url = url
        self.relay_key = relay_key
        self._next_id = 1
        self._session_id = ""
        self._ready = False

    def connect(self) -> None:
        if self._ready:
            return
        try:
            self._rpc(
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "operator-agent", "version": "1.0.0"},
                },
            )
            self._notify("notifications/initialized")
        except Exception:
            pass
        self._ready = True

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        self.connect()
        body = self._rpc("tools/call", {"name": name, "arguments": arguments or {}})
        try:
            return decode_mcp_result(body)
        except RuntimeError:
            return {}

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.relay_key}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        payload = {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params}
        self._next_id += 1
        return self._post(payload)

    def _notify(self, method: str) -> None:
        self._post({"jsonrpc": "2.0", "method": method})

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=35) as response:
            session_id = response.headers.get("Mcp-Session-Id") or response.headers.get("mcp-session-id")
            if session_id:
                self._session_id = session_id
            raw = response.read().decode("utf-8")
        if not raw.strip():
            return {}
        return _parse_mcp_body(raw)


_TRANSIENT_HTTP = {429, 500, 502, 503, 504}
_POLL_BACKOFF_S = (1, 2, 5)
_SEND_RETRIES = 2
_CATCH_UP_EVERY_S = 15
# Sim Hours allows 4 concurrent long-polls; 3 leaves room for a restart overlap.
_POLLERS = 3
_READ_ONLY_TOOLS = {"describe", "health", "status"}
_SLOW_TOOLS = {"start_session", "deliver"}


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in _TRANSIENT_HTTP
    return isinstance(
        exc,
        (
            http.client.RemoteDisconnected,
            urllib.error.URLError,
            TimeoutError,
            ConnectionResetError,
            OSError,
        ),
    )


def _say(text: str) -> None:
    # One write per line: the pollers print at the same time.
    sys.stdout.write(f"relay: {time.strftime('%H:%M:%SZ', time.gmtime())} {text}\n")
    sys.stdout.flush()


def _warn(action: str, exc: BaseException) -> None:
    status = f" HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else ""
    _say(f"{action} failed ({type(exc).__name__}{status})")


def _send_with_retry(
    client: Any,
    name: str,
    arguments: dict[str, Any],
    sleeper: Callable[[float], None],
) -> dict[str, Any] | None:
    """Return the relay's answer, or None when every attempt failed."""
    last_error: BaseException | None = None
    for attempt in range(_SEND_RETRIES + 1):
        try:
            return client.call(name, arguments) or {}
        except Exception as exc:
            if not _is_transient(exc):
                raise
            last_error = exc
            if attempt < _SEND_RETRIES:
                sleeper(_POLL_BACKOFF_S[min(attempt, len(_POLL_BACKOFF_S) - 1)])
    if last_error is not None:
        _warn(name, last_error)
    return None


class _Inbox:
    """State shared by the pollers: which messages are taken, and the handler lock."""

    def __init__(self) -> None:
        self.guard = threading.Lock()
        self.handler_lock = threading.Lock()
        self.taken: set[str] = set()

    def claim(self, message_id: str) -> bool:
        with self.guard:
            if message_id in self.taken:
                return False
            self.taken.add(message_id)
            return True

    def release(self, message_id: str) -> None:
        with self.guard:
            self.taken.discard(message_id)


def _answer(handler: OperatorHandler, inbox: _Inbox, item: dict[str, Any]) -> dict[str, Any]:
    kind = item.get("kind")
    tool = str(item.get("tool") or "")
    if kind == "health":
        return handler.describe()
    if kind == "probe":
        return {"status": 200, "body": handler.describe()}
    if kind == "webhook":
        return {}
    if kind != "call":
        return {"status": "ignored"}
    args = item.get("args") or {}
    if tool in _READ_ONLY_TOOLS:
        return handler.handle(tool, args)
    if tool == "stop":
        handler.halt()
    with inbox.handler_lock:
        return handler.handle(tool, args)


def _process(
    handler: OperatorHandler,
    inbox: _Inbox,
    client: Any,
    item: dict[str, Any],
    sleeper: Callable[[float], None],
) -> None:
    started = time.monotonic()
    message_id = str(item.get("message_id") or "")
    if not message_id or not inbox.claim(message_id):
        return
    label = str(item.get("tool") or item.get("kind") or "")
    replied = None
    try:
        # Only slow tools need the ack; elsewhere it just eats into a 5 s deadline.
        if item.get("kind") == "call" and label in _SLOW_TOOLS:
            _send_with_retry(client, "endpoint_inbox_ack", {"message_id": message_id}, sleeper)
        reply: dict[str, Any] = {"message_id": message_id}
        try:
            reply["output"] = _answer(handler, inbox, item)
        except Exception as exc:
            _say(f"{label} handler error ({type(exc).__name__})")
            reply["error"] = {"code": "handler_error"}
        replied = _send_with_retry(client, "endpoint_reply", reply, sleeper)
        outcome = "not sent" if replied is None else str(replied.get("status") or "unknown")
        _say(f"{label} reply {outcome} in {time.monotonic() - started:.1f}s")
    finally:
        if replied is None:
            inbox.release(message_id)


def _poll_loop(
    handler: OperatorHandler,
    inbox: _Inbox,
    client: Any,
    sleeper: Callable[[float], None],
    once: bool = False,
) -> None:
    backoff = 0
    lost_at = 0.0
    while True:
        try:
            nxt = client.call("endpoint_inbox_next", {"wait_s": 20})
        except Exception as exc:
            if not _is_transient(exc):
                raise
            if not backoff:
                lost_at = time.monotonic()
                _warn("poll", exc)
            sleeper(_POLL_BACKOFF_S[min(backoff, len(_POLL_BACKOFF_S) - 1)])
            backoff += 1
            continue
        if backoff:
            _say(f"connection back after {time.monotonic() - lost_at:.0f}s; events due meanwhile may be lost")
        backoff = 0
        item = nxt.get("item") if isinstance(nxt, dict) else None
        if item:
            _process(handler, inbox, client, item, sleeper)
        if once:
            return


def _catch_up_loop(handler: OperatorHandler, inbox: _Inbox, sleeper: Callable[[float], None]) -> None:
    while True:
        sleeper(_CATCH_UP_EVERY_S)
        if not handler.unfinished():
            continue
        with inbox.handler_lock:
            try:
                handler.catch_up()
            except Exception as exc:
                _say(f"catch-up error ({type(exc).__name__})")


def run_relay(
    handler: OperatorHandler,
    url: str,
    relay_key: str,
    once: bool = False,
    client: Any | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> None:
    """Serve the inbox until interrupted; a run's ``stop`` does not end the process."""
    sleeper = sleeper or time.sleep
    inbox = _Inbox()
    if client is not None or once:
        client = client or RelayClient(url, relay_key)
        client.connect()
        _say("polling")
        _poll_loop(handler, inbox, client, sleeper, once=once)
        return
    failed: queue.Queue[BaseException] = queue.Queue()

    def work() -> None:
        try:
            own = RelayClient(url, relay_key)
            own.connect()
            _poll_loop(handler, inbox, own, sleeper)
        except BaseException as exc:
            failed.put(exc)

    for number in range(_POLLERS):
        threading.Thread(target=work, name=f"relay-{number}", daemon=True).start()
    threading.Thread(target=_catch_up_loop, args=(handler, inbox, sleeper), name="catch-up", daemon=True).start()
    _say(f"polling with {_POLLERS} workers")
    while True:
        try:
            raise failed.get(timeout=1)
        except queue.Empty:
            continue


def serve_mcp(handler: OperatorHandler, host: str = "127.0.0.1", port: int = 8787) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = json.dumps(handler.describe()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length)
            request = json.loads(raw.decode("utf-8") or "{}")
            method = request.get("method")
            req_id = request.get("id")
            if method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "operator-agent", "version": "1.0.0"},
                    "capabilities": {"tools": {}},
                }
            elif method == "tools/list":
                result = {
                    "tools": [
                        {"name": name, "description": f"operator@1.0.0 {name}", "inputSchema": {"type": "object"}}
                        for name in OPERATOR_TOOLS
                    ]
                }
            elif method == "tools/call":
                params = request.get("params") or {}
                output = handler.handle(str(params.get("name") or ""), params.get("arguments") or {})
                result = encode_tool_result(output)
            elif method == "notifications/initialized":
                self.send_response(202)
                self.end_headers()
                return
            else:
                result = {"error": "unknown method"}
            body = json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    ThreadingHTTPServer((host, port), Handler).serve_forever()


def _parse_mcp_body(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("event:") or text.startswith("data:"):
        chunks = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
        text = "\n".join(chunks) or text
    parsed = json.loads(text or "{}")
    return parsed if isinstance(parsed, dict) else {}


def relay_settings() -> tuple[str, str]:
    url = (
        os.environ.get("SIMHOURS_RELAY_URL", "").strip()
        or os.environ.get("OPERATOR_RELAY_URL", "").strip()
        or "https://simhours.10academy.org/api/mcp/relay"
    )
    key = os.environ.get("SIMHOURS_RELAY_KEY", "").strip() or os.environ.get("OPERATOR_RELAY_KEY", "").strip()
    if not key:
        raise RuntimeError("relay mode requires SIMHOURS_RELAY_KEY")
    return url, key


def serve_port() -> int:
    raw = os.environ.get("OPERATOR_OPERATOR_PORT", "8787").strip() or "8787"
    return int(raw)


def default_handler(root: Path, data_dir: Path) -> OperatorHandler:
    return OperatorHandler(root=root, data_dir=data_dir)
