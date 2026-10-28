"""Dish details for the table screen: photo, short description, spice level, availability."""
import json
import re

from app import menu_helpers
from app.config import BASE_DIR, MENU

DETAILS_PATH = BASE_DIR / "app" / "menu_details.json"
DISHES_DIR = BASE_DIR / "static" / "dishes"
CATEGORY_IMAGES_DIR = DISHES_DIR / "category"
IMAGE_EXT = ".webp"

_details_cache: dict | None = None
_details_mtime = 0.0


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def load_details() -> dict:
    """{dish name: {"description", "spice", "visual"}} written by scripts/generate_dish_assets.py."""
    global _details_cache, _details_mtime
    if not DETAILS_PATH.exists():
        return {}
    mtime = DETAILS_PATH.stat().st_mtime
    if _details_cache is None or mtime != _details_mtime:
        _details_cache = json.loads(DETAILS_PATH.read_text(encoding="utf-8"))
        _details_mtime = mtime
    return _details_cache


def image_url(name: str) -> str | None:
    """Dish photo, else its category photo, else None (the UI draws a placeholder)."""
    slug = slugify(name)
    if (DISHES_DIR / f"{slug}{IMAGE_EXT}").exists():
        return f"/static/dishes/{slug}{IMAGE_EXT}"
    category = menu_helpers.get_item_category_name(name)
    if category and (CATEGORY_IMAGES_DIR / f"{slugify(category)}{IMAGE_EXT}").exists():
        return f"/static/dishes/category/{slugify(category)}{IMAGE_EXT}"
    return None


def dish_card(name: str) -> dict | None:
    item = menu_helpers.find_item(name)
    if not item:
        return None
    details = {**load_details().get(name, {}), **{k: item[k] for k in ("description",) if item.get(k)}}
    available, reason = True, ""
    if not menu_helpers.has_stock(name, 1):
        available, reason = False, "Out of stock"
    elif not menu_helpers.is_time_available(name):
        available = False
        window = menu_helpers.format_item_available_time(name)
        reason = f"Available {window}" if window else "Not available now"
    return {
        "name": name,
        "price": item["price"],
        "veg": menu_helpers.is_veg_item(name),
        "category": menu_helpers.get_item_category_name(name),
        "description": details.get("description", ""),
        "allergens": item.get("allergens", ""),
        "stock_count": item.get("stock"),
        "spice": details.get("spice", 0),
        "image": image_url(name),
        "available": available,
        "reason": reason,
    }


def menu_for_ui() -> list[dict]:
    from app import menu_store
    menu_store.refresh()
    return [
        {"category": category, "items": [dish_card(name) for name in items]}
        for category, items in MENU.items()
    ]
