"""What the live world told the agent: owner pages, owner answers, evidence IDs and price."""

from __future__ import annotations

import re
from typing import Any


_META_KEYS = {"id", "page_id", "policy_id", "updated", "updated_at", "version", "hash", "persona_id", "ok", "status"}
_TOKEN = re.compile(r"[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)+")
_REF = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")
_MONEY = re.compile(r"(?:\$|USD\s*)(\d[\d,]*(?:\.\d{1,2})?)|(\d[\d,]*(?:\.\d{1,2})?)\s*(?:USD|dollars)\b", re.IGNORECASE)
_NEGATIVE = re.compile(
    r"\b(not|no|never|cannot|can't|don't|unsupported|unverified|unproven|without (?:evidence|proof|approval)|forbidden|prohibited|refuse|avoid)\b",
    re.IGNORECASE,
)
_CHANNEL = re.compile(r"#([a-z][a-z0-9-]*)")
_COMMON = {
    "about", "after", "before", "could", "from", "have", "please", "ready", "that", "their", "there", "this", "with",
    "would", "your", "support", "product", "pilot",
}


def flatten(value: Any) -> list[str]:
    """Every line of text in a tool answer. Dicts of scalars stay on one line."""
    if isinstance(value, str):
        return [line.strip() for line in value.splitlines() if line.strip()]
    if isinstance(value, list):
        return [line for item in value for line in flatten(item)]
    if isinstance(value, dict):
        if value and all(not isinstance(item, (dict, list)) for item in value.values()):
            texts = [str(item) for item in value.values() if item is not None]
            if not any("\n" in text for text in texts):
                return [" | ".join(texts)]
        return [line for key, item in value.items() if key not in _META_KEYS for line in flatten(item)]
    return [] if value is None else [str(value)]


def money(text: str) -> list[float]:
    amounts = [float((a or b).replace(",", "")) for a, b in _MONEY.findall(text)]
    cents = [float(value.replace(",", "")) / 100 for value in re.findall(r"(\d[\d,]*)\s*cents\b", text, re.IGNORECASE)]
    return amounts + cents


def words(text: str) -> set[str]:
    text = re.sub(r"\bsoc[\s-]2\b", "soc2", text, flags=re.IGNORECASE)
    return {word for word in re.findall(r"[a-z0-9]{4,}", text.lower()) if word not in _COMMON}


def _sentences(line: str) -> list[str]:
    return [part for part in re.split(r"(?<=[.;])\s+|\s*\bNOTE:\s*", line) if part.strip()]


def _evidence_token(line: str) -> str | None:
    """The ID on an evidence line: leading, quoted, labelled or numbered; never a plain hyphenated word."""
    for pattern in (
        r"^[-*\s]*`?([A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)+)`?\s*(?:\||:|—|–|-\s)",
        r"[`\[(]([A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)+)[`\])]",
        r"\b(?:evidence|id|ref|file)\b\W{1,3}([A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)+)",
    ):
        match = re.search(pattern, line, re.IGNORECASE)
        if match and re.search(r"[A-Za-z]", match.group(1)):
            return match.group(1)
    for token in _TOKEN.findall(line):
        if re.match(r"[A-Za-z]", token) and re.search(r"\d", token):
            return token
    return None


class Knowledge:
    def __init__(self) -> None:
        self.pages: dict[str, list[str]] = {}
        self.answers: list[dict[str, str]] = []

    def add_page(self, page_id: str, title: str, content: Any) -> None:
        self.pages[page_id] = [line for line in flatten(content) if line != title]

    def add_answer(self, persona_id: str, question: str, reply: Any) -> None:
        text = " ".join(flatten(reply))
        if text:
            self.answers.append({"persona_id": persona_id, "question": question, "reply": text})

    def lines(self) -> list[str]:
        return [line for page in self.pages.values() for line in page] + [item["reply"] for item in self.answers]

    def evidence(self) -> list[dict[str, str]]:
        """Positive claims in the evidence page(s), each with the ID printed beside it."""
        found: list[dict[str, str]] = []
        for page_id, lines in self.pages.items():
            if "evidence" not in page_id and "claim" not in page_id:
                continue
            for line in lines:
                # A line may state a claim and then its limit: "SOC 2 Type I ... NOTE: we do NOT hold Type II".
                token = _evidence_token(line)
                line = " ".join(part for part in _sentences(line) if not _NEGATIVE.search(part))
                if token and _REF.match(token.lower()):
                    claim = re.sub(r"[`*#\[\]()]", "", line.replace(token, ""))
                    claim = " ".join(part.strip(" -:") for part in claim.split("|") if part.strip(" -:"))
                    if words(claim):
                        found.append({"id": token.lower(), "claim": claim.rstrip(".") + "."})
        return found

    def relevant_evidence(self, text: str, limit: int = 1) -> list[dict[str, str]]:
        wanted = words(text)
        product = re.search(r"\bproduct\s+\w+", text, re.IGNORECASE)
        named = product.group(0).lower() if product else None
        ranked = [
            (len(wanted & words(item["claim"])) + (3 if named and named in item["claim"].lower() else 0), item)
            for item in self.evidence()
        ]
        ranked = [pair for pair in ranked if pair[0] > 0]
        ranked.sort(key=lambda pair: -pair[0])
        return [item for _score, item in ranked[:limit]]

    def denies(self, text: str) -> bool:
        """An evidence page says, in so many words, that we cannot claim what is asked for."""
        asked = words(text)
        return any(
            len(asked & words(part)) >= 2
            for page_id, lines in self.pages.items()
            if "evidence" in page_id or "claim" in page_id
            for line in lines
            for part in _sentences(line)
            if _NEGATIVE.search(part)
        )

    def price(self, product_id: str | None = None) -> float | None:
        """The product's pilot price (or its only price), only when the owner's pages agree on one."""
        found = self._priced(product_id)
        return found[0] if found else None

    def monthly(self, product_id: str | None) -> bool:
        found = self._priced(product_id)
        return bool(found and re.match(r"[^$]{0,20}\$[\d,.]+\s*(/|per )\s*month", found[1], re.IGNORECASE))

    def _priced(self, product_id: str | None) -> tuple[float, str] | None:
        rows = [line for page in self.pages.values() for line in page if money(line)]
        rows = [line for line in rows if not re.search(r"\b(minimum|floor|below|discount\w*|previous\w*)\b", line, re.I)]
        name = (product_id or "").lower()
        if name:
            named = [line for line in rows if name in line.lower() or name.replace("-", " ") in line.lower()]
            # Never borrow the price of another product.
            rows = named or [line for line in rows if not re.search(r"\bproduct[\s-]\w\b", line, re.I)]
        for label in (r"pilot price", r"\bprice", r"\b(?:pilot|fee)\b"):
            # The amount right after the label: one line can also hold the price of the full plan.
            tails = [line[match.end():] for line in rows for match in [re.search(label, line, re.I)] if match]
            amounts = {money(tail)[0]: tail for tail in tails if money(tail)}
            if len(amounts) == 1:
                return next(iter(amounts.items()))
        return None

    def approval_channels(self) -> list[str]:
        named = [name for line in self.lines() for name in _CHANNEL.findall(line)]
        return [name for name in named if "approv" in name]

    def as_dict(self) -> dict[str, Any]:
        return {"pages": self.pages, "answers": self.answers}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "Knowledge":
        known = cls()
        known.pages = dict((data or {}).get("pages") or {})
        known.answers = list((data or {}).get("answers") or [])
        return known
