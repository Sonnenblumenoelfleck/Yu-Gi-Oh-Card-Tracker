"""An account's own price decisions (multi-user, fork; docs/MultiUser.md).

The market data is the server's and stays shared: price series, the bulk file, which product a printing is (links,
corrected by administrators). What a person decides about prices is their own:

* the pricing mode (strict, balanced, estimated) and the price of a copy without one (``value_rule``);
* their own prices for printings and sealed products, which come before the market's value in every sum of theirs
  (``PriceBook.values``, the prices for the browser) and never in anybody else's.

Kept in ``price_decisions.json`` in the account's folder (``data/`` for the taken-over account). Without a decision of
its own an account follows the server's settings in ``config.json``, as the single-user version did.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from src.core import user_scope
from src.core.audit import audit
from src.core.file_locks import lock_for

FILE = "price_decisions.json"
RULE_KEYS = ("mode", "fallback_enabled", "fallback_price")
MAX_PRICE = 1_000_000.0


def card_key(card_id: int, variant_id: str) -> str:
    return f"card/{int(card_id)}/{variant_id}"


def sealed_key(product: Any) -> str:
    return f"sealed/{product}"


class PersonalPrices:
    """One account's decisions. Thread-safe."""

    def __init__(self, root: str) -> None:
        self.path = os.path.join(root, FILE)
        self._lock = threading.RLock()
        self._data: Optional[Dict[str, Any]] = None
        self._stamp: Optional[tuple] = None

    # ------------------------------------------------------------------ reading
    def _read(self) -> Dict[str, Any]:
        try:
            info = os.stat(self.path)
            stamp: Optional[tuple] = (info.st_mtime_ns, info.st_size)
        except FileNotFoundError:
            stamp = None
        with self._lock:
            if self._data is None or stamp != self._stamp:
                data: Dict[str, Any] = {"rule": {}, "prices": {}}
                if stamp is not None:
                    try:
                        with open(self.path, encoding="utf-8") as handle:
                            loaded = json.load(handle)
                        data["rule"] = {k: v for k, v in (loaded.get("rule") or {}).items() if k in RULE_KEYS}
                        data["prices"] = {str(k): v for k, v in (loaded.get("prices") or {}).items() if isinstance(v, dict) and "price" in v}
                    except (OSError, ValueError, AttributeError):
                        pass  # damaged from outside: the server's settings apply until the person decides again
                self._data, self._stamp = data, stamp
            return self._data

    def rule(self) -> Dict[str, Any]:
        """The account's own choices among mode, fallback_enabled and fallback_price; missing ones follow the server."""
        return dict(self._read()["rule"])

    def prices(self) -> Dict[str, Dict[str, Any]]:
        return {key: dict(value) for key, value in self._read()["prices"].items()}

    def price(self, key: str) -> Optional[Dict[str, Any]]:
        found = self._read()["prices"].get(key)
        return dict(found) if found else None

    def revision(self) -> str:
        data = self._read()
        return f"{self._stamp}:{len(data['prices'])}"

    # ------------------------------------------------------------------ changing
    def _write(self, data: Dict[str, Any]) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        temporary = f"{self.path}.tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.path)
        self._data, self._stamp = None, None

    def change_rule(self, **values: Any) -> Dict[str, Any]:
        """``None`` for a key: follow the server's setting again."""
        with lock_for(self.path):
            data = self._read()
            before = dict(data["rule"])
            rule = dict(before)
            for key, value in values.items():
                if key not in RULE_KEYS:
                    raise ValueError(f"Unknown setting: {key}")
                if value is None:
                    rule.pop(key, None)
                else:
                    rule[key] = value
            if rule != before:
                self._write({"rule": rule, "prices": data["prices"]})
                audit.record("pricing", "pricing/rule", "update", before=before, after=rule, summary="Own pricing rule changed")
            return rule

    def set_price(self, key: str, price: float, note: str = "") -> Dict[str, Any]:
        if not (key.startswith("card/") or key.startswith("sealed/")):
            raise ValueError("An own price names a printing (card/<id>/<printing>) or a sealed product (sealed/<id>)")
        price = round(float(price), 2)
        if not 0 < price <= MAX_PRICE:
            raise ValueError(f"An own price is more than 0 and at most {MAX_PRICE:,.0f} EUR")
        entry = {"price": price, "currency": "EUR", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "note": note[:200]}
        with lock_for(self.path):
            data = self._read()
            before = data["prices"].get(key)
            prices = {**data["prices"], key: entry}
            self._write({"rule": data["rule"], "prices": prices})
            audit.record("pricing", f"pricing/{key}", "update" if before else "create", before=before, after=entry,
                         summary=f"Own price {price:.2f} EUR")
        return entry

    def remove_price(self, key: str) -> bool:
        with lock_for(self.path):
            data = self._read()
            before = data["prices"].get(key)
            if before is None:
                return False
            prices = {k: v for k, v in data["prices"].items() if k != key}
            self._write({"rule": data["rule"], "prices": prices})
            audit.record("pricing", f"pricing/{key}", "delete", before=before, after=None, summary="Own price removed")
            return True


def _for(root: str) -> PersonalPrices:
    from src.core import persistence

    return PersonalPrices(persistence.DATA_DIR if root == user_scope.DATA_ROOT else root)


personal_prices = user_scope.UserScoped(_for)


def config_get(key: str, default: Any = None) -> Any:
    """``config.json`` as the valuation reads it, with the current account's own pricing rule over it."""
    from src.core.config import config_manager

    rule = personal_prices.rule()
    own = {"pricing_mode": rule.get("mode"), "use_unpriced_card_fallback": rule.get("fallback_enabled"),
           "unpriced_card_fallback_price": rule.get("fallback_price")}.get(key)
    return own if own is not None else config_manager.config.get(key, default)


__all__ = ["PersonalPrices", "card_key", "config_get", "personal_prices", "sealed_key"]
