"""Which values a total counts (fork): the pricing mode and the price for copies without one.

Every value of the price book says how sure its product is (``market_values.certainty``: verified, manual,
inferred, estimated, unknown). The pricing mode decides which of them a total contains; the others are reported
beside it, never hidden in it (``valuation_service.COUNTED``):

* ``strict``: verified and recorded by hand;
* ``balanced`` (default): also inferred (the version concluded from prices, or the one that is left);
* ``estimated``: also estimated (the lowest of several possible versions, a converted dollar price).

The fallback price (off by default) counts each copy without any price at a fixed amount, marked as such.
The values themselves do not change: one rule (``price_rule``) makes them, as upstream wants; this only says which
of them the sums of the app add up (the browser's ``ValueSum``). The prices for the browser carry both
(``app_data.build_prices``), so a change takes effect at the next page load.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from src.core.config import config_manager
from src.services.market_values import CERTAINTIES
from src.services.valuation_service import (COUNTED, DEFAULT_FALLBACK_PRICE, DEFAULT_PRICING_MODE, PRICING_MODES, fallback_settings,
                                            parse_fallback_price, pricing_mode)

__all__ = ["CERTAINTIES", "COUNTED", "PRICING_MODES", "settings", "change", "stamp", "counted", "fallback_cents"]


def settings() -> Dict[str, Any]:
    enabled, price = fallback_settings(config_manager.get_value)
    return {"mode": pricing_mode(config_manager.get_value), "fallback_enabled": enabled,
            "fallback_price": price if price is not None else _stored_price()}


def _stored_price() -> float:
    try:
        return parse_fallback_price(config_manager.get_value("unpriced_card_fallback_price", DEFAULT_FALLBACK_PRICE))
    except ValueError:
        return DEFAULT_FALLBACK_PRICE


def change(mode: Optional[str] = None, fallback_enabled: Optional[bool] = None, fallback_price: Optional[float] = None) -> Dict[str, Any]:
    values: Dict[str, Any] = {}
    if mode is not None:
        if mode not in PRICING_MODES:
            raise ValueError(f"Pricing mode: one of {', '.join(PRICING_MODES)}")
        values["pricing_mode"] = mode
    if fallback_price is not None:
        values["unpriced_card_fallback_price"] = parse_fallback_price(fallback_price)
    if fallback_enabled is not None:
        values["use_unpriced_card_fallback"] = bool(fallback_enabled)
    if values:
        config_manager.set_values(values)
    return settings()


def counted(mode: Optional[str] = None) -> Tuple[str, ...]:
    return COUNTED.get(mode or settings()["mode"], COUNTED[DEFAULT_PRICING_MODE])


def fallback_cents() -> Optional[int]:
    found = settings()
    return max(1, round(found["fallback_price"] * 100)) if found["fallback_enabled"] and found["fallback_price"] > 0 else None


def stamp() -> Tuple[Any, ...]:
    """Changes with the settings, so that the prices for the browser are made again."""
    found = settings()
    return found["mode"], found["fallback_enabled"], found["fallback_price"]
