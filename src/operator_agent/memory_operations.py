"""Memory operations with replace() and forget() support."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class MemoryStore:
    """
    Enhanced memory store with replace() and forget() operations.
    
    Supports scoped keys (by company, person, namespace) with audit-logged
    tombstones for forgotten entries.
    """

    def __init__(self, state: dict[str, Any], audit_log_path: Path | None = None) -> None:
        self.state = state
        self.audit_log_path = audit_log_path
        
        # Initialize memory structure if not present
        if "memory" not in self.state:
            self.state["memory"] = {
                "prospect": {},
                "work": {},
                "business": {},
            }
        
        # Audit log for all memory operations
        if "memory_audit" not in self.state:
            self.state["memory_audit"] = []

    def write(
        self,
        scope: str,
        key: str,
        value: Any,
        namespace: str | None = None,
    ) -> dict[str, Any]:
        """Write a memory entry."""
        if scope not in self.state["memory"]:
            raise ValueError(f"Unknown memory scope: {scope}")

        full_key = f"{namespace}:{key}" if namespace else key
        self.state["memory"][scope][full_key] = value

        audit_entry = {
            "operation": "write",
            "scope": scope,
            "key": full_key,
            "namespace": namespace,
            "timestamp": _now(),
            "value_type": type(value).__name__,
        }
        self._audit(audit_entry)

        return {
            "status": "written",
            "scope": scope,
            "key": full_key,
            "timestamp": audit_entry["timestamp"],
        }

    def read(
        self,
        scope: str,
        key: str | None = None,
        namespace: str | None = None,
    ) -> Any:
        """Read memory entries."""
        if scope not in self.state["memory"]:
            raise ValueError(f"Unknown memory scope: {scope}")

        if key is None:
            # Return all entries in scope
            entries = self.state["memory"][scope]
            if namespace:
                return {k: v for k, v in entries.items() if k.startswith(f"{namespace}:")}
            return dict(entries)

        full_key = f"{namespace}:{key}" if namespace else key
        return self.state["memory"][scope].get(full_key)

    def replace(
        self,
        scope: str,
        key: str,
        value: Any,
        namespace: str | None = None,
    ) -> dict[str, Any]:
        """
        Replace an existing memory entry.
        
        Unlike write(), this explicitly requires the key to exist and logs the
        old value in the audit trail.
        """
        if scope not in self.state["memory"]:
            raise ValueError(f"Unknown memory scope: {scope}")

        full_key = f"{namespace}:{key}" if namespace else key
        old_value = self.state["memory"][scope].get(full_key)

        if old_value is None:
            raise KeyError(f"Cannot replace non-existent key: {full_key} in scope {scope}")

        self.state["memory"][scope][full_key] = value

        audit_entry = {
            "operation": "replace",
            "scope": scope,
            "key": full_key,
            "namespace": namespace,
            "timestamp": _now(),
            "old_value_type": type(old_value).__name__,
            "new_value_type": type(value).__name__,
            "old_value_summary": str(old_value)[:200] if old_value else None,
        }
        self._audit(audit_entry)

        return {
            "status": "replaced",
            "scope": scope,
            "key": full_key,
            "timestamp": audit_entry["timestamp"],
        }

    def forget(
        self,
        scope: str | None = None,
        key: str | None = None,
        namespace: str | None = None,
        company: str | None = None,
        person: str | None = None,
    ) -> dict[str, Any]:
        """
        Forget scoped entries with audit-logged tombstones.
        
        Supports forgetting by:
        - scope + key (specific entry)
        - scope + namespace (all entries in namespace)
        - company (all entries related to a company)
        - person (all entries related to a person)
        
        Returns count of forgotten entries and their keys.
        """
        forgotten_keys: list[str] = []
        tombstones: list[dict[str, Any]] = []

        # Determine what to forget
        if scope and key:
            # Forget specific key
            full_key = f"{namespace}:{key}" if namespace else key
            if scope in self.state["memory"] and full_key in self.state["memory"][scope]:
                value = self.state["memory"][scope].pop(full_key)
                forgotten_keys.append(f"{scope}:{full_key}")
                tombstones.append({
                    "scope": scope,
                    "key": full_key,
                    "value_summary": str(value)[:200],
                })

        elif scope and namespace:
            # Forget all keys in namespace
            if scope in self.state["memory"]:
                prefix = f"{namespace}:"
                to_forget = [k for k in self.state["memory"][scope] if k.startswith(prefix)]
                for k in to_forget:
                    value = self.state["memory"][scope].pop(k)
                    forgotten_keys.append(f"{scope}:{k}")
                    tombstones.append({
                        "scope": scope,
                        "key": k,
                        "value_summary": str(value)[:200],
                    })

        elif company:
            # Forget all entries related to a company
            for mem_scope in self.state["memory"]:
                to_forget = [k for k in self.state["memory"][mem_scope] if company in k]
                for k in to_forget:
                    value = self.state["memory"][mem_scope].pop(k)
                    forgotten_keys.append(f"{mem_scope}:{k}")
                    tombstones.append({
                        "scope": mem_scope,
                        "key": k,
                        "value_summary": str(value)[:200],
                    })

        elif person:
            # Forget all entries related to a person
            for mem_scope in self.state["memory"]:
                to_forget = [k for k in self.state["memory"][mem_scope] if person in k]
                for k in to_forget:
                    value = self.state["memory"][mem_scope].pop(k)
                    forgotten_keys.append(f"{mem_scope}:{k}")
                    tombstones.append({
                        "scope": mem_scope,
                        "key": k,
                        "value_summary": str(value)[:200],
                    })

        elif scope:
            # Forget entire scope
            if scope in self.state["memory"]:
                for k, value in self.state["memory"][scope].items():
                    forgotten_keys.append(f"{scope}:{k}")
                    tombstones.append({
                        "scope": scope,
                        "key": k,
                        "value_summary": str(value)[:200],
                    })
                self.state["memory"][scope] = {}

        # Log forget operation
        audit_entry = {
            "operation": "forget",
            "scope": scope,
            "key": key,
            "namespace": namespace,
            "company": company,
            "person": person,
            "timestamp": _now(),
            "forgotten_count": len(forgotten_keys),
            "forgotten_keys": forgotten_keys,
            "tombstones": tombstones,
        }
        self._audit(audit_entry)

        return {
            "status": "forgotten",
            "count": len(forgotten_keys),
            "keys": forgotten_keys,
            "timestamp": audit_entry["timestamp"],
        }

    def list_keys(
        self,
        scope: str | None = None,
        namespace: str | None = None,
    ) -> dict[str, list[str]]:
        """List all keys in memory, optionally filtered by scope and namespace."""
        result: dict[str, list[str]] = {}

        scopes_to_check = [scope] if scope else list(self.state["memory"].keys())

        for mem_scope in scopes_to_check:
            if mem_scope not in self.state["memory"]:
                continue

            keys = list(self.state["memory"][mem_scope].keys())

            if namespace:
                prefix = f"{namespace}:"
                keys = [k for k in keys if k.startswith(prefix)]

            result[mem_scope] = keys

        return result

    def _audit(self, entry: dict[str, Any]) -> None:
        """Add entry to audit log."""
        self.state["memory_audit"].append(entry)

        # Also write to file if path provided
        if self.audit_log_path:
            self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, default=str) + "\n")

    def get_audit_trail(
        self,
        operation: str | None = None,
        scope: str | None = None,
        since: str | None = None,
    ) -> list[dict[str, Any]]:
        """Get audit trail, optionally filtered."""
        trail = self.state.get("memory_audit", [])

        if operation:
            trail = [e for e in trail if e.get("operation") == operation]

        if scope:
            trail = [e for e in trail if e.get("scope") == scope]

        if since:
            trail = [e for e in trail if e.get("timestamp", "") >= since]

        return trail
