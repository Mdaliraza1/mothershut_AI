"""Back-of-house routes: home, tablet setup, reception (host stand), kitchen stock control and the manager office."""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app import billing, dish_catalog, events, floor, menu_helpers, menu_store, order_service, settings_store, tables, waiter
from app.auth import require_manager, require_staff
from app.table_routes import page_context, templates

router = APIRouter()


class MoveTable(BaseModel):
    to: int


class SeatGuest(BaseModel):
    name: str
    size: int
    waitlist_id: str = ""


class Settle(BaseModel):
    method: str


class WaitlistEntry(BaseModel):
    name: str
    size: int
    phone: str = ""
    note: str = ""


class Availability(BaseModel):
    item: str
    available: bool


class RejectItem(BaseModel):
    item: str
    reason: str = ""
    out_of_stock: bool = True


class KitchenNote(BaseModel):
    text: str


class ItemUpdate(BaseModel):
    name: str
    price: float | None = None
    type: str | None = None
    available_time: str | None = None
    allergens: str | None = None
    description: str | None = None


class NewItem(BaseModel):
    category: str
    name: str
    price: float
    type: str = "veg"
    available_time: str = ""


class ItemName(BaseModel):
    name: str


class StockCount(BaseModel):
    name: str
    count: int | None = None


class VoidBill(BaseModel):
    reason: str


def _bad_request(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- Pages ----------

@router.get("/")
def home(request: Request):
    return templates.TemplateResponse("home.html", page_context(request, tables=settings_store.get("tables")))


@router.get("/health")
def health():
    return {"status": "ok", "service": "Maya AI Waiter"}


@router.get("/setup")
def setup_page(request: Request):
    return templates.TemplateResponse("setup.html", page_context(request, tables=settings_store.get("tables")))


@router.get("/reception")
def reception_page(request: Request):
    return templates.TemplateResponse("reception.html", page_context(request))


@router.get("/manager")
def manager_page(request: Request):
    return templates.TemplateResponse("manager.html", page_context(request))


# ---------- Reception ----------

@router.get("/api/reception/tables", dependencies=[Depends(require_staff)])
def reception_tables():
    return {"tables": tables.overview(), "waitlist": tables.waitlist()}


@router.get("/api/reception/events", dependencies=[Depends(require_staff)])
def reception_events(request: Request):
    return events.stream(request, reception_tables)


@router.post("/api/reception/tables/{table}/move", dependencies=[Depends(require_staff)])
def reception_move(table: int, body: MoveTable):
    _bad_request(tables.move_table, table, body.to)
    return {"ok": True}


@router.post("/api/reception/tables/{table}/reset", dependencies=[Depends(require_staff)])
def reception_reset(table: int):
    tables.reset_table(table)
    return {"ok": True}


@router.post("/api/reception/tables/{table}/seat", dependencies=[Depends(require_staff)])
def reception_seat(table: int, body: SeatGuest):
    _bad_request(tables.seat_guest, table, body.name, body.size)
    if body.waitlist_id:
        tables.waitlist_remove(body.waitlist_id)
    return {"ok": True}


@router.post("/api/reception/tables/{table}/settle", dependencies=[Depends(require_staff)])
def reception_settle(table: int, body: Settle):
    """Take payment at the counter: bill (if needed), record the method, close the table."""
    if body.method not in billing.PAYMENT_METHODS:
        raise HTTPException(400, "Payment method must be cash, card or UPI")
    order = order_service.load_order(table)
    if not order.get("items"):
        raise HTTPException(400, "Nothing to bill on this table")
    if not order.get("bill"):
        out = waiter.execute_tool("get_bill", {}, order, table)
        order = order_service.load_order(table)
        if not order.get("bill"):
            raise HTTPException(400, out)
    if not order.get("payment") or order["payment"]["method"] != body.method:
        waiter.execute_tool("set_payment_method", {"method": body.method}, order, table)
        order = order_service.load_order(table)
    out = waiter.close_table(order, table, by_staff=True)
    waiter.log_transcript(table, "TOOL", f"close_table (settled at reception, {body.method}) -> {out}")
    return {"ok": True}


@router.post("/api/reception/waitlist", dependencies=[Depends(require_staff)])
def waitlist_add(body: WaitlistEntry):
    return _bad_request(tables.waitlist_add, body.name, body.size, body.phone, body.note)


@router.post("/api/reception/waitlist/{entry_id}/remove", dependencies=[Depends(require_staff)])
def waitlist_remove(entry_id: str):
    tables.waitlist_remove(entry_id)
    return {"ok": True}


@router.get("/api/bills/{bill_no}", dependencies=[Depends(require_staff)])
def bill_record(bill_no: str):
    record = billing.get_bill_record(bill_no)
    if not record:
        raise HTTPException(404, "Bill not found")
    return {**record, "text": billing.format_bill(record)}


# ---------- Kitchen stock control ----------

@router.get("/api/kitchen/menu", dependencies=[Depends(require_staff)])
def kitchen_menu():
    menu_store.refresh()
    return [
        {"category": category, "items": [
            {"name": n, "available": menu_helpers.has_stock(n, 1), "switched_off": not item.get("available", True),
             "count": item.get("stock")}
            for n, item in items.items()
        ]}
        for category, items in menu_store.MENU.items()
    ]


@router.post("/api/kitchen/menu/availability", dependencies=[Depends(require_staff)])
def kitchen_availability(body: Availability):
    if not menu_helpers.find_item(body.item):
        raise HTTPException(404, "Dish not found")
    menu_store.set_available(body.item, body.available)
    return {"ok": True}


@router.post("/api/kitchen/tickets/{ticket_id}/reject", dependencies=[Depends(require_staff)])
def kitchen_reject(ticket_id: str, body: RejectItem):
    _bad_request(tables.reject_item, ticket_id, body.item, body.reason, body.out_of_stock)
    return {"ok": True}


@router.post("/api/kitchen/tickets/{ticket_id}/note", dependencies=[Depends(require_staff)])
def kitchen_note(ticket_id: str, body: KitchenNote):
    ticket = next((t for t in floor.list_tickets() if t["id"] == ticket_id), None)
    if not ticket or not body.text.strip():
        raise HTTPException(400, "Ticket not found or empty message")
    if not tables.add_notice(ticket["table"], ticket.get("session", ""), f"Message from the kitchen: {body.text.strip()}"):
        raise HTTPException(400, "Those guests have already left")
    return {"ok": True}


# ---------- Manager ----------

def _day(value: str | None) -> date:
    if not value:
        return datetime.now(billing.IST).date()
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, "Date must be YYYY-MM-DD")


@router.get("/api/manager/report", dependencies=[Depends(require_manager)])
def manager_report(day: str | None = None):
    return billing.daily_report(_day(day))


@router.get("/api/manager/bills", dependencies=[Depends(require_manager)])
def manager_bills(day: str | None = None):
    return [{**b, "text": billing.format_bill(b)} for b in billing.paid_bills(_day(day))]


@router.post("/api/manager/bills/{bill_no}/void", dependencies=[Depends(require_manager)])
def manager_void(bill_no: str, body: VoidBill):
    return _bad_request(billing.void_bill, bill_no, body.reason)


@router.get("/api/manager/menu", dependencies=[Depends(require_manager)])
def manager_menu():
    menu_store.refresh()
    out = []
    for category, items in menu_store.MENU.items():
        rows = []
        for name, item in items.items():
            card = dish_catalog.dish_card(name)
            rows.append({
                "name": name, "price": item["price"], "type": item.get("type") or ("nonveg" if menu_helpers.is_non_veg_item(name) else "veg"),
                "available_time": item.get("available_time") or "", "allergens": item.get("allergens", ""),
                "description": card["description"], "image": card["image"],
                "switched_off": not item.get("available", True), "count": item.get("stock"),
            })
        out.append({"category": category, "items": rows})
    return out


@router.post("/api/manager/menu/update", dependencies=[Depends(require_manager)])
def manager_menu_update(body: ItemUpdate):
    if not menu_helpers.find_item(body.name):
        raise HTTPException(404, "Dish not found")
    fields = {k: v for k, v in body.model_dump().items() if k != "name" and v is not None}
    _bad_request(menu_store.update_item, body.name, fields)
    return {"ok": True}


@router.post("/api/manager/menu/add", dependencies=[Depends(require_manager)])
def manager_menu_add(body: NewItem):
    _bad_request(menu_store.add_item, body.category, body.name, body.price, body.type, body.available_time)
    return {"ok": True}


@router.post("/api/manager/menu/remove", dependencies=[Depends(require_manager)])
def manager_menu_remove(body: ItemName):
    menu_store.remove_item(body.name)
    return {"ok": True}


@router.post("/api/manager/menu/count", dependencies=[Depends(require_manager)])
def manager_menu_count(body: StockCount):
    if not menu_helpers.find_item(body.name):
        raise HTTPException(404, "Dish not found")
    menu_store.set_count(body.name, body.count)
    return {"ok": True}


@router.post("/api/manager/menu/availability", dependencies=[Depends(require_manager)])
def manager_availability(body: Availability):
    return kitchen_availability(body)


@router.get("/api/manager/settings", dependencies=[Depends(require_manager)])
def manager_settings():
    return settings_store.all_settings()


@router.post("/api/manager/settings", dependencies=[Depends(require_manager)])
def manager_settings_update(changes: dict):
    return _bad_request(settings_store.update, changes)
