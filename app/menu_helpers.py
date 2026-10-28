"""Menu-related helpers: items, stock, availability, combos."""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import MENU, WORD_NUMBERS
from app.menu import CATEGORY_TO_COURSE

IST = ZoneInfo("Asia/Kolkata")


def get_all_menu_items() -> list:
    """Get a flat list of all menu item names."""
    items = []
    for category_items in MENU.values():
        items.extend(category_items.keys())
    return items


def get_menu_items_by_category(category: str) -> list[str]:
    return list(MENU.get(category, {}).keys())


def get_menu_by_category_for_prompt() -> str:
    """Format menu by category for LLM context so suggestions can vary by category."""
    lines = []
    for category, items in MENU.items():
        item_list = ", ".join(items.keys())
        lines.append(f"  {category}: {item_list}")
    return "\n".join(lines)


def _human_time_12h(t) -> str:
    """Format a datetime.time as 12-hour string like '7:00 AM'."""
    # Use a fixed date only for formatting.
    dt = datetime.combine(datetime.now(IST).date(), t)
    return dt.strftime("%I:%M %p").lstrip("0")


def get_item_available_time_range(item_name: str) -> tuple[str, str] | None:
    """Return (start, end) in HH:MM if item has available_time, else None."""
    item = find_item(item_name)
    if not item:
        return None
    time_range = item.get("available_time")
    if not time_range:
        return None
    try:
        start_str, end_str = time_range.split("-")
        start = start_str.strip()
        end = end_str.strip()
        # Validate format; if invalid, treat as no constraint.
        datetime.strptime(start, "%H:%M")
        datetime.strptime(end, "%H:%M")
        return start, end
    except Exception:
        return None


def format_item_available_time(item_name: str) -> str | None:
    """Return a human-friendly window like '7:00 AM–11:00 AM', else None."""
    rng = get_item_available_time_range(item_name)
    if not rng:
        return None
    start_str, end_str = rng
    try:
        s = datetime.strptime(start_str, "%H:%M").time()
        e = datetime.strptime(end_str, "%H:%M").time()
        return f"{_human_time_12h(s)}–{_human_time_12h(e)}"
    except Exception:
        return None


def is_non_veg_item(item_name: str) -> bool:
    item = find_item(item_name)
    
    # 1. Trust the menu dictionary first
    if item and "type" in item:
        return item["type"] == "nonveg"
        
    # 2. Fallback to keyword matching for items without a "type" key
    lower = item_name.lower()
    non_veg_keywords = [
        "chicken", "mutton", "fish", "crab", "ilish", "kebab",
        "bbq", "egg", "khasi", "mangsho", "chingri", "pomfret", "bhetki", "pabda", "prawn"
    ]
    return any(keyword in lower for keyword in non_veg_keywords)


def is_veg_item(item_name: str) -> bool:
    return not is_non_veg_item(item_name)


def normalize_quantity(qty):
    """
    Convert GPT quantity safely.
    Handles: int, "2", "two", None. Limits to 1–20.
    """
    if qty is None:
        return 1
    if isinstance(qty, int):
        return max(1, min(qty, 20))
    if isinstance(qty, str):
        qty = qty.lower().strip()
        if qty.isdigit():
            return max(1, min(int(qty), 20))
        if qty in WORD_NUMBERS:
            return WORD_NUMBERS[qty]
    return 1


def get_item_price(item_name: str):
    """Get the price of a menu item, or None if not found."""
    for category_items in MENU.values():
        if item_name in category_items:
            return category_items[item_name]["price"]
    return None


def is_item_in_menu(item_name: str) -> bool:
    return get_item_price(item_name) is not None


def find_item(item_name: str) -> dict | None:
    """Return item dict from MENU or None."""
    for category in MENU.values():
        if item_name in category:
            return category[item_name]
    return None


def get_item_category_name(item_name: str) -> str | None:
    """Return the menu category name (e.g. 'Chutney & Papad') for an item, or None."""
    for category, items in MENU.items():
        if item_name in items:
            return category
    return None


def get_item_course(item_name: str) -> str | None:
    """Return 'starter', 'drink', 'side', 'main', or 'dessert' for menu item (from menu.CATEGORY_TO_COURSE), else None."""
    cat = get_item_category_name(item_name)
    if not cat:
        return None
    return CATEGORY_TO_COURSE.get(cat)


def order_has_course(order: dict, course: str) -> bool:
    """Return True if the order has at least one item in the given course."""
    items = order.get("items") or {}
    return any(get_item_course(item) == course for item in items)


def get_suggest_next_course(order: dict) -> str:
    """
    Return a short hint for the model: what to suggest next based on current order.
    Used so Maya guides: starters → main (+ drinks/sides) → dessert → bill.
    """
    items = order.get("items") or {}
    if not items:
        return "Suggest starting with starters (e.g. Papad, Chutney) or ask what they'd like to begin with."
    has_starter = order_has_course(order, "starter")
    has_main = order_has_course(order, "main")
    has_side = order_has_course(order, "side")
    has_drink = order_has_course(order, "drink")
    has_dessert = order_has_course(order, "dessert")

    if not has_starter and not has_main and not has_dessert:
        return "They have only sides/drinks or light items. Suggest starters (Chutney & Papad) or main course."
    if not has_main and not has_dessert:
        return "Suggest main course (curries, chicken, veg, etc.) and offer breads/rice and a drink with it."
    if has_main and not has_side:
        return "They have a main. Suggest breads or rice to go with it, and a drink if they don't have one."
    if has_main and not has_drink:
        return "Suggest a drink (Mango Lassi, Tea, Coffee, etc.) to go with the meal."
    if has_main and (has_side or has_drink) and not has_dessert:
        return "Main course is covered. Suggest dessert or ice cream to finish, or ask if they need anything else."
    if has_dessert:
        return "They have dessert. Ask if they need anything more or if they'd like the bill."
    return "Guide naturally: starters → main + sides + drink → dessert → bill when they're done."


def has_stock(item_name: str, qty: int) -> bool:
    """In stock: the kitchen hasn't switched it off, and any daily count covers the quantity."""
    item = find_item(item_name)
    if not item or not item.get("available", True):
        return False
    return item.get("stock") is None or item["stock"] >= qty


def reduce_stock(item_name: str, qty: int) -> None:
    from app import menu_store
    menu_store.adjust_count(item_name, -qty)


def restore_stock(item_name: str, qty: int) -> None:
    from app import menu_store
    menu_store.adjust_count(item_name, qty)


def get_out_of_stock_items() -> list[str]:
    """Return item names that are currently out of stock (stock < 1)."""
    out = []
    for item_name in get_all_menu_items():
        item = find_item(item_name)
        if not item:
            continue
        if not has_stock(item_name, 1):
            out.append(item_name)
    return out


def get_time_restricted_items() -> list[tuple[str, str]]:
    """Return [(item_name, '7:00 AM–11:00 AM'), ...] for items that have a time window."""
    out: list[tuple[str, str]] = []
    for item_name in get_all_menu_items():
        window = format_item_available_time(item_name)
        if window:
            out.append((item_name, window))
    return out


def get_unavailable_now_items() -> dict[str, str]:
    """Return mapping of items unavailable *right now* to reason: 'out_of_stock' or 'time_window:<window>'."""
    unavailable: dict[str, str] = {}
    for item_name in get_all_menu_items():
        item = find_item(item_name)
        if not item:
            continue
        if not has_stock(item_name, 1):
            unavailable[item_name] = "out_of_stock"
            continue
        if not is_time_available(item_name):
            window = format_item_available_time(item_name)
            unavailable[item_name] = f"time_window:{window}" if window else "time_window"
    return unavailable


def is_time_available(item_name: str) -> bool:
    item = find_item(item_name)
    if not item:
        return False
    time_range = item.get("available_time")
    if not time_range:
        return True
    
    try:
        start_str, end_str = time_range.split("-")
        s = datetime.strptime(start_str.strip(), "%H:%M").time()
        e = datetime.strptime(end_str.strip(), "%H:%M").time()
        now = datetime.now(IST).time()
        
        if s <= e:
            return s <= now <= e
        else:
            return now >= s or now <= e
            
    except ValueError:
        print(f"[WARNING] Invalid time format for {item_name}: '{time_range}'. Expected HH:MM-HH:MM. Defaulting to available.")
        return True 
    except Exception:
        return True


def parse_requested_count(text: str, default: int = 2, max_count: int = 10) -> int:
    if not text:
        return default
    match = re.search(r"\b(\d{1,2})\b", text)
    if match:
        return max(1, min(int(match.group(1)), max_count))
    for word, value in WORD_NUMBERS.items():
        if re.search(rf"\b{word}\b", text):
            return max(1, min(value, max_count))
    return default


def suggest_combo(veg_only: bool = False, count: int = 2) -> str:
    breads = get_menu_items_by_category("Breads")
    rice_noodles = get_menu_items_by_category("Rice & Noodles")
    mains = list(get_menu_items_by_category("Main Course Veg"))
    if not veg_only:
        mains.extend(get_menu_items_by_category("Main Course Chicken"))
        mains.extend(get_menu_items_by_category("Main Course Mutton"))
        mains.extend(get_menu_items_by_category("Main Course Fish"))

    if veg_only:
        mains = [i for i in mains if is_veg_item(i)]
        breads = [i for i in breads if is_veg_item(i)]
        rice_noodles = [i for i in rice_noodles if is_veg_item(i)]

    sides = breads + rice_noodles
    available_mains = [m for m in mains if is_time_available(m) and has_stock(m, 1)]
    available_sides = [s for s in sides if is_time_available(s) and has_stock(s, 1)]
    combos = []
    side_idx = 0
    while len(combos) < count and available_mains and available_sides:
        for main in available_mains:
            side = available_sides[side_idx % len(available_sides)]
            combos.append(f"{main} with {side}")
            if len(combos) >= count:
                break
        if len(combos) >= count:
            break
        side_idx += 1

    if combos:
        prefix = "Vegetarian combos" if veg_only else "Popular combos"
        return f"{prefix}: " + ", ".join(combos) + "."
    if veg_only:
        return "I don't have enough vegetarian combos right now, but I can suggest veg mains and sides separately."
    return "I don't have enough combos right now, but I can suggest mains and sides separately."
