"""Table-level operations for reception, kitchen and staff: floor overview, kitchen notices to a table,
rejecting an item the kitchen can't make, moving / resetting a table, and the waiting list."""
import json
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from filelock import FileLock

from app import billing, events, floor, menu_helpers, menu_store, order_service, settings_store
from app.config import DATA_DIR
from app.helpers import log

IST = ZoneInfo("Asia/Kolkata")
WAITLIST_PATH = DATA_DIR / "waitlist.json"
_WAITLIST_LOCK = FileLock(str(DATA_DIR / "waitlist.lock"))


def _now_iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


# ---------- Notices from the kitchen to a table ----------

def add_notice(table: int, session: str, text: str) -> bool:
    """Queue a message for the guest. Maya relays it (live if she's connected, otherwise next time she speaks)."""
    order = order_service.load_order(table)
    if order.get("session_id") != session or not order_service.order_path(table).exists():
        return False
    order.setdefault("notices", []).append({"id": uuid.uuid4().hex[:8], "text": text, "time": _now_iso(), "told": False})
    order_service.save_order(table, order)
    log(f"[NOTICE] Table {table}: {text}")
    return True


def mark_notices_told(table: int, ids: list[str]) -> None:
    order = order_service.load_order(table)
    changed = False
    for n in order.get("notices") or []:
        if n["id"] in ids and not n.get("told"):
            n["told"] = True
            changed = True
    if changed:
        order_service.save_order(table, order)


def reject_item(ticket_id: str, item: str, reason: str, mark_out_of_stock: bool) -> dict:
    """Kitchen can't make a dish on a ticket: take it off the order and the bill, tell the guest, optionally 86 it."""
    ticket = next((t for t in floor.list_tickets() if t["id"] == ticket_id), None)
    if not ticket:
        raise ValueError("Ticket not found")
    line = next((l for l in ticket["items"] if l["item"] == item and not l.get("rejected")), None)
    if not line:
        raise ValueError("Item not on this ticket")
    reason = reason.strip() or "it has run out"
    floor.mark_line_rejected(ticket_id, item, reason)

    table, session = ticket["table"], ticket.get("session", "")
    order = order_service.load_order(table)
    if order.get("session_id") == session and item in order.get("items", {}):
        remaining = order["items"][item] - line["qty"]
        if remaining > 0:
            order["items"][item] = remaining
            order["sent_items"][item] = max(0, order["sent_items"].get(item, 0) - line["qty"])
        else:
            order["items"].pop(item)
            order["sent_items"].pop(item, None)
            (order.get("notes") or {}).pop(item, None)
            if order.get("last_item") == item:
                order["last_item"] = None
        order.pop("bill", None)
        order_service.save_order(table, order)
        add_notice(table, session, f"Sorry — the kitchen can't make {item} right now ({reason}). It has been taken off the order; suggest an alternative.")
    if mark_out_of_stock:
        menu_store.set_available(item, False)
    return ticket


# ---------- Floor overview ----------

def _status(order: dict, kitchen: dict) -> str:
    if order.get("payment"):
        return "paying"
    if order.get("bill"):
        return "bill"
    if order_service.pending_items(order):
        return "ordering"
    if order.get("items"):
        return "dining"
    return "seated"


def overview() -> list[dict]:
    """One entry per table (configured count plus any other table with guests)."""
    configured = settings_store.get("tables")
    active = set(order_service.active_tables())
    requests = floor.list_requests(include_done=False)
    out = []
    for table in sorted(set(range(1, configured + 1)) | active):
        if table not in active:
            out.append({"table": table, "status": "free"})
            continue
        order = order_service.load_order(table)
        session = order.get("session_id", "")
        kitchen = floor.item_status(table, session)
        lines = []
        for name, qty in order.get("items", {}).items():
            lines.append({
                "name": name, "qty": qty, "price": menu_helpers.get_item_price(name) or 0,
                "notes": (order.get("notes") or {}).get(name, ""),
                "status": "pending" if name in order_service.pending_items(order) else kitchen.get(name, {}).get("status", "new"),
            })
        mine = [r for r in requests if r["table"] == table and r.get("session") == session]
        out.append({
            "table": table,
            "status": _status(order, kitchen),
            "guest": billing.party_summary(order.get("party")),
            "opened_at": order.get("opened_at"),
            "language": order.get("language"),
            "lines": lines,
            "total": sum(l["price"] * l["qty"] for l in lines),
            "bill": order.get("bill"),
            "payment": order.get("payment"),
            "requests": [{"id": r["id"], "type": r["type"], "message": r["message"]} for r in mine],
            "overdue": any(st.get("overdue") for st in kitchen.values()),
        })
    return out


def move_table(src: int, dst: int) -> None:
    if src == dst:
        raise ValueError("Pick a different table")
    if not order_service.order_path(src).exists():
        raise ValueError(f"Table {src} has no guests")
    if order_service.order_path(dst).exists() and order_service.load_order(dst).get("items"):
        raise ValueError(f"Table {dst} is occupied")
    order = order_service.load_order(src)
    order.pop("bill", None)  # the bill shows the table number; it is regenerated when asked
    order_service.save_order(dst, order)
    order_service.delete_order(src)
    floor.retable_session(order.get("session_id", ""), src, dst)
    log(f"[RECEPTION] Guests moved from table {src} to {dst}")


def reset_table(table: int) -> None:
    """Clear a table without billing (guests left / demo). Dishes never sent to the kitchen go back to stock."""
    order = order_service.load_order(table)
    for item, qty in order_service.pending_items(order).items():
        menu_helpers.restore_stock(item, qty)
    floor.close_session_requests(table, order.get("session_id", ""))
    order_service.delete_order(table)
    log(f"[RECEPTION] Table {table} reset")


def seat_guest(table: int, name: str, size: int) -> None:
    if order_service.order_path(table).exists() and order_service.load_order(table).get("items"):
        raise ValueError(f"Table {table} is occupied")
    order = order_service.load_order(table)
    order["party"] = {**(order.get("party") or {}), "name": name.strip(), "adults": max(1, int(size))}
    order_service.save_order(table, order)


# ---------- Waiting list ----------

def _read_waitlist() -> list[dict]:
    if not WAITLIST_PATH.exists():
        return []
    try:
        return json.loads(WAITLIST_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def waitlist() -> list[dict]:
    return _read_waitlist()


def waitlist_add(name: str, size: int, phone: str = "", note: str = "") -> dict:
    if not name.strip():
        raise ValueError("Name is required")
    entry = {"id": uuid.uuid4().hex[:8], "name": name.strip(), "size": max(1, int(size)), "phone": phone.strip(),
             "note": note.strip(), "added_at": _now_iso()}
    with _WAITLIST_LOCK:
        items = _read_waitlist() + [entry]
        WAITLIST_PATH.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    events.bump()
    return entry


def waitlist_remove(entry_id: str) -> dict | None:
    with _WAITLIST_LOCK:
        items = _read_waitlist()
        entry = next((e for e in items if e["id"] == entry_id), None)
        WAITLIST_PATH.write_text(json.dumps([e for e in items if e["id"] != entry_id], indent=2, ensure_ascii=False), encoding="utf-8")
    events.bump()
    return entry
