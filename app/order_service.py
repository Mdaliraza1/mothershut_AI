"""Order load/save and order actions (add one more, cancel last, etc.)."""
import json
import os
import tempfile
from pathlib import Path

from filelock import FileLock

from app.config import ORDERS_DIR
from app import menu_helpers


def order_path(table: int) -> Path:
    return ORDERS_DIR / f"table_{table}.json"


def order_lock_path(table: int) -> Path:
    return ORDERS_DIR / f"table_{table}.json.lock"


def load_order(table: int) -> dict:
    lock = FileLock(str(order_lock_path(table)))
    with lock:
        if order_path(table).exists():
            data = json.loads(order_path(table).read_text(encoding="utf-8"))
            data.setdefault("items", {})
            data.setdefault("language", "english")
            data.setdefault("last_item", None)
            data.setdefault("conversation_history", [])
            return data
    return {"items": {}, "language": "english", "last_item": None, "conversation_history": []}


def save_order(table: int, data: dict) -> None:
    target = order_path(table)
    orders_dir = target.parent
    orders_dir.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(order_lock_path(table)))
    with lock:
        fd, tmp_name = tempfile.mkstemp(suffix=".json", dir=str(orders_dir), prefix="order_")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp_name, str(target))
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise


def delete_order(table: int) -> None:
    lock = FileLock(str(order_lock_path(table)))
    with lock:
        if order_path(table).exists():
            order_path(table).unlink()


def add_one_more(order: dict) -> tuple[bool, str]:
    last = order.get("last_item")
    if not last:
        return False, "There is nothing to add more."
    if not menu_helpers.has_stock(last, 1):
        return False, f"Sorry, {last} is out of stock."
    order["items"][last] += 1
    menu_helpers.reduce_stock(last, 1)
    return True, f"Added one more {last}."


def cancel_last_item(order: dict) -> tuple[bool, str]:
    last = order.get("last_item")
    if not last or last not in order["items"]:
        return False, "Nothing to cancel."
    qty = order["items"].pop(last)
    item = menu_helpers.find_item(last)
    if item:
        item["stock"] += qty
    return True, f"Removed {last} from your order."


def reduce_one(order: dict) -> tuple[bool, str]:
    last = order.get("last_item")
    if not last or last not in order["items"]:
        return False, "Nothing to reduce."
    order["items"][last] -= 1
    menu_helpers.find_item(last)["stock"] += 1
    if order["items"][last] <= 0:
        order["items"].pop(last)
    return True, f"Reduced one {last}."


def replace_item(order: dict, old_item: str, new_item: str) -> tuple[bool, str]:
    if old_item not in order["items"]:
        return False, f"{old_item} is not in your order."
    if not menu_helpers.is_item_in_menu(new_item):
        return False, f"{new_item} is not available."
    qty = order["items"].pop(old_item)
    old = menu_helpers.find_item(old_item)
    if old:
        old["stock"] += qty
    if not menu_helpers.has_stock(new_item, qty):
        return False, f"Not enough stock for {new_item}."
    order["items"][new_item] = qty
    menu_helpers.reduce_stock(new_item, qty)
    order["last_item"] = new_item
    return True, f"Replaced {old_item} with {new_item}."
