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

from typing import Any, Callable, Dict, Optional, Tuple

from src.core.config import config_manager
from src.services.market_values import CERTAINTIES
from src.services.valuation_service import (COUNTED, DEFAULT_FALLBACK_PRICE, DEFAULT_PRICING_MODE, PRICING_MODES, fallback_settings,
                                            parse_fallback_price, pricing_mode)

__all__ = ["CERTAINTIES", "COUNTED", "PRICING_MODES", "settings", "server_settings", "change", "change_server", "follow_server", "stamp", "counted", "fallback_cents"]


def _settings_of(get: Callable[..., Any]) -> Dict[str, Any]:
    enabled, price = fallback_settings(get)
    return {"mode": pricing_mode(get), "fallback_enabled": enabled, "fallback_price": price if price is not None else _stored_price(get)}


def settings() -> Dict[str, Any]:
    """What counts for the current account: its own choices (``personal_prices``), the server's for the rest."""
    from src.services.personal_prices import personal_prices

    rule = personal_prices.rule()
    own = {"pricing_mode": rule.get("mode"), "use_unpriced_card_fallback": rule.get("fallback_enabled"),
           "unpriced_card_fallback_price": rule.get("fallback_price")}
    return _settings_of(lambda key, default=None: own[key] if own.get(key) is not None else config_manager.get_value(key, default))


def server_settings() -> Dict[str, Any]:
    """The server's settings in ``config.json``: what accounts without a choice of their own follow."""
    return _settings_of(config_manager.get_value)


def _stored_price(get: Callable[..., Any] = config_manager.get_value) -> float:
    try:
        return parse_fallback_price(get("unpriced_card_fallback_price", DEFAULT_FALLBACK_PRICE))
    except ValueError:
        return DEFAULT_FALLBACK_PRICE


def _checked(mode: Optional[str], fallback_price: Optional[float]) -> None:
    if mode is not None and mode not in PRICING_MODES:
        raise ValueError(f"Pricing mode: one of {', '.join(PRICING_MODES)}")
    if fallback_price is not None:
        parse_fallback_price(fallback_price)


def change(mode: Optional[str] = None, fallback_enabled: Optional[bool] = None, fallback_price: Optional[float] = None) -> Dict[str, Any]:
    """The current account's own choices (multi-user, fork); another account's sums do not change."""
    from src.services.personal_prices import personal_prices

    _checked(mode, fallback_price)
    values = {key: value for key, value in (("mode", mode), ("fallback_enabled", None if fallback_enabled is None else bool(fallback_enabled)),
                                            ("fallback_price", None if fallback_price is None else parse_fallback_price(fallback_price))) if value is not None}
    if values:
        personal_prices.change_rule(**values)
    return settings()


def follow_server() -> Dict[str, Any]:
    """The current account follows the server's settings again."""
    from src.services.personal_prices import personal_prices

    personal_prices.change_rule(mode=None, fallback_enabled=None, fallback_price=None)
    return settings()


def change_server(mode: Optional[str] = None, fallback_enabled: Optional[bool] = None, fallback_price: Optional[float] = None) -> Dict[str, Any]:
    """The server's settings, for accounts without a choice of their own (administrators)."""
    _checked(mode, fallback_price)
    values: Dict[str, Any] = {}
    if mode is not None:
        values["pricing_mode"] = mode
    if fallback_price is not None:
        values["unpriced_card_fallback_price"] = parse_fallback_price(fallback_price)
    if fallback_enabled is not None:
        values["use_unpriced_card_fallback"] = bool(fallback_enabled)
    if values:
        config_manager.set_values(values)
    return server_settings()


def counted(mode: Optional[str] = None) -> Tuple[str, ...]:
    return COUNTED.get(mode or settings()["mode"], COUNTED[DEFAULT_PRICING_MODE])


def fallback_cents() -> Optional[int]:
    found = settings()
    return max(1, round(found["fallback_price"] * 100)) if found["fallback_enabled"] and found["fallback_price"] > 0 else None


def stamp() -> Tuple[Any, ...]:
    """Changes with the settings, so that the prices for the browser are made again."""
    found = settings()
    return found["mode"], found["fallback_enabled"], found["fallback_price"]
