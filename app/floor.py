"""Floor operations: kitchen tickets and staff requests, stored as JSON files.

Kitchen ticket (NEW / REMAKE): new -> cooking -> ready -> served.  CANCEL tickets: new -> done.
When the kitchen marks a ticket ready, a "serve" request appears on the staff screen; when staff
mark it done, the ticket becomes served. Tickets and requests carry the order's session id, so a
new family at the same table never sees the previous family's status.
"""
import json
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from filelock import FileLock

from app import events, menu_helpers
from app.config import ORDERS_DIR
from app.helpers import log

IST = ZoneInfo("Asia/Kolkata")

KITCHEN_DIR = ORDERS_DIR / "kitchen"
STAFF_DIR = ORDERS_DIR / "staff"
_LOCK = FileLock(str(ORDERS_DIR / "floor.lock"))

TICKET_STATUSES = ("new", "cooking", "ready", "served", "done")
REQUEST_STATUSES = ("open", "ack", "done")
REQUEST_TYPES = ("water", "cutlery", "cleaning", "assistance", "manager", "complaint", "payment", "serve", "chase")
# Rough preparation times (minutes from being sent to the kitchen) used for "how long will it take?".
PREP_MINUTES = {"starter": 12, "main": 20, "side": 10, "drink": 5, "dessert": 8}


def _now() -> datetime:
    return datetime.now(IST)


def _stamp() -> str:
    return _now().isoformat(timespec="seconds")


def _read(path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write(path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    events.bump()


def _today() -> str:
    return _now().date().isoformat()


def _normalise_ticket(t: dict) -> dict:
    # Tickets written before statuses existed only had a "done" flag.
    if "status" not in t:
        t["status"] = ("done" if t.get("kind") == "CANCEL" else "served") if t.get("done") else "new"
    return t


# ---------- Kitchen tickets ----------

def send_kitchen_ticket(table: int, session: str, lines: list[tuple[str, int, str]], kind: str = "NEW", guest: str = "") -> dict:
    """lines = [(item, qty, notes)]. kind = NEW, CANCEL or REMAKE."""
    now = _now()
    ticket = {
        "id": f"table_{table}_{now.strftime('%Y%m%d-%H%M%S-%f')}_{kind.lower()}",
        "table": table,
        "session": session,
        "kind": kind,
        "guest": guest,
        "time": now.isoformat(timespec="seconds"),
        "status": "new",
        "updated_at": now.isoformat(timespec="seconds"),
        "items": [{"item": i, "qty": q, "notes": n} for i, q, n in lines],
    }
    with _LOCK:
        _write(KITCHEN_DIR / f"{ticket['id']}.json", ticket)
    summary = "; ".join(f"{q} x {i}" + (f" ({n})" if n else "") for i, q, n in lines)
    log(f"[KITCHEN] Table {table} {kind}: {summary}")
    return ticket


def list_tickets(table: int | None = None, session: str | None = None) -> list[dict]:
    """Today's tickets, newest first."""
    today = _today()
    out = []
    if KITCHEN_DIR.exists():
        for path in KITCHEN_DIR.glob("*.json"):
            t = _read(path)
            if not t or not t.get("time", "").startswith(today):
                continue
            t.setdefault("id", path.stem)
            if table is not None and t.get("table") != table:
                continue
            if session is not None and t.get("session") != session:
                continue
            out.append(_normalise_ticket(t))
    out.sort(key=lambda t: t["time"], reverse=True)
    return out


def set_ticket_status(ticket_id: str, status: str) -> dict | None:
    if status not in TICKET_STATUSES or "/" in ticket_id or "\\" in ticket_id:
        return None
    path = KITCHEN_DIR / f"{ticket_id}.json"
    with _LOCK:
        t = _read(path)
        if not t:
            return None
        t = _normalise_ticket(t)
        t["status"] = status
        t["updated_at"] = _stamp()
        _write(path, t)
    if status == "ready" and t.get("kind") != "CANCEL":
        items = ", ".join(f"{i['qty']} x {i['item']}" for i in t["items"])
        create_request(t["table"], t.get("session", ""), "serve", f"Serve: {items}", {"ticket_id": t.get("id", ticket_id)}, guest=t.get("guest", ""))
    return t


def mark_line_rejected(ticket_id: str, item: str, reason: str) -> None:
    """Kitchen can't make this line. If nothing on the ticket is left to cook, the ticket is finished."""
    path = KITCHEN_DIR / f"{ticket_id}.json"
    with _LOCK:
        t = _read(path)
        if not t:
            return
        t = _normalise_ticket(t)
        for line in t["items"]:
            if line["item"] == item and not line.get("rejected"):
                line["rejected"] = reason
                break
        if all(line.get("rejected") for line in t["items"]):
            t["status"] = "done"
        t["updated_at"] = _stamp()
        _write(path, t)


def retable_session(session: str, src: int, dst: int) -> None:
    """Guests moved tables: their tickets and open requests follow them."""
    with _LOCK:
        for directory in (KITCHEN_DIR, STAFF_DIR):
            if not directory.exists():
                continue
            for path in directory.glob("*.json"):
                d = _read(path)
                if d and d.get("session") == session and d.get("table") == src:
                    d["table"] = dst
                    _write(path, d)


def item_status(table: int, session: str) -> dict[str, dict]:
    """{item: {"status", "sent_at", "eta_min", "overdue"}} from this session's NEW/REMAKE tickets (latest ticket wins)."""
    out: dict[str, dict] = {}
    for t in sorted(list_tickets(table, session), key=lambda t: t["time"]):
        if t.get("kind") == "CANCEL":
            continue
        sent = datetime.fromisoformat(t["time"])
        for line in t["items"]:
            if line.get("rejected"):
                continue
            course = menu_helpers.get_item_course(line["item"]) or "main"
            prep = PREP_MINUTES.get(course, 15)
            elapsed = (_now() - sent).total_seconds() / 60
            out[line["item"]] = {
                "status": t["status"],
                "sent_at": t["time"],
                "eta_min": max(0, round(prep - elapsed)),
                "overdue": t["status"] in ("new", "cooking") and elapsed > prep + 5,
                "remake": t.get("kind") == "REMAKE",
            }
    return out


# ---------- Staff requests ----------

def create_request(table: int, session: str, req_type: str, message: str, extra: dict | None = None, guest: str = "") -> dict:
    """Raise a request on the staff screen. Repeats of an open request (e.g. water twice) update it instead of duplicating."""
    req_type = req_type if req_type in REQUEST_TYPES else "assistance"
    with _LOCK:
        if req_type not in ("complaint", "serve"):
            for r in list_requests(include_done=False):
                if r["table"] == table and r.get("session") == session and r["type"] == req_type:
                    r.update(message=message, time=_stamp(), status="open", **(extra or {}))
                    _write(STAFF_DIR / f"{r['id']}.json", r)
                    return r
        now = _now()
        req = {
            "id": f"req_{now.strftime('%Y%m%d-%H%M%S-%f')}_{uuid.uuid4().hex[:4]}",
            "table": table,
            "session": session,
            "guest": guest,
            "type": req_type,
            "message": message,
            "time": now.isoformat(timespec="seconds"),
            "status": "open",
            **(extra or {}),
        }
        _write(STAFF_DIR / f"{req['id']}.json", req)
    log(f"[STAFF] Table {table} {req_type}: {message}")
    return req


def list_requests(include_done: bool = True, done_within_minutes: int = 30) -> list[dict]:
    """Today's requests: all open/acknowledged, plus those finished recently."""
    today = _today()
    cutoff = (_now() - timedelta(minutes=done_within_minutes)).isoformat(timespec="seconds")
    out = []
    if STAFF_DIR.exists():
        for path in STAFF_DIR.glob("*.json"):
            r = _read(path)
            if not r or not r.get("time", "").startswith(today):
                continue
            if r["status"] == "done" and (not include_done or r.get("done_at", r["time"]) < cutoff):
                continue
            out.append(r)
    out.sort(key=lambda r: r["time"])
    return out


def get_request(req_id: str) -> dict | None:
    if "/" in req_id or "\\" in req_id:
        return None
    return _read(STAFF_DIR / f"{req_id}.json")


def set_request_status(req_id: str, status: str) -> dict | None:
    if status not in REQUEST_STATUSES:
        return None
    with _LOCK:
        r = get_request(req_id)
        if not r:
            return None
        r["status"] = status
        if status == "done":
            r["done_at"] = _stamp()
        _write(STAFF_DIR / f"{req_id}.json", r)
    if status == "done" and r["type"] == "serve" and r.get("ticket_id"):
        set_ticket_status(r["ticket_id"], "served")
    return r


def close_session_requests(table: int, session: str) -> None:
    """Table paid and closed: nothing left to do for it."""
    for r in list_requests(include_done=False):
        if r["table"] == table and r.get("session") == session and r["type"] != "serve":
            set_request_status(r["id"], "done")
