"""Order load/save and order actions (add one more, cancel last, etc.)."""
import json
import os
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from filelock import FileLock

from app.config import ORDERS_DIR
from app import events, menu_helpers

IST = ZoneInfo("Asia/Kolkata")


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
            data.setdefault("notes", {})
            data.setdefault("sent_items", {})
            data.setdefault("session_id", uuid.uuid4().hex[:10])
            data.setdefault("opened_at", datetime.now(IST).isoformat(timespec="seconds"))
            return data
    return {
        "items": {}, "language": "english", "last_item": None, "conversation_history": [],
        "notes": {}, "sent_items": {},
        # Identifies this seating; kitchen tickets and staff requests are tagged with it.
        "session_id": uuid.uuid4().hex[:10],
        "opened_at": datetime.now(IST).isoformat(timespec="seconds"),
    }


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
            events.bump()
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise


def active_tables() -> list[int]:
    """Tables that have an order file (seated guests)."""
    out = []
    for path in ORDERS_DIR.glob("table_*.json"):
        try:
            out.append(int(path.stem.split("_", 1)[1]))
        except ValueError:
            continue
    return sorted(out)


def delete_order(table: int) -> None:
    lock = FileLock(str(order_lock_path(table)))
    with lock:
        if order_path(table).exists():
            order_path(table).unlink()
            events.bump()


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
    menu_helpers.restore_stock(last, qty)
    return True, f"Removed {last} from your order."


def reduce_one(order: dict) -> tuple[bool, str]:
    last = order.get("last_item")
    if not last or last not in order["items"]:
        return False, "Nothing to reduce."
    order["items"][last] -= 1
    menu_helpers.restore_stock(last, 1)
    if order["items"][last] <= 0:
        order["items"].pop(last)
    return True, f"Reduced one {last}."


def replace_item(order: dict, old_item: str, new_item: str) -> tuple[bool, str]:
    if old_item not in order["items"]:
        return False, f"{old_item} is not in your order."
    if not menu_helpers.is_item_in_menu(new_item):
        return False, f"{new_item} is not available."
    qty = order["items"].pop(old_item)
    menu_helpers.restore_stock(old_item, qty)
    if not menu_helpers.has_stock(new_item, qty):
        return False, f"Not enough stock for {new_item}."
    order["items"][new_item] = qty
    menu_helpers.reduce_stock(new_item, qty)
    order["last_item"] = new_item
    return True, f"Replaced {old_item} with {new_item}."


def pending_items(order: dict) -> dict[str, int]:
    """Items (and quantities) added to the order but not yet sent to the kitchen."""
    sent = order.get("sent_items") or {}
    return {
        item: qty - sent.get(item, 0)
        for item, qty in order.get("items", {}).items()
        if qty - sent.get(item, 0) > 0
    }


def sync_sent_items(order: dict) -> dict[str, int]:
    """
    After a removal, cap sent_items at what is still ordered.
    Returns {item: qty} that had already gone to the kitchen and must now be cancelled there.
    """
    sent = order.setdefault("sent_items", {})
    items = order.get("items", {})
    cancelled = {}
    for item, qty in list(sent.items()):
        remaining = items.get(item, 0)
        if qty > remaining:
            cancelled[item] = qty - remaining
            if remaining:
                sent[item] = remaining
            else:
                sent.pop(item)
    notes = order.get("notes") or {}
    for item in list(notes):
        if item not in items:
            notes.pop(item)
    return cancelled
