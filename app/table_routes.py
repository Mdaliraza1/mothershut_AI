"""Table screen (browser talks to Maya over WebRTC), kitchen display and floor-staff screen routes.

The browser streams voice straight to the OpenAI Realtime API using a short-lived key minted here,
and forwards every tool call back to /api/table/{table}/tool, so the order, kitchen and bill logic
stays on the server (same code as the terminal waiter).
"""
import json
import os

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app import billing, dish_catalog, events, floor, menu_store, order_service, prompts, settings_store, tables, waiter
from app.auth import require_staff
from app.config import BASE_DIR, OPENAI_API_KEY
from app.helpers import log
from app.limiter import limiter

router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

REALTIME_MODEL = "gpt-realtime"
# Realtime voice (marin, cedar, coral, sage, shimmer, alloy, ...). The Indian accent comes from the instructions.
REALTIME_VOICE = os.getenv("MAYA_VOICE", "marin").strip()


class ToolCall(BaseModel):
    name: str
    arguments: dict = {}


class HistoryTurn(BaseModel):
    role: str
    text: str


class LanguageChoice(BaseModel):
    language: str


class StatusUpdate(BaseModel):
    status: str


class NoticeIds(BaseModel):
    ids: list[str]


def page_context(request: Request, **extra) -> dict:
    cfg = settings_store.all_settings()
    return {"request": request, "restaurant": cfg["restaurant_name"], "tagline": cfg["tagline"], **extra}


def _load(table: int) -> dict:
    order = order_service.load_order(table)
    if order.get("language") not in prompts.SUPPORTED_RESPONSE_LANGUAGES:
        order["language"] = "english"
    return order


def table_state(table: int) -> dict:
    """Everything the table screen draws: order lines with kitchen status, bill, payment, kitchen notices."""
    menu_store.refresh()
    order = _load(table)
    pending = order_service.pending_items(order)
    kitchen = floor.item_status(table, order.get("session_id", ""))
    lines = []
    for name, qty in order.get("items", {}).items():
        card = dish_catalog.dish_card(name) or {"name": name, "price": 0, "veg": True, "image": None}
        lines.append({
            **card,
            "qty": qty,
            "notes": (order.get("notes") or {}).get(name, ""),
            "pending": pending.get(name, 0),
            # pending (not sent) / new / cooking / ready / served
            "status": "pending" if name in pending else kitchen.get(name, {}).get("status", "new"),
            "eta_min": kitchen.get(name, {}).get("eta_min"),
        })
    payment = order.get("payment")
    bill = order.get("bill")
    if payment and bill and payment["method"] == "upi" and billing.upi_id():
        payment = dict(payment, upi_link=billing.upi_link(payment["per_person"], f"Bill {bill['bill_no']}"))
    cfg = settings_store.all_settings()
    return {
        "table": table,
        "restaurant": cfg["restaurant_name"],
        "language": order["language"],
        "party": billing.party_summary(order.get("party")),
        "lines": lines,
        "subtotal": sum(line["price"] * line["qty"] for line in lines),
        "has_pending": bool(pending),
        "bill": bill,
        "payment": payment,
        "upi_configured": bool(billing.upi_id()),
        "notices": [n for n in order.get("notices") or [] if not n.get("told")],
        "voice_mode": {"noisy": cfg["noisy_mode"], "tap_to_talk": cfg["tap_to_talk"]},
    }


def _realtime_session(order: dict, table: int) -> dict:
    if settings_store.get("noisy_mode"):
        # Loud room: only clearly louder, nearby speech counts as a turn; the browser checks each transcript
        # before asking Maya to reply, and background noise can't cut her off.
        turn = {"type": "server_vad", "threshold": 0.7, "prefix_padding_ms": 300, "silence_duration_ms": 650,
                "create_response": False, "interrupt_response": False}
    else:
        # Background sounds in a dining room shouldn't cut Maya off mid-sentence.
        turn = {"type": "semantic_vad", "interrupt_response": False}
    return {
        "type": "realtime",
        "model": REALTIME_MODEL,
        "instructions": waiter.build_instructions(order, table),
        "tools": waiter._realtime_tools(),
        "audio": {
            "input": {
                "turn_detection": turn,
                # No descriptive prompt here: describing the scene makes the transcriber invent
                # restaurant dialogue when it only hears noise.
                "transcription": {"model": "gpt-4o-mini-transcribe"},
                "noise_reduction": {"type": "far_field"},
            },
            "output": {"voice": REALTIME_VOICE},
        },
    }


# ---------- Table screen ----------

@router.get("/table")
def table_page(request: Request, table: int = 1):
    return templates.TemplateResponse("table.html", page_context(request, table=table))


@router.get("/api/menu")
def menu():
    return dish_catalog.menu_for_ui()


@router.get("/api/table/{table}/state")
def get_state(table: int):
    return table_state(table)


@router.get("/api/table/{table}/events")
def table_events(request: Request, table: int):
    """Live updates for the table screen: sent only when the table's state actually changes."""
    return events.stream(request, lambda: table_state(table))


@router.post("/api/table/{table}/session")
@limiter.limit("20/minute")
def create_session(request: Request, table: int):
    """Mint a short-lived Realtime key for the browser, plus the greeting and saved conversation."""
    order = _load(table)
    order_service.save_order(table, order)
    try:
        resp = httpx.post(
            "https://api.openai.com/v1/realtime/client_secrets",
            headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
            json={"session": _realtime_session(order, table)},
            timeout=20,
        )
        resp.raise_for_status()
    except httpx.HTTPError as e:
        detail = getattr(getattr(e, "response", None), "text", str(e))
        log(f"Realtime session failed: {detail}")
        raise HTTPException(502, "Could not start a voice session.")
    return {
        "client_secret": resp.json()["value"],
        "model": REALTIME_MODEL,
        # Response-level instructions replace the session's, so send the full instructions plus the greeting.
        "greeting_instructions": waiter.build_instructions(order, table) + "\n\nRIGHT NOW: " + waiter._greeting_directive(order),
        "history": order.get("conversation_history") or [],
    }


@router.post("/api/table/{table}/tool")
def run_tool(table: int, call: ToolCall):
    """Run one of Maya's tools (called by the browser for model tool calls and screen taps)."""
    order = _load(table)
    output = waiter.execute_tool(call.name, call.arguments, order, table)
    log(f"[Table {table}] Tool {call.name}: {output}")
    waiter.log_transcript(table, "TOOL", f"{call.name}({json.dumps(call.arguments, ensure_ascii=False)}) -> {output}")
    closed = call.name == "close_table" and output.startswith("Payment recorded")
    result = {
        "output": output,
        "closed": closed,
        "state": table_state(table),
        "instructions": waiter.build_instructions(_load(table), table),
    }
    if call.name == "show_dishes":
        result["dishes"] = [c for c in (dish_catalog.dish_card(str(d)) for d in call.arguments.get("dishes") or []) if c]
    return result


@router.post("/api/table/{table}/history")
def add_history(table: int, turn: HistoryTurn):
    if turn.role not in ("user", "assistant") or not turn.text.strip():
        return {"ok": False}
    if turn.role == "user" and waiter.looks_invented(turn.text):
        # Transcriber output that is clearly not what the guest said: keep it out of Maya's memory.
        waiter.log_transcript(table, "NOISE", turn.text.replace("\n", " "))
        return {"ok": False}
    waiter.log_transcript(table, "GUEST" if turn.role == "user" else "MAYA", turn.text)
    order = _load(table)
    history = (order.get("conversation_history") or []) + [{"role": turn.role, "content": turn.text.strip()}]
    order["conversation_history"] = history[-waiter.MAX_CONVERSATION_MESSAGES:]
    order_service.save_order(table, order)
    return {"ok": True}


@router.post("/api/table/{table}/notices/told")
def notices_told(table: int, body: NoticeIds):
    """The table screen relayed these kitchen notices (Maya told the guest, or they were shown on screen)."""
    tables.mark_notices_told(table, body.ids)
    return {"ok": True, "instructions": waiter.build_instructions(_load(table), table)}


@router.post("/api/table/{table}/language")
def set_language(table: int, choice: LanguageChoice):
    order = _load(table)
    if choice.language in prompts.SUPPORTED_RESPONSE_LANGUAGES:
        order["language"] = choice.language
        # A tap picks the language to start in; Maya may still follow the guest if they speak another one.
        order["language_locked"] = False
        order_service.save_order(table, order)
    return {"state": table_state(table), "instructions": waiter.build_instructions(order, table)}


# ---------- Kitchen display ----------

@router.get("/kitchen")
def kitchen_page(request: Request):
    return templates.TemplateResponse("kitchen.html", page_context(request))


@router.get("/api/kitchen/tickets", dependencies=[Depends(require_staff)])
def kitchen_tickets():
    return floor.list_tickets()


@router.get("/api/kitchen/events", dependencies=[Depends(require_staff)])
def kitchen_events(request: Request):
    return events.stream(request, floor.list_tickets)


@router.post("/api/kitchen/tickets/{ticket_id}/status", dependencies=[Depends(require_staff)])
def kitchen_ticket_status(ticket_id: str, update: StatusUpdate):
    ticket = floor.set_ticket_status(ticket_id, update.status)
    if not ticket:
        raise HTTPException(404, "Ticket not found")
    return ticket


# ---------- Floor staff screen ----------

@router.get("/staff")
def staff_page(request: Request):
    return templates.TemplateResponse("staff.html", page_context(request))


@router.get("/api/staff/requests", dependencies=[Depends(require_staff)])
def staff_requests():
    return floor.list_requests()


@router.get("/api/staff/events", dependencies=[Depends(require_staff)])
def staff_events(request: Request):
    return events.stream(request, floor.list_requests)


@router.post("/api/staff/requests/{req_id}/status", dependencies=[Depends(require_staff)])
def staff_request_status(req_id: str, update: StatusUpdate):
    req = floor.get_request(req_id)
    if not req:
        raise HTTPException(404, "Request not found")
    if req["type"] == "payment" and update.status == "done":
        # Staff confirming the payment is what closes a cash/card table (and verifies a UPI one).
        order = _load(req["table"])
        if order.get("session_id") == req.get("session") and order.get("bill") and order.get("payment"):
            output = waiter.close_table(order, req["table"], by_staff=True)
            waiter.log_transcript(req["table"], "TOOL", f"close_table (staff confirmed payment) -> {output}")
    return floor.set_request_status(req_id, update.status)
