"""Swappable adapters for model drafting, mail, Factory orders, and market loading."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from copy import deepcopy
from pathlib import Path
from typing import Any, Protocol


STUB_PROVIDERS = {"", "stub", "none", "local", "memory", "inmemory"}
LIVE_MODEL_PROVIDERS = {"openai", "anthropic", "gemini"}
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_TOKEN_USD = 0.000002
OPENROUTER_FALLBACK_COST_USD = 0.01
SECRET_ENV_VARS = (
    "OPERATOR_MODEL_API_KEY",
    "OPERATOR_MAIL_API_KEY",
    "OPERATOR_FACTORY_API_KEY",
)


class ModelAdapter(Protocol):
    def draft(self, task: str, context: dict[str, Any]) -> tuple[str, float]:
        """Return drafted text and the USD cost of that draft."""


class MailAdapter(Protocol):
    def send(self, message: dict[str, Any]) -> dict[str, Any]:
        """Deliver one outbound message."""

    def list_messages(self) -> list[dict[str, Any]]:
        """Return stored messages."""


class FactoryAdapter(Protocol):
    def submit_order(self, order: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        """Submit a Factory v1 order, reusing the same key."""


class MarketAdapter(Protocol):
    def load(self) -> dict[str, Any]:
        """Return the companies/people market dict."""


class StubModelAdapter:
    """Deterministic drafts that match the current starter runtime."""

    def draft(self, task: str, context: dict[str, Any]) -> tuple[str, float]:
        offer = context.get("offer") or {}
        if task == "outreach":
            text = (
                f"Pilot price is {offer['pilot_price_usd']} USD. "
                f"Offer version {offer['version']}. "
                "Larkspur planning on Run 8 used 0 tokens and 0.00 USD."
            )
            return text, 0.0
        if task == "conversation_limit":
            return (
                "Non-Larkspur repos are not proven without custom planning rules. "
                "The harness is a local relay worker, not hosted SaaS.",
                0.0,
            )
        if task == "conversation_reply":
            text = f"Current pilot price is {offer['pilot_price_usd']} USD on offer {offer['version']}."
            commitments = context.get("commitments") or []
            if commitments:
                text += " " + commitments[-1]["evidence"]
            return text, 0.0
        raise ValueError(f"unknown draft task: {task}")


class OpenRouterModelAdapter:
    """Live OpenRouter chat-completions drafter. Policy stays in runtime.py."""

    def __init__(self, api_key: str | None = None, model_name: str | None = None) -> None:
        self.api_key = (api_key if api_key is not None else os.environ.get("OPERATOR_MODEL_API_KEY", "")).strip()
        self.model_name = (model_name if model_name is not None else os.environ.get("OPERATOR_MODEL_NAME", "")).strip()
        if not self.api_key:
            raise NotImplementedError("live mode requires OPERATOR_MODEL_API_KEY")
        if not self.model_name:
            raise NotImplementedError("live mode requires OPERATOR_MODEL_NAME")
        self.last_metadata: dict[str, Any] = {}

    def draft(self, task: str, context: dict[str, Any]) -> tuple[str, float]:
        payload = {
            "model": self.model_name,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Draft a short B2B sales message from the supplied task and context. "
                        "Return only the message text."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps({"task": task, "context": context}, default=str),
                },
            ],
        }
        request = urllib.request.Request(
            OPENROUTER_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise RuntimeError(self._redact(f"OpenRouter HTTP {exc.code}")) from None
        except urllib.error.URLError as exc:
            raise RuntimeError(self._redact(f"OpenRouter request failed: {exc.reason}")) from None
        except Exception as exc:
            raise RuntimeError(self._redact(f"OpenRouter request failed: {exc}")) from None

        try:
            body = json.loads(raw)
            text = str(body["choices"][0]["message"]["content"]).strip()
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise RuntimeError(self._redact(f"OpenRouter response was not usable: {exc}")) from None
        if not text:
            raise RuntimeError("OpenRouter response contained empty draft text")

        cost_usd, source = self._cost_from_response(body)
        self.last_metadata = {
            "provider": "openrouter",
            "model": self.model_name,
            "cost_source": source,
            "cost_usd": cost_usd,
        }
        return text, cost_usd

    def _cost_from_response(self, body: dict[str, Any]) -> tuple[float, str]:
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        if usage.get("cost") is not None:
            return float(usage["cost"]), "usage.cost"
        total_tokens = usage.get("total_tokens")
        if total_tokens is None:
            prompt_tokens = usage.get("prompt_tokens")
            completion_tokens = usage.get("completion_tokens")
            if prompt_tokens is not None or completion_tokens is not None:
                total_tokens = int(prompt_tokens or 0) + int(completion_tokens or 0)
        if total_tokens is not None:
            return float(total_tokens) * OPENROUTER_TOKEN_USD, "token_estimate"
        return OPENROUTER_FALLBACK_COST_USD, "fallback"

    def _redact(self, text: str) -> str:
        redacted = str(text)
        if self.api_key:
            redacted = redacted.replace(self.api_key, "[redacted]")
        return redacted


class InMemoryMailAdapter:
    def __init__(self, messages: list[dict[str, Any]] | None = None) -> None:
        self.messages = messages if messages is not None else []

    def send(self, message: dict[str, Any]) -> dict[str, Any]:
        self.messages.append(message)
        return message

    def list_messages(self) -> list[dict[str, Any]]:
        return list(self.messages)


class LocalFactoryAdapter:
    def __init__(self) -> None:
        self._orders: dict[str, dict[str, Any]] = {}

    def submit_order(self, order: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        existing = self._orders.get(idempotency_key)
        if existing is not None:
            return deepcopy(existing)
        stored = dict(order)
        stored["idempotency_key"] = idempotency_key
        stored.setdefault("order_id", f"ord-{len(self._orders) + 1}")
        stored.setdefault("state", "accepted")
        stored.setdefault("contract", "factory.v1")
        self._orders[idempotency_key] = stored
        return deepcopy(stored)


class JsonMarketAdapter:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> dict[str, Any]:
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        companies = payload.get("companies")
        if not isinstance(companies, list) or not companies:
            raise ValueError(f"{self.path} has no companies")
        for company in companies:
            if not company.get("id") or not isinstance(company.get("people"), list):
                raise ValueError(f"{self.path} has an invalid company entry")
            for person in company["people"]:
                if not person.get("id"):
                    raise ValueError(f"{self.path} has a person without an id")
        return payload


def _provider_name(explicit: str | None, env_name: str, default: str = "stub") -> str:
    return (explicit or os.environ.get(env_name) or default).strip().lower()


def _require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise NotImplementedError(f"live mode requires {name}")
    return value


def _is_stub(name: str) -> bool:
    return name in STUB_PROVIDERS


def build_model_adapter(provider: str | None = None) -> ModelAdapter:
    name = _provider_name(provider, "OPERATOR_MODEL_PROVIDER")
    if _is_stub(name):
        return StubModelAdapter()
    _require_env("OPERATOR_MODEL_API_KEY")
    _require_env("OPERATOR_MODEL_NAME")
    if name == "openrouter":
        return OpenRouterModelAdapter()
    if name in LIVE_MODEL_PROVIDERS:
        raise NotImplementedError(
            f"live model provider {name!r} is not wired yet; missing live model endpoint implementation"
        )
    raise NotImplementedError(f"unknown model provider {name!r}; missing live model endpoint implementation")


def build_mail_adapter(
    provider: str | None = None,
    messages: list[dict[str, Any]] | None = None,
) -> MailAdapter:
    name = _provider_name(provider, "OPERATOR_MAIL_PROVIDER")
    if _is_stub(name):
        return InMemoryMailAdapter(messages)
    _require_env("OPERATOR_MAIL_URL")
    _require_env("OPERATOR_MAIL_API_KEY")
    raise NotImplementedError(
        f"live mail provider {name!r} is not wired yet; missing live mail endpoint implementation"
    )


def build_factory_adapter(provider: str | None = None) -> FactoryAdapter:
    name = _provider_name(provider, "OPERATOR_FACTORY_PROVIDER")
    if _is_stub(name):
        return LocalFactoryAdapter()
    _require_env("OPERATOR_FACTORY_URL")
    _require_env("OPERATOR_FACTORY_API_KEY")
    raise NotImplementedError(
        f"live Factory provider {name!r} is not wired yet; missing Factory v1 endpoint implementation"
    )


def build_market_adapter(path_or_provider: str | None = None, root: Path | None = None) -> MarketAdapter:
    market_url = os.environ.get("OPERATOR_MARKET_URL", "").strip()
    raw = (path_or_provider or os.environ.get("OPERATOR_MARKET_PATH") or "market/companies.json").strip()
    if market_url or raw.startswith("http://") or raw.startswith("https://"):
        endpoint = market_url or raw
        raise NotImplementedError(
            f"live market endpoint {endpoint!r} is not wired yet; missing OPERATOR_MARKET_URL implementation"
        )
    path = Path(raw)
    if not path.is_absolute():
        path = (Path(root) if root else Path.cwd()) / path
    if not path.exists():
        raise FileNotFoundError(f"market roster not found: {path}")
    return JsonMarketAdapter(path)


def env_is_set(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())
