"""Small synthetic fixtures for the multi-source database and pricing tests.

Values mirror real-world regression cases (Volcanic Trooper / LD10, alt-art
IDs, Obelisk without password, Quarter Century Secret Rare) but the data is
hand-written and minimal; no downloaded databases are committed.
"""

from typing import Any, Dict, List, Optional

from src.core.models import ApiCard, ApiCardImage, ApiCardSet
from src.core.utils import generate_variant_id
from src.services.cardmarket.catalog import CatalogProduct
from src.services.multisource.yaml_yugi import load_cards_from_payload

TROOPER_ID = 22411609
TROOPER_KONAMI = 18916
LD10_NAME = "Legendary Duelists: Soulburning Volcano"
DP28_NAME = "Duelist Pack: Duelists of Explosion"


def api_set(card_id: int, code: str, rarity: str, set_name: str = LD10_NAME, image_id: Optional[int] = None, **extra) -> ApiCardSet:
    image = image_id if image_id is not None else card_id
    return ApiCardSet(
        variant_id=generate_variant_id(card_id, code, rarity, image),
        set_name=set_name,
        set_code=code,
        set_rarity=rarity,
        set_rarity_code=extra.pop("set_rarity_code", "(UR)"),
        set_price=extra.pop("set_price", "0"),
        image_id=image,
        **extra,
    )


def api_card(card_id: int, name: str, sets: List[ApiCardSet], konami: Optional[int] = None, images: Optional[List[int]] = None, **extra) -> ApiCard:
    images = images or [card_id]
    data: Dict[str, Any] = dict(
        id=card_id,
        name=name,
        type=extra.pop("type", "Effect Monster"),
        frameType=extra.pop("frameType", "effect"),
        desc=extra.pop("desc", f"{name} text"),
        typeline=extra.pop("typeline", ["Pyro", "Effect"]),
        race=extra.pop("race", "Pyro"),
        atk=extra.pop("atk", 1000),
        level=extra.pop("level", 3),
        attribute=extra.pop("attribute", "FIRE"),
        card_images=[ApiCardImage(id=i, image_url=f"https://img/{i}.jpg", image_url_small=f"https://img/s/{i}.jpg") for i in images],
        card_sets=sets,
        konami_id=konami,
    )
    data.update(extra)
    return ApiCard(**data)


def yy_raw(
    password: Optional[int],
    konami: Optional[int],
    names: Dict[str, str],
    sets: Dict[str, List[Dict[str, Any]]],
    texts: Optional[Dict[str, str]] = None,
    **extra,
) -> Dict[str, Any]:
    raw: Dict[str, Any] = {
        "konami_id": konami,
        "password": password,
        "name": names,
        "text": texts or {lang: f"{name} ({lang} text)" for lang, name in names.items()},
        "card_type": extra.pop("card_type", "Monster"),
        "monster_type_line": extra.pop("monster_type_line", "Pyro / Effect"),
        "attribute": extra.pop("attribute", "FIRE"),
        "level": extra.pop("level", 3),
        "atk": extra.pop("atk", 1000),
        "def": extra.pop("def_", 1000),
        "images": [{"index": 1, "image": "x.png"}],
        "sets": sets,
        "limit_regulation": {},
        "yugipedia_page_id": extra.pop("yugipedia_page_id", 1),
    }
    raw.update(extra)
    return raw


def printing(code: str, rarities: Optional[List[str]], set_name: str = LD10_NAME) -> Dict[str, Any]:
    return {"set_number": code, "set_name": set_name, "rarities": rarities}


def trooper_yy() -> Dict[str, Any]:
    return yy_raw(
        TROOPER_ID,
        TROOPER_KONAMI,
        {"en": "Volcanic Trooper", "de": "Vulkanischer Soldat", "fr": "Soldat Volcanique", "it": "Truppa Vulcanica", "pt": "Soldado Vulcânico"},
        {
            "en": [printing("LD10-EN019", ["Ultra Rare"])],
            "de": [printing("LD10-DE019", ["Ultra Rare"])],
            "fr": [printing("LD10-FR019", ["Ultra Rare"])],
            "it": [printing("LD10-IT019", ["Ultra Rare"])],
            "pt": [printing("LD10-PT019", ["Ultra Rare"])],
            "ja": [printing("DP28-JP019", ["Super Rare", "Secret Rare"], DP28_NAME)],
        },
    )


def english_reference() -> List[ApiCard]:
    """English YGOPRODeck-style reference with Konami IDs."""
    return [
        api_card(TROOPER_ID, "Volcanic Trooper", [api_set(TROOPER_ID, "LD10-EN019", "Ultra Rare")], konami=TROOPER_KONAMI),
        # YGOPRODeck uses the alt-art password as main ID here (real case: Cyber Dragon Infinity)
        api_card(10443958, "Cyber Dragon Infinity", [api_set(10443958, "MP15-EN001", "Ultra Rare", "Mega Pack")],
                 konami=11765, images=[10443958, 10443957], type="XYZ Monster", frameType="xyz", typeline=["Machine", "Xyz", "Effect"]),
        api_card(473469, "Driving Snow", [api_set(473469, "LOB-EN001", "Common", "Legend")], konami=4941,
                 type="Trap Card", frameType="trap", typeline=None, race="Normal", atk=None, level=None, attribute=None),
    ]


def yy_cards(raws: List[Dict[str, Any]]):
    return load_cards_from_payload(raws)


def product(pid: int, name: str, expansion: int, metacard: int, date: str = "2023-08-01 00:00:00") -> CatalogProduct:
    return CatalogProduct(id_product=pid, name=name, id_expansion=expansion, id_metacard=metacard, date_added=date)
