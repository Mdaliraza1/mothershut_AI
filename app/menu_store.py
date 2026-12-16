"""Live menu: app/menu.py is the base, and changes made by the manager or kitchen are layered on top
from data/menu_state.json. Survives restarts and is shared by the web server and the terminal waiter
(each process reloads when the file changes).

Stock model, as kitchens actually work:
- "out of stock" is a switch the kitchen flips (86'd), and
- an optional count ("only 10 biryani today") that counts down with orders and runs out at 0.
Dishes with no count are unlimited.
"""
import copy
import json

from filelock import FileLock

from app import events, menu as base_menu
from app.config import DATA_DIR, MENU
from app.helpers import log

STATE_PATH = DATA_DIR / "menu_state.json"
_LOCK = FileLock(str(DATA_DIR / "menu_state.lock"))
_BASE = copy.deepcopy(base_menu.MENU)
_mtime = -1.0

ITEM_FIELDS = {"price", "type", "available_time", "allergens", "description"}


def _empty_state() -> dict:
    return {"overrides": {}, "added": {}, "removed": [], "out_of_stock": [], "counts": {}}


def _read_state() -> dict:
    if not STATE_PATH.exists():
        return _empty_state()
    try:
        return {**_empty_state(), **json.loads(STATE_PATH.read_text(encoding="utf-8"))}
    except (OSError, json.JSONDecodeError):
        log("[MENU] menu_state.json unreadable; using the base menu.")
        return _empty_state()


def _apply(state: dict) -> None:
    """Rebuild MENU in place (other modules hold a reference to it)."""
    menu = copy.deepcopy(_BASE)
    for category, items in state["added"].items():
        menu.setdefault(category, {}).update(copy.deepcopy(items))
    removed = set(state["removed"])
    out = set(state["out_of_stock"])
    for category in list(menu):
        for name in list(menu[category]):
            if name in removed:
                del menu[category][name]
                continue
            item = menu[category][name]
            item.update(state["overrides"].get(name, {}))
            item["available"] = name not in out
            item["stock"] = state["counts"].get(name)  # None = unlimited
    MENU.clear()
    MENU.update(menu)


def refresh() -> None:
    """Pick up changes made by another process (cheap: only reloads when the file changed)."""
    global _mtime
    mtime = STATE_PATH.stat().st_mtime if STATE_PATH.exists() else 0.0
    if mtime != _mtime:
        _apply(_read_state())
        _mtime = mtime


def _change(fn) -> dict:
    """Read-modify-write the state under the lock, then apply it."""
    global _mtime
    with _LOCK:
        state = _read_state()
        fn(state)
        STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        _apply(state)
        _mtime = STATE_PATH.stat().st_mtime
    events.bump()
    return state


def _find(name: str) -> tuple[str, dict] | tuple[None, None]:
    for category, items in MENU.items():
        if name in items:
            return category, items[name]
    return None, None


# ---------- Stock ----------

def set_available(name: str, available: bool) -> None:
    def fn(state):
        out = set(state["out_of_stock"])
        out.discard(name) if available else out.add(name)
        state["out_of_stock"] = sorted(out)
        # Back in stock with an exhausted count means "unlimited again" unless the manager sets a new count.
        if available and state["counts"].get(name) == 0:
            state["counts"].pop(name, None)
    _change(fn)
    log(f"[MENU] {name} {'back in stock' if available else 'OUT OF STOCK'}")


def set_count(name: str, count: int | None) -> None:
    def fn(state):
        if count is None:
            state["counts"].pop(name, None)
        else:
            state["counts"][name] = max(0, int(count))
            if count > 0 and name in state["out_of_stock"]:
                state["out_of_stock"].remove(name)
    _change(fn)


def adjust_count(name: str, delta: int) -> None:
    """Orders take from a limited count; removals give it back. Unlimited dishes are untouched."""
    refresh()
    item = _find(name)[1]
    if not item or item.get("stock") is None:
        return

    def fn(state):
        if name in state["counts"]:
            state["counts"][name] = max(0, state["counts"][name] + delta)
    _change(fn)


# ---------- Menu editing (manager) ----------

def update_item(name: str, fields: dict) -> None:
    clean = {k: v for k, v in fields.items() if k in ITEM_FIELDS}
    if "price" in clean:
        clean["price"] = round(float(clean["price"]), 2)
        if clean["price"] <= 0:
            raise ValueError("Price must be more than 0")
    if "type" in clean and clean["type"] not in ("veg", "nonveg"):
        raise ValueError("Type must be veg or nonveg")
    if clean.get("available_time"):
        _check_time(clean["available_time"])

    def fn(state):
        state["overrides"].setdefault(name, {}).update(clean)
        if clean.get("available_time") == "":
            state["overrides"][name]["available_time"] = None
    _change(fn)


def add_item(category: str, name: str, price: float, item_type: str, available_time: str = "") -> None:
    name = name.strip()
    if not name:
        raise ValueError("Name is required")
    if _find(name)[0]:
        raise ValueError(f"{name} is already on the menu")
    if category not in MENU and category not in _BASE:
        raise ValueError("Unknown category")
    if price <= 0:
        raise ValueError("Price must be more than 0")
    if available_time:
        _check_time(available_time)

    def fn(state):
        if name in state["removed"]:
            state["removed"].remove(name)
        item = {"price": round(float(price), 2), "type": "veg" if item_type == "veg" else "nonveg"}
        if available_time:
            item["available_time"] = available_time
        if name in _BASE.get(category, {}):
            state["overrides"].setdefault(name, {}).update(item)
        else:
            state["added"].setdefault(category, {})[name] = item
    _change(fn)


def remove_item(name: str) -> None:
    def fn(state):
        for items in state["added"].values():
            items.pop(name, None)
        if any(name in items for items in _BASE.values()) and name not in state["removed"]:
            state["removed"].append(name)
        state["overrides"].pop(name, None)
        state["counts"].pop(name, None)
        if name in state["out_of_stock"]:
            state["out_of_stock"].remove(name)
    _change(fn)


def _check_time(window: str) -> None:
    from datetime import datetime
    try:
        start, end = window.split("-")
        datetime.strptime(start.strip(), "%H:%M")
        datetime.strptime(end.strip(), "%H:%M")
    except ValueError:
        raise ValueError("Serving time must look like 11:00-16:00")


def categories() -> list[str]:
    return list(MENU)


# Load saved changes as soon as anything imports the menu store.
refresh()
