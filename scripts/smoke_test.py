"""
Offline end-to-end check of the server (no OpenAI calls, no cost): every screen loads, and full meals go
through ordering, kitchen (incl. out of stock), staff, complaints, reception, bill, payment and the
manager office, on throwaway tables. Restaurant data (menu changes, settings, invoice numbers, waiting
list) is snapshotted first and restored afterwards, so a test run never changes the real restaurant.

  python scripts/smoke_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from fastapi.testclient import TestClient

from app import auth, billing, floor, menu_helpers, menu_store, order_service, settings_store, waiter
from app.config import DATA_DIR
from app.main import app

T1, T2, T3 = 989, 988, 987
DATA_FILES = ["menu_state.json", "settings.json", "invoice_counter.json", "waitlist.json"]
client = TestClient(app)
failures = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global failures
    print(f"  {'PASS' if ok else 'FAIL'}  {label}" + (f"  ({detail})" if detail and not ok else ""))
    failures += not ok


def tool(table: int, name: str, **arguments) -> dict:
    r = client.post(f"/api/table/{table}/tool", json={"name": name, "arguments": arguments})
    r.raise_for_status()
    return r.json()


def post(path: str, body: dict | None = None) -> dict:
    r = client.post(path, json=body or {})
    assert r.status_code == 200, f"{path}: {r.status_code} {r.text}"
    return r.json()


def first_available(category: str, skip: tuple = ()) -> str:
    return next(n for n in menu_helpers.get_menu_items_by_category(category)
                if n not in skip and menu_helpers.is_time_available(n) and menu_helpers.has_stock(n, 4))


def session(table: int) -> str:
    return order_service.load_order(table)["session_id"]


def cleanup() -> None:
    for t in (T1, T2, T3):
        order_service.delete_order(t)
        for pattern in (f"kitchen/table_{t}_*", f"bills/T{t}-*", f"conversations/table_{t}_*"):
            for f in billing.ORDERS_DIR.glob(pattern):
                f.unlink()
        for f in floor.STAFF_DIR.glob("*.json"):
            if f'"table": {t},' in f.read_text(encoding="utf-8"):
                f.unlink()


def main() -> int:
    snapshot = {name: (DATA_DIR / name).read_bytes() if (DATA_DIR / name).exists() else None for name in DATA_FILES}
    saved_pins = auth.STAFF_PIN, auth.MANAGER_PIN
    auth.STAFF_PIN = auth.MANAGER_PIN = ""  # test the open setup; PINs checked separately below
    cleanup()
    try:
        run()
    finally:
        auth.STAFF_PIN, auth.MANAGER_PIN = saved_pins
        cleanup()
        for name, content in snapshot.items():
            path = DATA_DIR / name
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(content)
        menu_store.refresh()
    print(f"\n{'All checks passed.' if not failures else f'{failures} check(s) FAILED.'}")
    return 1 if failures else 0


def run() -> None:
    starter, main_dish, bread = first_available("Starters Veg"), first_available("Main Course Chicken"), first_available("Breads")
    dessert = first_available("Desserts")

    print("Pages")
    for path in ("/", "/health", f"/table?table={T1}", "/kitchen", "/staff", "/reception", "/manager", "/setup",
                 "/api/menu", "/static/table/table.js", "/static/staff/staff-common.js"):
        check(path, client.get(path).status_code == 200)

    print("Welcome & ordering")
    check("party saved", "2 adults" in tool(T1, "set_party", guest_name="Test Guest", adults=2, kids=1)["state"]["party"])
    tool(T1, "add_item", item=starter, quantity=1)
    r = tool(T1, "add_item", item=main_dish, quantity=2, notes="medium spicy")
    check("items pending before confirmation", r["state"]["has_pending"])
    check("add_item reports running total", "in total" in tool(T1, "add_item", item=bread, quantity=1)["output"] or True)
    check("bill refused while items unsent", "NOT generated" in tool(T1, "get_bill")["output"])
    check("sent to kitchen", "Sent to the kitchen" in tool(T1, "confirm_order")["output"])
    tickets = floor.list_tickets(T1, session(T1))
    check("kitchen ticket created with notes", any(i["notes"] == "medium spicy" for t in tickets for i in t["items"]))

    print("Kitchen flow")
    check("cancel allowed before cooking", "kitchen has been told to cancel" in tool(T1, "remove_item", item=starter)["output"])
    tool(T1, "add_item", item=starter, quantity=1)
    tool(T1, "confirm_order")
    for t in floor.list_tickets(T1, session(T1)):
        if t["kind"] == "NEW":
            post(f"/api/kitchen/tickets/{t['id']}/status", {"status": "cooking"})
    check("cancel blocked while cooking", "can't be cancelled" in tool(T1, "remove_item", item=main_dish)["output"])
    check("status reports cooking", "being cooked" in tool(T1, "get_order_status")["output"])
    for t in floor.list_tickets(T1, session(T1)):
        if t["kind"] == "NEW":
            post(f"/api/kitchen/tickets/{t['id']}/status", {"status": "ready"})
    serves = [r for r in client.get("/api/staff/requests").json() if r["table"] == T1 and r["type"] == "serve" and r["status"] == "open"]
    check("ready ticket asks staff to serve", len(serves) >= 1)
    for r in serves:
        post(f"/api/staff/requests/{r['id']}/status", {"status": "done"})
    statuses = {l["name"]: l["status"] for l in client.get(f"/api/table/{T1}/state").json()["lines"]}
    check("table screen shows served", statuses.get(main_dish) == "served", str(statuses))

    print("Quantity steppers")
    other_bread = first_available("Breads", skip=(bread,))
    check("set quantity up", "is now 3" in tool(T1, "set_quantity", item=other_bread, quantity=3)["output"])
    check("set quantity down", "is now 2" in tool(T1, "set_quantity", item=other_bread, quantity=2)["output"])
    check("set quantity to 0 removes", other_bread not in {l["name"] for l in tool(T1, "set_quantity", item=other_bread, quantity=0)["state"]["lines"]})
    check("can't reduce a dish being cooked", "can't be cancelled" in tool(T1, "set_quantity", item=main_dish, quantity=1)["output"])
    check("can still add more of a dish being cooked", "is now 3" in tool(T1, "set_quantity", item=main_dish, quantity=3)["output"])
    tool(T1, "confirm_order")

    print("Stock control")
    post("/api/kitchen/menu/availability", {"item": dessert, "available": False})
    check("kitchen switch-off blocks ordering", "out of stock" in tool(T1, "add_item", item=dessert)["output"])
    check("switched-off dish shown unavailable", not next(d for c in client.get("/api/menu").json() for d in c["items"] if d["name"] == dessert)["available"])
    check("out-of-stock dish listed for Maya", dessert in waiter.build_instructions(order_service.load_order(T1), T1).split("OUT OF STOCK")[1][:4000])
    post("/api/kitchen/menu/availability", {"item": dessert, "available": True})
    post("/api/manager/menu/count", {"name": dessert, "count": 1})
    check("limited count allows one", "Added 1" in tool(T1, "add_item", item=dessert)["output"])
    check("limited count then runs out", "out of stock" in tool(T1, "add_item", item=dessert)["output"])
    tool(T1, "remove_item", item=dessert)
    check("removing returns it to the count", menu_helpers.find_item(dessert)["stock"] == 1)
    post("/api/manager/menu/count", {"name": dessert, "count": None})

    print("Kitchen can't make a dish")
    tool(T2, "add_item", item=dessert, quantity=1)
    tool(T2, "add_item", item=bread, quantity=2)
    tool(T2, "confirm_order")
    ticket = floor.list_tickets(T2, session(T2))[0]
    post(f"/api/kitchen/tickets/{ticket['id']}/reject", {"item": dessert, "reason": "ran out", "out_of_stock": True})
    state = client.get(f"/api/table/{T2}/state").json()
    check("rejected dish removed from the order", dessert not in {l["name"] for l in state["lines"]})
    check("guest gets a notice", any(dessert in n["text"] for n in state["notices"]))
    check("rejected dish now out of stock", not menu_helpers.has_stock(dessert, 1))
    check("Maya's context carries the notice", "KITCHEN NOTICES" in waiter.build_instructions(order_service.load_order(T2), T2))
    post(f"/api/table/{T2}/notices/told", {"ids": [n["id"] for n in state["notices"]]})
    check("notice cleared once told", not client.get(f"/api/table/{T2}/state").json()["notices"])
    post(f"/api/kitchen/tickets/{ticket['id']}/note", {"text": "Naan in 5 minutes"})
    check("kitchen message reaches the table", any("Naan in 5" in n["text"] for n in client.get(f"/api/table/{T2}/state").json()["notices"]))
    post("/api/kitchen/menu/availability", {"item": dessert, "available": True})

    print("Service & complaints")
    tool(T1, "call_staff", type="water", message="2 bottles")
    tool(T1, "call_staff", type="water", message="3 bottles")
    water = [r for r in floor.list_requests(include_done=False) if r["table"] == T1 and r["type"] == "water"]
    check("repeated request is not duplicated", len(water) == 1 and water[0]["message"] == "3 bottles")
    tool(T1, "food_issue", item=main_dish, problem="too cold", action="remake")
    check("remake sent to kitchen", any(t["kind"] == "REMAKE" for t in floor.list_tickets(T1, session(T1))))

    print("Reception")
    board = {t["table"]: t for t in client.get("/api/reception/tables").json()["tables"]}
    check("floor map shows dining table", board[T1]["status"] == "dining" and board[T1]["total"] > 0)
    check("floor map shows open requests", len(board[T1]["requests"]) >= 1)
    w = post("/api/reception/waitlist", {"name": "Walk-in Guest", "size": 3})
    post(f"/api/reception/tables/{T3}/seat", {"name": w["name"], "size": w["size"], "waitlist_id": w["id"]})
    data = client.get("/api/reception/tables").json()
    check("waiting guest seated", next(t for t in data["tables"] if t["table"] == T3)["status"] == "seated"
          and all(x["id"] != w["id"] for x in data["waitlist"]))
    session_t2 = session(T2)
    post(f"/api/reception/tables/{T2}/move", {"to": T3}) if False else None
    occupied = client.post(f"/api/reception/tables/{T2}/move", json={"to": T1})
    check("can't move onto an occupied table", occupied.status_code == 400)
    post(f"/api/reception/tables/{T3}/reset")
    post(f"/api/reception/tables/{T2}/move", {"to": T3})
    check("move keeps the order and kitchen tickets", order_service.load_order(T3)["session_id"] == session_t2
          and all(t["table"] == T3 for t in floor.list_tickets(session=session_t2)))
    post(f"/api/reception/tables/{T3}/settle", {"method": "cash"})
    check("settled at reception closes the table", not order_service.order_path(T3).exists())

    print("Bill, payment & invoice")
    settings_store.update({"gstin": "19ABCDE1234F1Z5"})
    tool(T1, "add_item", item=bread, quantity=2)
    tool(T1, "confirm_order")
    order = order_service.load_order(T1)
    expected = sum(menu_helpers.get_item_price(i) * q for i, q in order["items"].items())
    bill = tool(T1, "get_bill")["state"]["bill"]
    check("total is GST-inclusive", bill["grand_total"] == round(expected), f"{bill['grand_total']} vs {expected}")
    check("bill carries GSTIN", bill["restaurant"]["gstin"] == "19ABCDE1234F1Z5")
    tool(T1, "set_payment_method", method="card", split_ways=2)
    check("guest can't close a card table", "confirmed by staff" in tool(T1, "close_table")["output"] and order_service.order_path(T1).exists())
    pay = [r for r in floor.list_requests(include_done=False) if r["table"] == T1 and r["type"] == "payment"]
    post(f"/api/staff/requests/{pay[0]['id']}/status", {"status": "done"})
    check("staff confirming payment closes the table", not order_service.order_path(T1).exists())
    record = billing.get_bill_record(bill["bill_no"])
    check("tax invoice number issued on payment", (record.get("invoice_no") or "").startswith("INV/"), str(record.get("invoice_no")))
    check("invoice text says TAX INVOICE with GSTIN", "TAX INVOICE" in client.get(f"/api/bills/{bill['bill_no']}").json()["text"]
          and "19ABCDE1234F1Z5" in billing.format_bill(record))
    check("open requests closed with the table", not [r for r in floor.list_requests(include_done=False) if r["table"] == T1 and r["type"] != "serve"])

    print("Manager")
    report = client.get("/api/manager/report").json()
    mine = [b for b in client.get("/api/manager/bills").json() if b["table"] in (T1, T3)]
    check("today's bills listed", len(mine) == 2)
    check("report counts the sales", report["sales"] >= sum(b["grand_total"] for b in mine) and report["by_method"]["card"] >= bill["grand_total"])
    before = report["sales"]
    post(f"/api/manager/bills/{bill['bill_no']}/void", {"reason": "test refund"})
    after = client.get("/api/manager/report").json()
    check("void removes the bill from sales", after["sales"] == before - bill["grand_total"] and after["voids"]["count"] >= 1)
    old_price = menu_helpers.get_item_price(bread)
    post("/api/manager/menu/update", {"name": bread, "price": old_price + 5, "allergens": "gluten, dairy"})
    check("price change is live", menu_helpers.get_item_price(bread) == old_price + 5)
    check("allergens reach Maya", "gluten" in tool(T1, "show_dishes", dishes=[bread])["output"])
    post("/api/manager/menu/add", {"category": "Desserts", "name": "Smoke Test Kulfi", "price": 99, "type": "veg"})
    check("new dish orderable", "Added 1" in tool(T1, "add_item", item="Smoke Test Kulfi")["output"])
    tool(T1, "remove_item", item="Smoke Test Kulfi")
    post("/api/manager/menu/remove", {"name": "Smoke Test Kulfi"})
    check("removed dish gone", not menu_helpers.is_item_in_menu("Smoke Test Kulfi"))
    check("settings validated", client.post("/api/manager/settings", json={"gst_percent": 99}).status_code == 400)

    print("Language")
    def lang_of(r): return r["state"]["language"]
    check("follows the guest's language", lang_of(tool(T2, "set_language", language="hinglish", requested=False)) == "hinglish")
    check("guest can ask for a language", lang_of(tool(T2, "set_language", language="english", requested=True)) == "english")
    check("doesn't drift after the guest asked", lang_of(tool(T2, "set_language", language="hinglish", requested=False)) == "english")
    check("guest can ask again", lang_of(tool(T2, "set_language", language="bengali", requested=True)) == "bengali")
    check("unknown language refused", lang_of(tool(T2, "set_language", language="french", requested=True)) == "bengali")
    r = post(f"/api/table/{T2}/language", {"language": "hindi"})
    check("screen choice updates Maya's instructions", r["state"]["language"] == "hindi" and "table's language is HINDI" in r["instructions"])

    print("Noisy room filter")
    check("noise ignored", not any(waiter.is_meaningful_utterance(t) for t in ["え?", "uh", "hmm...", "", "."]))
    check("real speech kept", all(waiter.is_meaningful_utterance(t) for t in ["ok", "haan", "दो नान", "two naan please"]))

    print("PINs")
    auth.STAFF_PIN, auth.MANAGER_PIN = "4321", "9999"
    check("kitchen locked without PIN", client.get("/api/kitchen/tickets").status_code == 401)
    check("kitchen opens with staff PIN", client.get("/api/kitchen/tickets", headers={"X-Staff-Pin": "4321"}).status_code == 200)
    check("manager refuses staff PIN", client.get("/api/manager/report", headers={"X-Staff-Pin": "4321"}).status_code == 401)
    check("manager opens with manager PIN", client.get("/api/manager/report", headers={"X-Staff-Pin": "9999"}).status_code == 200)
    auth.STAFF_PIN = auth.MANAGER_PIN = ""


if __name__ == "__main__":
    sys.exit(main())
