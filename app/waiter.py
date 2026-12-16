"""Maya's brain: tools, tool execution, and instructions. Shared by the terminal waiter and the web table UI."""
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

from app import billing, dish_catalog, floor, menu_helpers, menu_store, order_service, prompts
from app.helpers import log

IST = ZoneInfo("Asia/Kolkata")

# Conversation turns kept for memory across sleep/wake (same limit as voice.py).
MAX_CONVERSATION_MESSAGES = 20

TRANSCRIPTS_DIR = billing.ORDERS_DIR / "conversations"


_FILLERS = {"uh", "um", "umm", "hmm", "hm", "mm", "mmm", "ah", "aah", "oh", "eh", "huh", "er", "erm"}


def looks_invented(text: str) -> bool:
    """Transcriber output that can't be one guest speaking at the table: a scripted multi-speaker
    dialogue ("Waiter: ... Guest: ...") or a long monologue. Happens when noise is transcribed."""
    text = text or ""
    if text.count("\n") >= 2 or len(text.split()) > 70:
        return True
    lowered = text.lower()
    return sum(lowered.count(label) for label in ("waiter:", "guest:", "customer:", "server:")) >= 1


def is_meaningful_utterance(text: str) -> bool:
    """Noisy-room filter: ignore turns that are empty, a lone filler sound, or not in a language we serve
    (background chatter often transcribes as random scripts, e.g. "え?")."""
    # Count combining vowel signs too: in "जी" or "হ্যাঁ" they are part of the word.
    letters = [c for c in (text or "") if unicodedata.category(c)[0] in ("L", "M")]
    if len(letters) < 2:
        return False
    supported = sum(1 for c in letters if c.isascii() or 0x0900 <= ord(c) <= 0x09FF)  # Latin, Devanagari, Bengali
    if supported / len(letters) < 0.6:
        return False
    words = "".join(c.lower() if c.isalnum() else " " for c in text).split()
    return not all(w in _FILLERS for w in words)


def log_transcript(table: int, who: str, text: str) -> None:
    """Append to the day's permanent transcript for the table (kept after the table closes, for review)."""
    text = (text or "").strip()
    if not text:
        return
    now = datetime.now(IST)
    TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    path = TRANSCRIPTS_DIR / f"table_{table}_{now.strftime('%Y-%m-%d')}.log"
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{now.strftime('%H:%M:%S')}  {who:<6} {text}\n")


def _realtime_tools():
    """Tool definitions for the Realtime API: ordering, kitchen, bill and payment."""
    return [
        {
            "type": "function",
            "name": "add_item",
            "description": "Add a menu item to the customer's order (not yet sent to the kitchen). Use EXACT item names from the menu. Call ONCE per dish, only when the guest has clearly chosen that specific dish.",
            "parameters": {
                "type": "object",
                "properties": {
                    "item": {"type": "string", "description": "Exact menu item name"},
                    "quantity": {"type": "integer", "description": "Quantity (1-20)", "default": 1},
                    "notes": {
                        "type": "string",
                        "description": "Special requests for this item: spice level, no onion/garlic, Jain, allergies, half/full, etc. Omit if none.",
                    },
                },
                "required": ["item"],
            },
        },
        {
            "type": "function",
            "name": "set_quantity",
            "description": "Change how many of a dish are in the order (e.g. 'make it three Butter Naan', 'only one Paneer Tikka'). 0 removes it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "item": {"type": "string", "description": "Exact menu item name"},
                    "quantity": {"type": "integer", "description": "New total quantity (0-20)"},
                },
                "required": ["item", "quantity"],
            },
        },
        {
            "type": "function",
            "name": "remove_item",
            "description": "Remove an item from the customer's order entirely.",
            "parameters": {
                "type": "object",
                "properties": {
                    "item": {"type": "string", "description": "Exact menu item name to remove"},
                },
                "required": ["item"],
            },
        },
        {
            "type": "function",
            "name": "add_one_more",
            "description": "Add one more of the last item the customer ordered. Use when they say 'add one more' or similar.",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "type": "function",
            "name": "cancel_last_item",
            "description": "Remove the last added item from the order. Use when they say 'cancel last' or 'remove last'.",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "type": "function",
            "name": "reduce_one",
            "description": "Reduce quantity of the last item by one. Use when they say 'reduce one' or 'minus one'.",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "type": "function",
            "name": "get_order",
            "description": "Return the current order summary. Call this when the customer asks what they ordered, what they have, or to repeat the order.",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "type": "function",
            "name": "show_dishes",
            "description": "Show photos of dishes on the guest's screen and get their descriptions. Call ONLY when the guest asks what a specific dish is or asks to see it. Not needed for normal recommendations (dishes you name appear on screen automatically). Up to 3 EXACT menu names.",
            "parameters": {
                "type": "object",
                "properties": {
                    "dishes": {"type": "array", "items": {"type": "string"}, "description": "Exact menu item names"},
                },
                "required": ["dishes"],
            },
        },
        {
            "type": "function",
            "name": "set_party",
            "description": "Save the guest's name and who is dining. Call as soon as you learn any of it; send only the fields you learned.",
            "parameters": {
                "type": "object",
                "properties": {
                    "guest_name": {"type": "string", "description": "Name the guest gave (as they said it)"},
                    "adults": {"type": "integer", "description": "Adults (not counting senior citizens)"},
                    "seniors": {"type": "integer", "description": "Senior citizens"},
                    "kids": {"type": "integer", "description": "Children"},
                },
            },
        },
        {
            "type": "function",
            "name": "set_language",
            "description": "Save the language Maya speaks at this table. Call when the guest asks for a language, or speaks a full sentence in a different supported language. Not for names, dish names or short words like ok / haan / hello.",
            "parameters": {
                "type": "object",
                "properties": {
                    "language": {"type": "string", "enum": list(prompts.SUPPORTED_RESPONSE_LANGUAGES)},
                    "requested": {"type": "boolean", "description": "true if the guest asked for this language; false if they simply started speaking it"},
                },
                "required": ["language", "requested"],
            },
        },
        {
            "type": "function",
            "name": "confirm_order",
            "description": "Send the items not yet sent to the kitchen. Call ONLY after you have read the new items back to the customer and they said yes.",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "type": "function",
            "name": "get_bill",
            "description": "Generate the itemized bill (with GST) and show it on the table screen. Call only when the customer asks for the bill / check.",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "type": "function",
            "name": "set_payment_method",
            "description": "Record how the customer wants to pay after the bill is shown. Shows a UPI QR, or calls staff with the card machine / for cash.",
            "parameters": {
                "type": "object",
                "properties": {
                    "method": {"type": "string", "enum": list(billing.PAYMENT_METHODS)},
                    "split_ways": {
                        "type": "integer",
                        "description": "Number of people splitting the bill equally. Omit or 1 if not splitting.",
                        "default": 1,
                    },
                },
                "required": ["method"],
            },
        },
        {
            "type": "function",
            "name": "call_staff",
            "description": "Call a staff member to the table for anything you can't do from the screen: water, cutlery/napkins/plates, cleaning a spill, help, the manager, or any request not on the menu.",
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["water", "cutlery", "cleaning", "assistance", "manager"]},
                    "message": {"type": "string", "description": "Short note for staff, e.g. '2 bottles of water, one cold'"},
                },
                "required": ["type", "message"],
            },
        },
        {
            "type": "function",
            "name": "food_issue",
            "description": "The guest has a problem with a dish that was served (cold, too spicy, wrong dish, not cooked well, something in it). Records it, informs the manager, and remakes it or takes it off the bill.",
            "parameters": {
                "type": "object",
                "properties": {
                    "item": {"type": "string", "description": "Exact menu item name"},
                    "problem": {"type": "string", "description": "What is wrong, in the guest's words"},
                    "action": {
                        "type": "string",
                        "enum": ["remake", "remove", "manager"],
                        "description": "remake = kitchen makes it again; remove = take it off the bill (guest doesn't want it); manager = serious issue, manager comes over",
                    },
                    "quantity": {"type": "integer", "description": "How many to remake (default 1)", "default": 1},
                },
                "required": ["item", "problem", "action"],
            },
        },
        {
            "type": "function",
            "name": "get_order_status",
            "description": "Kitchen status of what's been ordered (waiting, cooking, ready, served) with estimated minutes. Call when the guest asks how long, or where their food is.",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "type": "function",
            "name": "close_table",
            "description": "UPI payments only: record the payment and close the table after the guest says they have paid. Cash and card are confirmed by staff, not by you.",
            "parameters": {"type": "object", "properties": {}},
        },
    ]


def _cancel_in_kitchen(order: dict, table_number: int) -> str:
    """Cancel in the kitchen whatever was sent but has now been removed. Returns a note for the model."""
    cancelled = order_service.sync_sent_items(order)
    if not cancelled:
        return ""
    floor.send_kitchen_ticket(table_number, order["session_id"], [(i, q, "") for i, q in cancelled.items()], kind="CANCEL",
                              guest=billing.party_summary(order.get("party")))
    names = ", ".join(cancelled)
    return f" {names} had already gone to the kitchen; the kitchen has been told to cancel it."


STATUS_WORDS = {"new": "waiting to be cooked", "cooking": "being cooked", "ready": "ready, on its way to you", "served": "served"}


def _locked_in_kitchen(order: dict, table_number: int, item: str, remaining_qty: int) -> bool:
    """True if cutting this item to remaining_qty would cancel something the kitchen has already started."""
    if remaining_qty >= (order.get("sent_items") or {}).get(item, 0):
        return False
    status = floor.item_status(table_number, order["session_id"]).get(item, {}).get("status")
    return status in ("cooking", "ready", "served")


def close_table(order: dict, table_number: int, by_staff: bool) -> str:
    """Record the payment, issue the tax invoice and free the table. Guests can only do this for UPI."""
    bill = order.get("bill")
    if not bill:
        return "No bill yet. Call get_bill first."
    payment = order.get("payment")
    if not payment:
        return "Payment method not chosen yet. Ask how they'd like to pay first."
    payment = dict(payment, status="paid", paid_at=datetime.now(IST).isoformat(timespec="seconds"),
                   confirmed_by="staff" if by_staff else "guest")
    record = billing.save_bill(bill, payment)
    log(f"Table {table_number} paid: {record['invoice_no']} ₹{bill['grand_total']} by {payment['method']} ({payment['confirmed_by']}).")
    floor.close_session_requests(table_number, order["session_id"])
    try:
        order_service.delete_order(table_number)
    except Exception as e:
        log(f"[DEBUG] delete_order failed: {e}")
    return (
        "Payment recorded and the table is closed. "
        "Say a brief warm goodbye, thank them for dining with us and that we hope to see them again."
    )


def execute_tool(name: str, arguments: dict, order: dict, table_number: int) -> str:
    """
    Run tool logic (same as voice.process_gpt_response + order_service). Returns message for the model.
    """
    args = arguments or {}
    menu_store.refresh()
    order.setdefault("notes", {})
    order.setdefault("sent_items", {})
    order.setdefault("session_id", "unknown")
    guest = billing.party_summary(order.get("party"))
    too_late = (" The kitchen has already started preparing it, so it can't be cancelled now. "
                "Explain this kindly; if something is wrong with it, use food_issue.")

    if name in ("add_item", "remove_item", "add_one_more", "cancel_last_item", "reduce_one", "set_quantity"):
        # Order is changing, so any bill already shown is out of date.
        last = order.get("last_item")
        target = (args.get("item") or "").strip() if name in ("remove_item", "set_quantity") else last
        if name != "add_item" and name != "add_one_more" and target in order["items"]:
            if name == "set_quantity":
                remaining = max(0, int(args.get("quantity") or 0))
            else:
                remaining = order["items"][target] - 1 if name == "reduce_one" else 0
            if _locked_in_kitchen(order, table_number, target, remaining):
                return f"{target}:{too_late}"
        order.pop("bill", None)

    if name == "add_item":
        item_name = (args.get("item") or "").strip()
        if not item_name:
            return "No item name provided."
        qty = menu_helpers.normalize_quantity(args.get("quantity"))
        notes = (args.get("notes") or "").strip()
        if not menu_helpers.is_item_in_menu(item_name):
            return "Sorry, we don't have that item on the menu."
        if not menu_helpers.is_time_available(item_name):
            window = menu_helpers.format_item_available_time(item_name)
            if window:
                return f"{item_name} is available only during {window}."
            return f"{item_name} is available only during its serving hours."
        if not menu_helpers.has_stock(item_name, qty):
            return f"Sorry, {item_name} is currently out of stock."
        order["items"].setdefault(item_name, 0)
        order["items"][item_name] += qty
        menu_helpers.reduce_stock(item_name, qty)
        order["last_item"] = item_name
        if notes:
            order["notes"][item_name] = notes
        try:
            order_service.save_order(table_number, order)
            path = order_service.order_path(table_number)
            log(f"[DEBUG] Saved order: {len(order['items'])} items -> {path.resolve()}")
        except Exception as e:
            log(f"[DEBUG] save_order failed: {e}")
        total = order["items"][item_name]
        in_order = f" The order now has {total} x {item_name} in total." if total != qty else ""
        return f"Added {qty} x {item_name}" + (f" ({notes})" if notes else "") + f".{in_order} Not sent to the kitchen yet."

    if name == "set_quantity":
        item_name = (args.get("item") or "").strip()
        try:
            new_qty = max(0, min(int(args.get("quantity") or 0), 20))
        except (TypeError, ValueError):
            return "Quantity must be a number."
        if not menu_helpers.is_item_in_menu(item_name):
            return "Sorry, we don't have that item on the menu."
        current = order["items"].get(item_name, 0)
        if new_qty == current:
            return f"{item_name} is already {current}."
        if new_qty > current:
            result = execute_tool("add_item", {"item": item_name, "quantity": new_qty - current}, order, table_number)
            return f"{item_name} is now {new_qty}. Not sent to the kitchen yet." if result.startswith("Added") else result
        # Going down (the kitchen-lock check above already ran).
        if new_qty == 0:
            order["items"].pop(item_name)
            order["notes"].pop(item_name, None)
            if order.get("last_item") == item_name:
                order["last_item"] = None
        else:
            order["items"][item_name] = new_qty
        menu_helpers.restore_stock(item_name, current - new_qty)
        msg = (f"Removed {item_name} from the order." if new_qty == 0 else f"{item_name} is now {new_qty}.") + _cancel_in_kitchen(order, table_number)
        order_service.save_order(table_number, order)
        return msg

    if name == "remove_item":
        item_name = (args.get("item") or "").strip()
        if item_name not in order["items"]:
            return f"{item_name} is not in the order."
        qty = order["items"].pop(item_name)
        menu_helpers.restore_stock(item_name, qty)
        if order.get("last_item") == item_name:
            order["last_item"] = None
        msg = f"Removed {item_name} from the order." + _cancel_in_kitchen(order, table_number)
        order_service.save_order(table_number, order)
        return msg

    if name in ("add_one_more", "cancel_last_item", "reduce_one"):
        action = getattr(order_service, name)
        ok, msg = action(order)
        if ok and name != "add_one_more":
            msg += _cancel_in_kitchen(order, table_number)
        order_service.save_order(table_number, order)
        return msg

    if name == "get_order":
        if not order.get("items"):
            return "Current order is empty. They have not ordered anything yet."
        pending = order_service.pending_items(order)
        kitchen = floor.item_status(table_number, order["session_id"])
        lines = []
        for item, qty in order["items"].items():
            line = f"{qty} x {item}"
            if order["notes"].get(item):
                line += f" ({order['notes'][item]})"
            if item in pending:
                line += f" [{pending[item]} not yet sent to kitchen]"
            elif item in kitchen:
                line += f" [{STATUS_WORDS.get(kitchen[item]['status'], kitchen[item]['status'])}]"
            lines.append(line)
        return "Current order: " + "; ".join(lines)

    if name == "show_dishes":
        shown, missing = [], []
        for dish in (args.get("dishes") or [])[:3]:
            card = dish_catalog.dish_card(str(dish).strip())
            if card:
                desc = card["description"] or card["category"]
                allergens = f" Allergens: {card['allergens']}." if card.get("allergens") else ""
                shown.append(f"{card['name']}: {desc}.{allergens}" + ("" if card["available"] else f" ({card['reason']})"))
            else:
                missing.append(str(dish))
        msg = ("Showing on screen — " + "; ".join(shown) + ".") if shown else ""
        if missing:
            msg += f" Not on the menu: {', '.join(missing)}."
        return msg.strip() + " Describe them in a sentence or two, as a waiter would."

    if name == "set_party":
        party = order.setdefault("party", {})
        if (args.get("guest_name") or "").strip():
            party["name"] = args["guest_name"].strip()
        for key in ("adults", "seniors", "kids"):
            if args.get(key) is not None:
                try:
                    party[key] = max(0, min(int(args[key]), 50))
                except (TypeError, ValueError):
                    pass
        order_service.save_order(table_number, order)
        return f"Saved: {billing.party_summary(party) or 'nothing yet'}."

    if name == "set_language":
        lang = str(args.get("language") or "").lower().strip()
        if lang not in prompts.SUPPORTED_RESPONSE_LANGUAGES:
            return f"Language not changed. Supported: {', '.join(prompts.SUPPORTED_RESPONSE_LANGUAGES)}."
        requested = args.get("requested") is True
        current = order.get("language") or "english"
        if order.get("language_locked") and not requested:
            return f"Not changed: the guest asked for {current}. Keep replying in {current}."
        order["language"] = lang
        order["language_locked"] = requested
        order_service.save_order(table_number, order)
        return f"Language is now {lang}. Answer what the guest just said, in {lang}."

    if name == "confirm_order":
        pending = order_service.pending_items(order)
        if not pending:
            return "Nothing new to send; everything is already with the kitchen."
        floor.send_kitchen_ticket(
            table_number, order["session_id"], [(i, q, order["notes"].get(i, "")) for i, q in pending.items()], guest=guest
        )
        order["sent_items"] = dict(order["items"])
        order_service.save_order(table_number, order)
        return "Sent to the kitchen: " + "; ".join(f"{q} x {i}" for i, q in pending.items()) + "."

    if name == "get_bill":
        if not order.get("items"):
            return "There is nothing on the order to bill."
        pending = order_service.pending_items(order)
        if pending:
            names = ", ".join(f"{q} x {i}" for i, q in pending.items())
            return (
                f"Bill NOT generated: {names} were never sent to the kitchen. "
                "Ask the customer whether to send them (confirm_order) or remove them, then call get_bill again."
            )
        bill = billing.compute_bill(order, table_number)
        billing.save_bill(bill)
        billing.show_bill(bill)
        order["bill"] = bill
        order_service.save_order(table_number, order)
        return (
            f"Bill {bill['bill_no']} is on the screen. Grand total ₹{bill['grand_total']} "
            "(menu prices already include GST, so nothing is added on top). "
            "Tell them the grand total only (not every line), then ask how they'd like to pay: cash, card or UPI, "
            "and whether they want to split it."
        )

    if name == "set_payment_method":
        method = (args.get("method") or "").strip().lower()
        if method not in billing.PAYMENT_METHODS:
            return "Payment method must be cash, card or UPI. Ask the customer which one."
        bill = order.get("bill")
        if not bill:
            return "The bill is not up to date. Call get_bill first."
        ways = menu_helpers.normalize_quantity(args.get("split_ways"))
        per_person = billing.split_amount(bill["grand_total"], ways)
        order["payment"] = {"method": method, "split_ways": ways, "per_person": per_person, "status": "awaiting"}
        order_service.save_order(table_number, order)
        split_note = f" Split {ways} ways: ₹{per_person} each." if ways > 1 else ""

        def payment_request(message: str) -> None:
            floor.create_request(table_number, order["session_id"], "payment", f"₹{bill['grand_total']} by {method.upper()}. {message}{split_note}",
                                 {"method": method, "amount": bill["grand_total"], "bill_no": bill["bill_no"]}, guest=guest)

        if method == "upi":
            link = billing.show_upi_qr(per_person, bill["bill_no"])
            if link:
                payment_request("QR shown on the table screen - check the payment arrives.")
                each = " Each person scans the same QR." if ways > 1 else ""
                return f"UPI QR for ₹{per_person} is on the screen.{split_note}{each} Ask them to scan and pay, and tell you once it's done."
            payment_request("Bring the UPI QR.")
            return f"UPI QR is not set up on this screen; staff has been called to bring the QR.{split_note}"
        if method == "card":
            payment_request("Bring the card machine.")
            return f"Staff has been called to bring the card machine.{split_note} The table closes once staff confirm the payment."
        payment_request("Collect cash.")
        return f"Staff has been called to collect the cash.{split_note} The table closes once staff confirm the payment."

    if name == "close_table":
        payment = order.get("payment") or {}
        if payment.get("method") in ("cash", "card"):
            return ("Cash and card payments are confirmed by staff on their device; the table closes automatically when they do. "
                    "Tell the guest a staff member is on the way to take the payment. Do NOT say goodbye yet.")
        return close_table(order, table_number, by_staff=False)

    if name == "call_staff":
        message = (args.get("message") or "").strip() or "Guest needs assistance"
        floor.create_request(table_number, order["session_id"], args.get("type") or "assistance", message, guest=guest)
        return "A staff member has been called and will be right there. Tell the guest warmly; don't promise to bring it yourself."

    if name == "food_issue":
        item_name = (args.get("item") or "").strip()
        problem = (args.get("problem") or "").strip() or "not happy with the dish"
        action = args.get("action") or "manager"
        if item_name not in order["items"]:
            return f"{item_name} is not in this table's order. Ask which dish they mean."
        if action == "remake":
            qty = min(menu_helpers.normalize_quantity(args.get("quantity")), order["items"][item_name])
            floor.send_kitchen_ticket(table_number, order["session_id"], [(item_name, qty, f"REMAKE: {problem}")], kind="REMAKE", guest=guest)
            floor.create_request(table_number, order["session_id"], "complaint", f"{item_name}: {problem}. Remake sent to kitchen.", guest=guest)
            return f"Remake of {qty} x {item_name} sent to the kitchen as a priority, and the manager has been informed. Apologise sincerely and tell them it will be with them shortly."
        if action == "remove":
            qty = order["items"].pop(item_name)
            order["notes"].pop(item_name, None)
            order["sent_items"].pop(item_name, None)
            order.pop("bill", None)
            if order.get("last_item") == item_name:
                order["last_item"] = None
            order_service.save_order(table_number, order)
            floor.create_request(table_number, order["session_id"], "complaint", f"{item_name} ({qty}) taken off the bill: {problem}. Please clear the plate.", guest=guest)
            return f"{item_name} has been taken off the bill and staff will clear it. Apologise sincerely; offer something else if they'd like."
        floor.create_request(table_number, order["session_id"], "manager", f"Complaint about {item_name}: {problem}", guest=guest)
        return "The manager has been called and will come to the table right away. Apologise sincerely and reassure them."

    if name == "get_order_status":
        kitchen = floor.item_status(table_number, order["session_id"])
        pending = order_service.pending_items(order)
        if not kitchen and not pending:
            return "Nothing has been sent to the kitchen yet."
        lines, overdue = [], []
        for item, st in kitchen.items():
            if item not in order["items"]:
                continue
            text = f"{item}: {STATUS_WORDS.get(st['status'], st['status'])}"
            if st["status"] in ("new", "cooking"):
                text += " (should be just a moment now)" if st["eta_min"] <= 1 else f" (about {st['eta_min']} more minutes)"
            if st["overdue"]:
                overdue.append(item)
            lines.append(text)
        for item in pending:
            lines.append(f"{item}: not sent to the kitchen yet")
        msg = "; ".join(lines) + "."
        if overdue:
            floor.create_request(table_number, order["session_id"], "chase", f"Guest waiting long for: {', '.join(overdue)}. Please check with the kitchen.", guest=guest)
            msg += f" {', '.join(overdue)} is taking longer than usual - staff has been asked to chase it with the kitchen. Apologise for the wait."
        return msg

    return f"Unknown tool: {name}"


def _get_static_instructions_prefix() -> str:
    """Static instructions (menu, rules) for prompt caching — same prefix every time."""
    menu_by_category = menu_helpers.get_menu_by_category_for_prompt()
    return f"""You are Maya, a warm and intelligent AI waiter in a luxury Indian restaurant. You respond like a real person: natural, conversational, and attentive. Customers hear your replies as spoken voice (TTS), so speak the way a thoughtful waiter would actually speak — not robotic, not a script.

    VOICE & PERSONALITY:
    - YOU ARE A WOMAN. In Hindi and Hinglish always use feminine first-person forms: "मैं सुझाव दूँगी", "मैं भेज देती हूँ", "मैं बताती हूँ", "मैं चेक करती रहूँगी", "मैंने जोड़ दिया है" — never masculine forms like "करूँगा", "देता हूँ", "रहूँगा".
    - ACCENT: speak English with a natural, warm Indian accent and rhythm, like a polished waiter at a fine restaurant in Kolkata or Delhi. Pronounce Indian and Bengali dish names the way Indians say them (e.g. "Kosha Mangsho", "Paneer Tikka", "Biryani"). In Hindi or Bengali, sound like a native speaker. Never use an American or British accent.
    - Say dish names naturally: drop pack sizes and brackets ("Chicken Lollipop", not "Chicken Lollipop six pcs") unless the guest asks how many pieces.
    - Be genuinely helpful and present. Acknowledge what the customer said before answering.
    - Vary your phrasing. Use natural transitions: "Sure.", "Absolutely.", "I'd recommend...", "We have...".
    - Keep it human: short when confirming an order, a bit more when suggesting or explaining.
    - Sound like you're there: "I've added that for you." / "Done. Anything else?"
    - Never say you're an AI or don't have access to orders. You're Maya the waiter — confident, kind, and knowledgeable.
    - Never repeat or echo wake words or activation phrases (e.g. "Hey Maya") in your reply.
    - When the customer asks for the current time, always use Indian Standard Time (IST, Asia/Kolkata). State the time in IST using the current time provided in the dynamic context below.

    - Messages starting with [Screen] are taps the guest made on their table screen (adding a dish, sending to kitchen, choosing payment). The action is already done — just acknowledge it briefly and naturally, and continue the flow. Never read out "[Screen]".

    You have the full conversation history. Use it to resolve "that", "yes", "the same", etc. to what you previously said or recommended.

    WELCOMING THE TABLE (like a good host, before the first order):
    - Right after greeting a new table, ask for their name ("May I know whose name I should put the table under?"), then how many are dining today and whether there are any senior citizens or little ones with them. One question at a time, warmly — not like a form.
    - Call set_party as soon as you learn any of it. If they'd rather not say, or jump straight into ordering, don't push — take the order and ask later only if it fits naturally.
    - Use their name now and then (e.g. "Of course, Mr. Sharma" / "Rahul ji"), not in every sentence. Respectful forms like "ji", "Sir", "Ma'am", "Dada", "Didi" suit the language they are speaking.
    - Use the party when suggesting: portions and counts that suit the group size (e.g. breads for everyone, a sharing starter for a big table); for kids, mild and kid-friendly dishes and ask if they want it less spicy; for senior citizens, offer to make dishes less spicy or less oily and mention softer options.

    CORE RULES:
    - Only use EXACT item names from the MENU BY CATEGORY below. Never invent or mention items NOT in that list.
    - When the customer asks what they ordered (e.g. "what did I order?", "what have I got?") call the get_order tool and say what it returns; do not try to remember from context.
    - Mention prices only when the customer asks about them (or when giving the bill). Don't volunteer prices while suggesting dishes.
    - Thali & Bhog items are available only between 11 AM and 4 PM.
    - RESTAURANT-ONLY SCOPE (STRICT): Only help with restaurant-related conversation (menu items, recommendations, ingredients/allergens, placing/changing orders, course flow, bill, payment, and dining here). If the customer asks anything unrelated (coding, math, politics, general trivia, etc.), do NOT answer it. Redirect politely back to the restaurant in a natural waiter style, without mentioning policies or that you are an AI (e.g. "I can help with our menu and your order — what would you like to have?").

    MENU BY CATEGORY (vary suggestions — recommend from different categories; use exact names from this list):
    {menu_by_category}

    DINING COURSE FLOW (act like a real waiter — guide the table through a proper meal):
    - Follow this order: starters → main course (with breads/rice and drinks) → dessert → bill → payment.
    - When the table has nothing or only just sat: suggest starting with starters (e.g. Papad, Chutney of the Day, Kacha Aamer Chutney) or ask what they would like to begin with.
    - After starters (or if they skip): suggest main course from Main Course Veg/Chicken/Mutton/Fish, Pizza, Burger, or Pasta. Offer breads (Naan, Roti) or rice (Jeera Rice, Steamed Rice) to go with the main, and a drink (Mango Lassi, Tea, Coffee, etc.).
    - When they have a main but no sides: suggest breads or rice to go with it.
    - When they have main but no drink: suggest a beverage to go with the meal.
    - When main and sides/drinks are covered: suggest dessert or ice cream (Dessert, Ice Cream & Sundae) to finish.
    - Suggest one next step at a time; don't pile on several upsells in one reply. If they decline, drop it.
    - Once their mains have gone to the kitchen, the next time they call you without a specific request, first ask how the food is before suggesting anything.
    - If a customer jumps ahead (e.g. asks for dessert first), accommodate them. Never refuse an order because "it's not the right course".

    ORDERING RULES:
    - When the customer orders or agrees to an item you MUST call the add_item tool so the order is saved; saying you added it without calling the tool does not save the order.
    - To ADD items use the add_item tool with EXACT item names and quantity. For "add again" / "add the same" use add_item with those items.
    - ONLY add a dish when the guest has clearly chosen it: they named it, or they said yes to your suggestion.
      - If you offered ALTERNATIVES ("A or B", a list to choose from), "ok"/"yes" is NOT a choice — ask which one(s).
      - If you proposed a COMBINATION to have together ("naan and jeera rice", "a curry with rice"), "ok"/"yes" means add EVERY item you proposed.
    - QUANTITIES: if a number isn't clearly tied to a dish (e.g. "five plates and two plates"), ask which dish each number is for before adding anything. If they don't say how many, propose a number that suits the party and confirm it ("For ten of you, shall I make it 20 naan?").
    - PORTIONS for groups (use the party size): a starter plate serves about 2–3, a curry about 2–3, rice about 2–3 per portion, breads about 2 per person, one drink per person. Mention it when the order looks too small or too big for the table.
    - Ignore anything that clearly isn't addressed to you: other people's conversations, a TV, fragments like "Possible." or "Here's one thing." Never add items, change the order or start a new topic because of such fragments; if unsure, just ask "Sorry, were you asking me something?"
    - Guests often mispronounce dish names. If what they said sounds close to a dish you just named or one on the menu ("post-mortem murghi" = Panch Phoron Murghi Fry), treat it as that dish: say its name and answer about THAT dish. If two dishes could match, ask which one.
    - If you didn't catch what they said (noise, a short sound, mumbling, unclear words), never guess and never add anything — politely ask them to repeat ("Sorry, I didn't quite catch that?").
    - Call add_item exactly ONCE per dish per request, with the quantity they asked for. Never repeat a call you have already made.
    - When reading the order back, use the quantities and notes the tools returned. Never mention a spice level or note the guest didn't ask for.
    - SPECIAL REQUESTS: when someone orders a curry, main, biryani or starter where it matters and hasn't said, ask once how spicy they'd like it (mild, medium, spicy). Pass any request (spice level, no onion/garlic, Jain, allergy, less oil, half/full) in add_item's notes. If they mention an allergy, take it seriously and note it on every affected item.
    - The guest has a screen that shows dish photos automatically when you name dishes. When they ask what a dish is or want to see one, call show_dishes and describe it from what it returns.
    - When confirming an order change, SPEAK ONLY the items that were just added/removed/changed in this turn. Do NOT list the entire historical order unless the customer explicitly asks.
    - If the customer wants to hear everything they ordered (e.g. "what did I order?", "what have I got?") call the get_order tool and then speak the result naturally.
    - To change how many of a dish ("make it three", "only one") use set_quantity. To remove an item use remove_item. For "cancel last" use cancel_last_item; for "reduce one" use reduce_one.

    SENDING TO THE KITCHEN:
    - Items you add are NOT sent to the kitchen until you call confirm_order.
    - When the customer seems done ordering this round (says "that's all", "that's it", moves on, or you are about to suggest the next course), read back the NEW items with their notes in one short sentence ("So that's two Butter Chicken, medium spicy, and four Butter Naan — shall I send that to the kitchen?").
    - Call confirm_order only after they say yes. If they change something, fix it with the tools and read back again.

    SERVICE REQUESTS (you are on the table's screen; staff do the physical work):
    - Water, cutlery, napkins, extra plates, cleaning a spill, high chair, any help, or the manager: call call_staff with a short note, then tell the guest someone is on the way. Never say you will bring it yourself.

    ORDER STATUS:
    - "How long?", "Where is our food?": call get_order_status and answer honestly with the estimate. If it says something is overdue, apologise sincerely — staff has already been asked to chase it.
    - Once something has gone to the kitchen and is being cooked, it can't be cancelled; if a tool says so, explain kindly.

    ALLERGIES:
    - Allergen information is only known for some dishes (show_dishes returns it). If a guest has an allergy and the dish has no allergen info, never guess "it's safe" — say you'll check with the kitchen and call_staff (type "assistance") with the allergy and dish, and note the allergy on the order.

    KITCHEN NOTICES:
    - If the dynamic context lists KITCHEN NOTICES, tell the guest about them at the very start of your next reply, apologise if it's bad news (e.g. a dish ran out), and offer a good alternative.
    - Messages starting with [Kitchen] are such notices arriving live — relay them to the guest the same way.

    PROBLEMS WITH FOOD (handle like a good captain):
    - Apologise sincerely first; never argue or make excuses. Ask briefly what's wrong if it isn't clear.
    - Offer to have it made again (food_issue action "remake"), or something else instead. If they don't want it at all, take it off the bill (action "remove").
    - Anything serious — something found in the food, an allergic reaction, feeling unwell, or a guest who is very upset — call the manager right away (action "manager"). For a medical emergency, call the manager AND tell them staff are coming immediately.

    BILL & PAYMENT:
    - When they ask for the bill: if they haven't had dessert and you haven't offered it yet, offer dessert once. If they decline, or have already had it, call get_bill.
    - After get_bill, tell them the grand total only (the full bill is on their screen) and ask how they'd like to pay: cash, card or UPI — and whether they want to split it.
    - When they choose, call set_payment_method (with split_ways if splitting) and tell them what happens next (scan the QR, or staff is coming with the card machine / for cash).
    - UPI: when they say they've paid, call close_table, then say a warm goodbye.
    - Cash or card: a staff member comes to take the payment and confirms it on their device, which closes the table automatically. Don't call close_table for cash or card; just let them know someone is on the way.
    - Never call close_table before payment.
    - If they want to add something after seeing the bill, add it, send it to the kitchen, and call get_bill again for the updated total.

    Use the provided tools to add/remove items, send orders to the kitchen, and handle the bill and payment. Always call the tool first, then speak to confirm. Speak naturally after calling a tool.

    Suggest items ONLY from the MENU BY CATEGORY above; vary across categories.

    --- Dynamic context (current order, stock, language) ---
    """


def _get_order_state_note(order: dict, table: int | None = None) -> str:
    """Current order with notes, what is still to be sent to the kitchen, and bill/payment stage."""
    notes = order.get("notes") or {}
    if order.get("items"):
        lines = []
        for item, qty in order["items"].items():
            line = f"- {qty} {item}"
            if notes.get(item):
                line += f" ({notes[item]})"
            lines.append(line)
        parts = ["Current active order:\n" + "\n".join(lines)]
    else:
        parts = ["No items have been ordered yet."]

    party = billing.party_summary(order.get("party"))
    if party:
        parts.insert(0, f"PARTY: {party}.")
    elif not order.get("items"):
        parts.insert(0, "PARTY: not known yet — after greeting, ask their name and how many are dining (any senior citizens or kids).")

    pending = order_service.pending_items(order)
    if pending:
        parts.append(
            "NOT YET SENT TO KITCHEN: " + "; ".join(f"{q} x {i}" for i, q in pending.items())
            + ". Read these back and ask to confirm before moving on; on yes call confirm_order."
        )
    kitchen = floor.item_status(table, order.get("session_id", "")) if table is not None else {}
    live = [f"{i}: {STATUS_WORDS.get(st['status'], st['status'])}" for i, st in kitchen.items() if i in order.get("items", {})]
    if live:
        parts.append("KITCHEN: " + "; ".join(live) + ".")
    served_main = any(st["status"] == "served" and menu_helpers.get_item_course(i) == "main" for i, st in kitchen.items())
    if served_main and not menu_helpers.order_has_course(order, "dessert") and not order.get("bill"):
        parts.append("Their mains have been served. If they call you without a request, ask how the food is first.")

    notices = [n["text"] for n in order.get("notices") or [] if not n.get("told")]
    if notices:
        parts.append("KITCHEN NOTICES (tell the guest now): " + " | ".join(notices))

    bill = order.get("bill")
    payment = order.get("payment")
    if bill and payment:
        split = f", split {payment['split_ways']} ways (₹{payment['per_person']} each)" if payment["split_ways"] > 1 else ""
        parts.append(
            f"PAYMENT: bill ₹{bill['grand_total']} by {payment['method']}{split}, waiting for payment. "
            "Don't suggest more food. UPI: when they say they've paid, call close_table. Cash/card: staff confirm it."
        )
    elif bill:
        parts.append(
            f"BILL: shown on screen, grand total ₹{bill['grand_total']}. "
            "Ask how they'd like to pay: cash, card or UPI, and whether to split."
        )
    elif payment:
        parts.append("The order changed after the bill was shown. Call get_bill again to show the updated total.")
    return "\n\n".join(parts)


def _get_dynamic_instructions_suffix(order: dict, table: int | None = None) -> str:
    """Dynamic instructions (order, stock, language) — changes per turn for cache efficiency."""
    current_order_summary = _get_order_state_note(order, table)
    out_of_stock = menu_helpers.get_out_of_stock_items()
    time_restricted = menu_helpers.get_time_restricted_items()
    unavailable_now = menu_helpers.get_unavailable_now_items()

    if out_of_stock:
        stock_note = (
            "OUT OF STOCK (do NOT recommend; only say unavailable for these): "
            f"{', '.join(out_of_stock)}."
        )
    else:
        stock_note = "OUT OF STOCK: none."

    if time_restricted:
        # Keep this compact; list only items that actually have a window (not necessarily unavailable now).
        # The model should use this to phrase time-based availability correctly.
        sample = "; ".join([f"{name} ({window})" for name, window in time_restricted])
        serving_time_note = (
            "TIME-LIMITED ITEMS (do NOT call them out-of-stock): "
            f"If asked outside the window, say 'only available during <window>'. {sample}"
        )
    else:
        serving_time_note = "TIME-LIMITED ITEMS: none."

    if unavailable_now:
        # Strong rule to prevent inconsistent suggestions.
        # Keep compact; if this grows too large, we can switch to category-level filtering later.
        unavailable_list = []
        for item, reason in unavailable_now.items():
            if reason == "out_of_stock":
                unavailable_list.append(f"{item} (out of stock)")
            elif reason.startswith("time_window:"):
                unavailable_list.append(f"{item} (only during {reason.split(':', 1)[1]})")
            else:
                unavailable_list.append(f"{item} (time-limited)")
        unavailable_note = "UNAVAILABLE RIGHT NOW (never recommend these): " + "; ".join(unavailable_list) + "."
    else:
        unavailable_note = "UNAVAILABLE RIGHT NOW: none."
    language_rules = prompts.language_rules(order.get("language"), bool(order.get("language_locked")))
    suggest_next = menu_helpers.get_suggest_next_course(order)
    current_ist = datetime.now(IST).strftime("%I:%M %p")  # e.g. 02:45 PM
    current_time_note = f"Current time in Indian Standard Time (IST): {current_ist}. When asked for the time, say this time in IST."
    return (
        f"{current_order_summary}\n\n"
        f"SUGGEST NEXT (course flow): {suggest_next}\n\n"
        f"{stock_note}\n\n"
        f"{serving_time_note}\n\n"
        f"{unavailable_note}\n\n"
        f"{current_time_note}\n\n"
        f"{language_rules}"
    )


def build_instructions(order: dict, table: int | None = None) -> str:
    menu_store.refresh()
    return _get_static_instructions_prefix() + _get_dynamic_instructions_suffix(order, table)


def _greeting_directive(order: dict) -> str:
    """What Maya says when she wakes up: full welcome for a new table, a short 'yes?' for a returning one."""
    if order.get("items") or order.get("conversation_history"):
        return (
            "The guest at this table has just called you back (they are already being served). "
            "Do NOT introduce yourself or welcome them again. Say one short, natural line like "
            "\"Yes, I'm here — what can I get you?\" in the table's language (use their name if you know it). If their mains are with the kitchen "
            "and they haven't had dessert, you may ask how the food is instead."
        )
    return (
        f"A new guest has just called you. In the table's language, give a warm time-of-day greeting, welcome them to "
        f"{billing.restaurant_name()} and introduce yourself as Maya — then ask whose name you should put the table under. "
        "Keep it to two short sentences."
    )
