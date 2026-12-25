"""Engine duels for requests from outside the service (``/api/v1/engine-duels``): what can be set up, checking the
decks, starting a duel at this device (hot seat, solo practice, against the AI), each seat's view, the decisions, the
history and replays. Multiplayer rooms are in ``rooms.py``. Nothing here knows the web.

A seat is known by its token. The page keeps it; whoever has it plays that seat.
"""

from __future__ import annotations

import os
import secrets
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.core.config import config_manager
from src.services.duel.ai import AI_KINDS
from src.services.duel.historical import offer as historical_offer
from src.services.duel import history as duel_history
from src.services.duel import presenter
from src.services.duel.board_view import CardText
from src.services.duel.decks import DeckList, load_banlist, load_saved_deck, owned_counter, parse_ydk, validate_deck
from src.services.duel.engine_cards import card_index, current_bundle
from src.services.duel.formats import FORMATS, UNSUPPORTED_FORMATS, get_format
from src.services.duel.identity import IdentityResolver
from src.services.duel.manager import duel_manager
from src.services.duel.session import DuelSession, Seat, SessionError

MODES = {"auto": "Two players at this device (hot seat)", "solo": "Solo practice against a passive opponent",
         "ai": "Against the computer"}
SEAT_NAMES = {"auto": ("Player 1", "Player 2"), "solo": ("You", "Dummy"), "ai": ("You", "Computer")}


def ai_choices() -> List[Dict[str, str]]:
    """The computer opponents this server offers (src/services/strategy/budgets.py caps the strategic levels)."""
    from src.services.strategy.budgets import ORDER, max_level
    allowed = ORDER[: ORDER.index(max_level()) + 1]
    notes = {"basic": "Quick; plays by simple rules", "strategic-easy": "Plans each turn briefly",
             "strategic-normal": "Plans each turn; a second or two per decision",
             "strategic-hard": "Plans longer and is more careful; several seconds per decision"}
    out = [{"key": "basic", "label": "Basic AI", "note": notes["basic"]}]
    for level in allowed:
        key = f"strategic-{level}"
        out.append({"key": key, "label": AI_KINDS[key].label, "note": notes[key]})
    return out


class DuelRequestError(ValueError):
    """Something in the request cannot be done; the message says what."""


def _language() -> str:
    return str(config_manager.get_value("language", "en") or "en")


def card_lookup(code: int) -> Any:
    from src.services.ygo_api import ygo_service

    try:
        return ygo_service.lookup_card_by_id_or_image(int(code), _language())
    except Exception:
        return None


def setup() -> Dict[str, Any]:
    """Whether the engine is there, the formats and modes."""
    bundle = current_bundle()
    return {"installed": bool(bundle), "bundle": os.path.basename(bundle) if bundle else None,
            "formats": [{"key": key, "label": f.label, "status": f.status, "note": getattr(f, "note", "") or ""} for key, f in FORMATS.items()],
            "unsupported": [{"key": key, "label": text} for key, text in UNSUPPORTED_FORMATS.items()],
            "modes": [{"key": key, "label": label} for key, label in MODES.items()], "ai_kinds": ai_choices(),
            "historical": historical_offer()}


def _deck(deck_id: str) -> DeckList:
    parts = [part for part in str(deck_id).split("/") if part]
    if not parts or any(part in (".", "..") for part in parts) or not parts[-1].lower().endswith(".ydk"):
        raise DuelRequestError(f"Not a deck: {deck_id}")
    folder = "/".join(parts[:-1]) or "main"
    try:
        return load_saved_deck(parts[-1], folder)
    except (OSError, ValueError, KeyError) as error:
        raise DuelRequestError(f"The deck {deck_id} cannot be read: {error}") from None


def check(format_key: str, decks: List[DeckList], collection: Optional[str] = None) -> List[Dict[str, Any]]:
    """Each deck as the engine would play it in this format: errors, warnings, and the cards it would use."""
    bundle = current_bundle()
    if not bundle:
        raise DuelRequestError("The duel engine is not installed (Settings → Duel engine)")
    try:
        fmt = get_format(format_key)
    except ValueError as error:  # a historical format with a bad region or day
        raise DuelRequestError(str(error)) from None
    index = card_index(bundle, fmt.script_set)
    resolver = IdentityResolver(index, api_lookup=card_lookup)
    banlist = load_banlist(fmt.banlist_prefix, day=fmt.banlist_day)
    from src.services.duel.historical import pool_check
    pool = pool_check(fmt)
    owned = None
    if collection:
        from src.core.persistence import persistence

        try:
            owned = owned_counter(persistence.load_collection(collection), normalize=lambda cid: getattr(card_lookup(cid), "id", cid))
        except Exception as error:
            return [{"name": d.name, "ok": False, "errors": [f"The collection cannot be read: {error}"], "warnings": []} for d in decks]
    out = []
    for deck in decks:
        report = validate_deck(deck, fmt, index, resolver, banlist=banlist, owned_counts=owned, pool=pool).to_dict()
        warnings = list(report.get("warnings") or [])
        if fmt.banlist_prefix and not banlist:
            warnings.append(f"No {fmt.banlist_prefix} ban list in force on {fmt.banlist_day} is there; it is not checked."
                            if fmt.banlist_day else f"No {fmt.banlist_prefix} ban list is downloaded yet; it is not checked.")
        if fmt.status == "incomplete":
            warnings.append(fmt.note)
        out.append({"name": deck.name, "ok": bool(report.get("ok")), "errors": list(report.get("errors") or []), "warnings": warnings,
                    "deck": {"name": deck.name, "main": list(report.get("main") or []), "extra": list(report.get("extra") or [])}})
    return out


def check_saved(format_key: str, deck_ids: List[str], collection: Optional[str] = None) -> List[Dict[str, Any]]:
    if not current_bundle():  # said first: without the engine no deck can be checked
        raise DuelRequestError("The duel engine is not installed (Settings → Duel engine)")
    return check(format_key, [_deck(d) for d in deck_ids], collection)


def check_text(format_key: str, name: str, ydk: str) -> Dict[str, Any]:
    deck = parse_ydk(ydk)
    deck.name = (name or deck.name or "Deck")[:60]
    return check(format_key, [deck])[0]


def _seed(text: Optional[str]) -> Optional[List[int]]:
    if text is None or not str(text).strip():
        return None
    try:
        base = int(str(text).strip())
    except ValueError:
        raise DuelRequestError("The seed must be a number") from None
    return [base & 0xFFFFFFFFFFFFFFFF or 1, base * 3 + 1, base * 7 + 3, base * 11 + 5]


async def start(mode: str, format_key: str, deck: str, deck2: str, first: str = "me", seed: Optional[str] = None,
                ai_kind: str = "basic", collection: Optional[str] = None) -> Dict[str, Any]:
    """A duel at this device. Returns its id and the token of seat 0 (in a hot seat the page decides for both)."""
    if mode not in MODES:
        raise DuelRequestError(f"Unknown mode: {mode}")
    if mode == "ai" and (ai_kind or "basic") not in {c["key"] for c in ai_choices()}:
        raise DuelRequestError(f"Unknown computer opponent: {ai_kind}")
    reports = check_saved(format_key, [deck, deck2], collection)
    problems = [f"{r['name']}: {e}" for r in reports for e in r["errors"]]
    if problems:
        raise DuelRequestError("; ".join(problems[:6]))
    names = SEAT_NAMES[mode]
    other = {"auto": "human", "solo": "passive", "ai": ai_kind or "basic"}[mode]
    seats = [Seat(0, "human", names[0], reports[0]["deck"]["name"]), Seat(1, other, names[1], reports[1]["deck"]["name"])]
    starting = {"me": 0, "opponent": 1, "random": secrets.randbelow(2)}.get(first, 0)
    try:
        session = await duel_manager.create_session(mode=mode, format_key=format_key, seats=seats,
                                                    decks=[r["deck"] for r in reports], first_player=starting, seed=_seed(seed))
    except SessionError as error:
        raise DuelRequestError(str(error)) from None
    for seat in session.seats:
        if seat.kind == "human":
            seat.auto_pass = True
    return {"id": session.id, "token": session.seats[0].token, "seat": 0, "mode": mode}


def _seat(session_id: str, token: Optional[str]) -> Tuple[DuelSession, Seat]:
    session = duel_manager.get(session_id)
    if session is None:
        raise LookupError("No such duel (duels end when the server restarts)")
    seat = session.seat_for_token(token)
    if seat is None:
        raise PermissionError("Not a seat of this duel")
    return session, seat


def _deciding(session: DuelSession, seat: Seat) -> int:
    """In a hot seat the board shows whoever must decide; otherwise always the seat itself."""
    if session.mode == "auto" and session.prompt:
        return session.seat_of_engine_player(session.prompt["player"])
    return seat.index


# Multiplayer: a page asks for its view about every second. A seat that has not asked for this long counts as gone,
# and after the session's grace time (disconnect_grace) it loses, as with the connection of the old pages.
GONE_AFTER = 10.0
_seen: Dict[Tuple[str, int], float] = {}


def _presence(session: DuelSession, seat: Seat) -> None:
    if session.mode != "multiplayer" or session.status != "active":
        return
    now = time.monotonic()
    _seen[(session.id, seat.index)] = now
    if seat.connections <= 0:
        session.connect(seat.index)
    for other in session.seats:
        last = _seen.get((session.id, other.index))
        if other is not seat and other.kind == "human" and other.connections > 0 and last is not None and now - last > GONE_AFTER:
            other.connections = 1
            session.disconnect(other.index)


def view(session_id: str, token: Optional[str], image_url: Optional[Callable[[int], str]] = None) -> Dict[str, Any]:
    session, seat = _seat(session_id, token)
    _presence(session, seat)
    shown = _deciding(session, seat)
    text = CardText(card_lookup, session.card_info, image_url=image_url or (lambda cid: f"/media/cards/{cid}"))
    raw = session.view(shown)
    names = {session.engine_player(s.index): ("You" if s.index == shown and session.mode != "auto" else s.name) for s in session.seats}
    deck_names = {"p1": f"{session.seats[shown].name} · {session.seats[shown].deck_name}",
                  "p2": f"{session.seats[1 - shown].name} · {session.seats[1 - shown].deck_name}"}
    out = {"id": session.id, "mode": session.mode, "seat": seat.index, "shown_seat": shown,
           "board": presenter.board(raw, text, deck_names), "panel": presenter.panel(session, shown, text),
           "log": presenter.log(raw, text, names)}
    out["panel"]["hot_seat"] = session.mode == "auto"
    return out


async def answer(session_id: str, token: Optional[str], seq: int, choice: Dict[str, Any]) -> None:
    session, seat = _seat(session_id, token)
    try:
        await session.submit(_deciding(session, seat), int(seq), choice)
    except SessionError as error:
        raise DuelRequestError(str(error)) from None


async def surrender(session_id: str, token: Optional[str]) -> None:
    session, seat = _seat(session_id, token)
    await session.surrender(_deciding(session, seat))


def connect(session_id: str, token: Optional[str], here: bool) -> None:
    session, seat = _seat(session_id, token)
    (session.connect if here else session.disconnect)(seat.index)


def announce_options(session_id: str, token: Optional[str], query: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Card names the engine knows, for declaring a card (at least three letters)."""
    session, _seat_ = _seat(session_id, token)
    q = (query or "").strip().casefold()
    if len(q) < 3:
        return []
    found = []
    for code, card in session._cards.cards.items():
        if q in card.name.casefold() and card.base_code == code:
            found.append({"code": int(code), "name": card.name})
            if len(found) >= limit:
                break
    return sorted(found, key=lambda one: one["name"])


def history(limit: int = 200) -> List[Dict[str, Any]]:
    return duel_history.list_duels(limit)


async def verify_replay(duel_id: str) -> Dict[str, Any]:
    """Run a recorded duel again with the same engine, scripts and database; say whether it ends the same."""
    from src.services.duel.engine_cards import default_duel_root
    from src.services.duel.engine_client import DuelWorker, WorkerError

    record = duel_history.load_replay(duel_id)
    if not record or not record.get("record"):
        return {"ok": False, "reason": "No replay is stored for this duel."}
    summary = record.get("summary", {})
    bundle_id = summary.get("engine_bundle")
    folder = os.path.join(default_duel_root(), "bundles", bundle_id or "")
    if not bundle_id or not os.path.isdir(folder):
        return {"ok": False, "reason": f"The replay needs engine bundle {bundle_id}, which is no longer installed."}
    worker = DuelWorker(folder, get_format(summary.get("format", "tcg")).script_set)
    try:
        await worker.start()
        out = await worker.request("replay", record=record["record"], timeout=60)
    except WorkerError as error:
        return {"ok": False, "reason": f"The replay failed: {error}"}
    finally:
        await worker.close()
    result = out.get("result") or {}
    return {"ok": True, "matches": bool(out.get("matches")), "applied": int(out.get("applied") or 0),
            "turns": int(out.get("turns") or 0),
            "ending": result.get("reason_text") or f"ended outside the engine ({summary.get('reason') or 'stopped'})"}
