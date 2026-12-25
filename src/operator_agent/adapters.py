"""Swappable adapters for model drafting, mail, Factory orders, and market loading."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any, Protocol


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


def build_model_adapter(provider: str | None = None) -> ModelAdapter:
    name = (provider or os.environ.get("OPERATOR_MODEL_PROVIDER") or "stub").strip().lower()
    if name in {"", "stub", "none"}:
        return StubModelAdapter()
    raise NotImplementedError(
        f"live model provider {name!r} is not wired yet; pass a ModelAdapter or use stub"
    )
