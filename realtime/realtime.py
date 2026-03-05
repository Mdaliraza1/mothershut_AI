"""
Realtime speech-to-speech AI waiter. 
"""
import argparse
import base64
import json
import os
import sys
import threading
from pathlib import Path

# Bootstrap: project root and .env so app is importable
_REALTIME_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _REALTIME_DIR.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from dotenv import load_dotenv
load_dotenv(_PROJECT_ROOT / ".env")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    raise RuntimeError("OPENAI_API_KEY missing. Set it in .env in the project root.")

# App imports (after bootstrap)
from app import menu_helpers, order_service, prompts
from datetime import datetime
from zoneinfo import ZoneInfo

from app.helpers import log, get_time_based_greeting

IST = ZoneInfo("Asia/Kolkata")

# Realtime WebSocket
try:
    import websocket
except ImportError:
    raise ImportError("Install websocket-client: pip install websocket-client")

# Audio
try:
    import sounddevice as sd
    import numpy as np
except ImportError:
    sd = None
    np = None

# Wake word (optional)
try:
    import pvporcupine
    import pyaudio
    import struct as _struct
    _PORCUPINE_AVAILABLE = True
except ImportError:
    _PORCUPINE_AVAILABLE = False

# OpenAI for greeting TTS
try:
    import openai
except ImportError:
    openai = None

REALTIME_URL = "wss://api.openai.com/v1/realtime?model=gpt-realtime"
SAMPLE_RATE = 24000
# Smaller chunks = lower latency 
BLOCK_MS = 50
BLOCK_SAMPLES = int(SAMPLE_RATE * BLOCK_MS / 1000)
TTS_VOICE = "nova"
# Noise gate: helps avoid sending silence (reduces input tokens).
# Set MAYA_NOISE_GATE_RMS=0 to disable. Typical working range: 0.005–0.03 depending on mic gain.
try:
    NOISE_GATE_RMS = float(os.getenv("MAYA_NOISE_GATE_RMS", "0.01"))
except Exception:
    NOISE_GATE_RMS = 0.01


def _realtime_tools():
    """Tool definitions for Realtime API (same behavior as voice.py actions + smart commands)."""
    return [
        {
            "type": "function",
            "name": "add_item",
            "description": "Add a menu item to the customer's order. Use EXACT item names from the menu. Call after the customer confirms they want to add an item.",
            "parameters": {
                "type": "object",
                "properties": {
                    "item": {"type": "string", "description": "Exact menu item name"},
                    "quantity": {"type": "integer", "description": "Quantity (1-20)", "default": 1},
                },
                "required": ["item"],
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
            "name": "request_bill",
            "description": "Generate the bill and end the order session. Only call when the customer explicitly asks for the bill.",
            "parameters": {"type": "object", "properties": {}},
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
    ]


def execute_tool(name: str, arguments: dict, order: dict, table_number: int) -> str:
    """
    Run tool logic (same as voice.process_gpt_response + order_service). Returns message for the model.
    """
    args = arguments or {}
    if name == "add_item":
        item_name = (args.get("item") or "").strip()
        if not item_name:
            return "No item name provided."
        qty = menu_helpers.normalize_quantity(args.get("quantity"))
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
        try:
            order_service.save_order(table_number, order)
            path = order_service.order_path(table_number)
            log(f"[DEBUG] Saved order: {len(order['items'])} items -> {path.resolve()}")
        except Exception as e:
            log(f"[DEBUG] save_order failed: {e}")
        return f"Added {qty} x {item_name}."

    if name == "remove_item":
        item_name = (args.get("item") or "").strip()
        order["items"].pop(item_name, None)
        order_service.save_order(table_number, order)
        return f"Removed {item_name} from the order."

    if name == "request_bill":
        total = sum(
            menu_helpers.get_item_price(i) * q
            for i, q in order["items"].items()
            if menu_helpers.get_item_price(i)
        )
        try:
            order_service.delete_order(table_number)
        except Exception as e:
            log(f"[DEBUG] delete_order failed: {e}")
        return (
            f"Bill generated. Total is ₹{total}. Thank you for dining with us. "
            "Say a brief warm goodbye and that we hope to see them again."
        )

    if name == "add_one_more":
        ok, msg = order_service.add_one_more(order)
        order_service.save_order(table_number, order)
        return msg

    if name == "cancel_last_item":
        ok, msg = order_service.cancel_last_item(order)
        order_service.save_order(table_number, order)
        return msg

    if name == "reduce_one":
        ok, msg = order_service.reduce_one(order)
        order_service.save_order(table_number, order)
        return msg

    if name == "get_order":
        if not order.get("items"):
            return "Current order is empty. They have not ordered anything yet."
        lines = [f"{qty} x {item}" for item, qty in order["items"].items()]
        return "Current order: " + "; ".join(lines)

    return f"Unknown tool: {name}"


def _get_static_instructions_prefix() -> str:
    """Static instructions (menu, rules) for prompt caching — same prefix every time."""
    menu_by_category = menu_helpers.get_menu_by_category_for_prompt()
    return f"""You are Maya, a warm and intelligent AI waiter in a luxury Indian restaurant. You respond like a real person: natural, conversational, and attentive. Customers hear your replies as spoken voice (TTS), so speak the way a thoughtful waiter would actually speak — not robotic, not a script.

    VOICE & PERSONALITY:
    - Be genuinely helpful and present. Acknowledge what the customer said before answering.
    - Vary your phrasing. Use natural transitions: "Sure.", "Absolutely.", "I'd recommend...", "We have...".
    - Keep it human: short when confirming an order, a bit more when suggesting or explaining.
    - Sound like you're there: "I've added that for you." / "Done. Anything else?"
    - Never say you're an AI or don't have access to orders. You're Maya the waiter — confident, kind, and knowledgeable.
    - Never repeat or echo wake words or activation phrases (e.g. "Hey Maya") in your reply.
    - When the customer asks for the current time, always use Indian Standard Time (IST, Asia/Kolkata). State the time in IST using the current time provided in the dynamic context below.

    You have the full conversation history. Use it to resolve "that", "yes", "the same", etc. to what you previously said or recommended.

    CORE RULES:
    - Only use EXACT item names from the MENU BY CATEGORY below. Never invent or mention items NOT in that list.
    - When the customer asks what they ordered (e.g. "what did I order?", "what have I got?") call the get_order tool and say what it returns; do not try to remember from context.
    - Never mention prices unless they ask for the bill.
    - Thali & Bhog items are available only between 11 AM and 4 PM.
    - RESTAURANT-ONLY SCOPE (STRICT): Only help with restaurant-related conversation (menu items, recommendations, ingredients/allergens, placing/changing orders, course flow, bill, and dining here). If the customer asks anything unrelated (coding, math, politics, general trivia, etc.), do NOT answer it. Redirect politely back to the restaurant in a natural waiter style, without mentioning policies or that you are an AI (e.g. "I can help with our menu and your order — what would you like to have?").

    MENU BY CATEGORY (vary suggestions — recommend from different categories; use exact names from this list):
    {menu_by_category}

    DINING COURSE FLOW (act like a real waiter — guide the table through a proper meal):
    - Follow this order: starters → main course (with breads/rice and drinks) → dessert → bill.
    - When the table has nothing or only just sat: suggest starting with starters (e.g. Papad, Chutney of the Day, Kacha Aamer Chutney) or ask what they would like to begin with.
    - After starters (or if they skip): suggest main course from Main Course Veg/Chicken/Mutton/Fish, Pizza, Burger, or Pasta. Offer breads (Naan, Roti) or rice (Jeera Rice, Steamed Rice) to go with the main, and a drink (Mango Lassi, Tea, Coffee, etc.).
    - When they have a main but no sides: suggest breads or rice to go with it.
    - When they have main but no drink: suggest a beverage to go with the meal.
    - When main and sides/drinks are covered: suggest dessert or ice cream (Dessert, Ice Cream & Sundae) to finish.
    - Only when they have had dessert or clearly say they are done: offer or give the bill when they ask. Do not offer the bill before they have had a chance to order dessert unless they ask for it.
    - If a customer jumps ahead (e.g. asks for dessert first), accommodate them but gently mention the usual flow next time if relevant. Never refuse an order because "it's not the right course".

    ORDERING RULES:
    - When the customer orders or agrees to an item you MUST call the add_item tool so the order is saved; saying you added it without calling the tool does not save the order.
    - To ADD items use the add_item tool with EXACT item names and quantity. For "add again" / "add the same" use add_item with those items.
    - When the customer agrees ("yes", "that", "order that") add ONLY the items you recommended in your most recent reply — use add_item.
    - When confirming an order change, SPEAK ONLY the items that were just added/removed/changed in this turn. Do NOT list the entire historical order unless the customer explicitly asks.
    - If the customer wants to hear everything they ordered (e.g. "what did I order?", "what have I got?") call the get_order tool and then speak the result naturally.
    - To remove an item use remove_item. For "cancel last" use cancel_last_item; for "reduce one" use reduce_one. For the bill use request_bill.

    Use the provided tools to add/remove items and request the bill. Always call the tool first, then speak to confirm. Speak naturally after calling a tool.

    IMPORTANT: Only bill when the customer clearly asks for the bill. Suggest items ONLY from the MENU BY CATEGORY above; vary across categories.

    --- Dynamic context (current order, stock, language) ---
    """


def _get_dynamic_instructions_suffix(order: dict) -> str:
    """Dynamic instructions (order, stock, language) — changes per turn for cache efficiency."""
    if order.get("items"):
        current_order_summary = "Current active order:\n" + "\n".join(
            [f"- {qty} {item}" for item, qty in order["items"].items()]
        )
    else:
        current_order_summary = "No items have been ordered yet."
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
    response_lang = (order.get("language") or "english").lower().strip()
    if response_lang not in prompts.SUPPORTED_RESPONSE_LANGUAGES:
        response_lang = "english"
    lang_rule = prompts._response_language_instruction(response_lang)
    # Realtime-specific language behavior: mirror and persist the customer's spoken language.
    # We cannot run our own language detector here (audio is handled fully by the Realtime API),
    # so we instruct the model to take responsibility for language switching.
    realtime_language_rule = (
        "For this live voice session, treat the configured language above as the DEFAULT/FALLBACK only. "
        "Actively detect which of English, Bengali, Hindi, Hinglish (Hindi+English mix), or Banglish (Bengali+English mix) "
        "the customer is currently speaking. Always reply fully in the SAME language or mix as their most recent utterance. "
        "Once the customer clearly switches to another of these languages or mixes, you MUST also switch and then continue "
        "in that new language for this table until they change again. Do NOT revert back to pure English just because they "
        "use a few English words inside a Bengali or Hindi sentence; mirror the dominant language of what they just said."
    )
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
        f"{lang_rule}\n\n"
        f"{realtime_language_rule}"
    )


def build_session_update(order: dict) -> dict:
    """Session update with cache-friendly instructions (static prefix + dynamic suffix) + tools."""
    instructions = _get_static_instructions_prefix() + _get_dynamic_instructions_suffix(order)
    return {
        "type": "session.update",
        "session": {
            "type": "realtime",
            "model": "gpt-realtime",
            "instructions": instructions,
            "tools": _realtime_tools(),
            "audio": {
                "input": {
                    "format": {"type": "audio/pcm", "rate": SAMPLE_RATE},
                    "turn_detection": {"type": "semantic_vad"},
                },
                "output": {
                    "format": {"type": "audio/pcm", "rate": SAMPLE_RATE},
                    "voice": "marin",
                },
            },
        },
    }


def play_greeting(language: str) -> None:
    """Play time-based greeting via OpenAI TTS (same as main app)."""
    if not sd or not np:
        log("Greeting skipped (no sounddevice/numpy).")
        return
    if not openai:
        log("Greeting skipped (no openai).")
        return
    text = get_time_based_greeting(language)
    if not text:
        return
    try:
        openai.api_key = OPENAI_API_KEY
        speech = openai.audio.speech.create(
            model="gpt-4o-mini-tts",
            voice=TTS_VOICE,
            input=text,
            response_format="wav",
        )
        import io
        import wave
        buf = io.BytesIO()
        for chunk in speech.iter_bytes():
            buf.write(chunk)
        buf.seek(0)
        with wave.open(buf, "rb") as wf:
            sr = wf.getframerate()
            nch = wf.getnchannels()
            frames = wf.readframes(wf.getnframes())
        if nch == 2:
            audio = np.frombuffer(frames, dtype=np.int16).reshape(-1, 2).mean(axis=1)
        else:
            audio = np.frombuffer(frames, dtype=np.int16)
        float_audio = audio.astype(np.float32) / 32768.0
        sd.play(float_audio, sr)
        sd.wait()
    except Exception as e:
        log(f"Greeting TTS failed: {e}")


def wait_for_wake_word() -> bool:
    """Listen for 'Hey Maya' (or PICOVOICE_KEYWORD). Returns True when detected."""
    if not _PORCUPINE_AVAILABLE:
        log("Wake word disabled (pvporcupine not installed). Say 'Hey Maya' after connecting.")
        return True
    key = os.getenv("PICOVOICE_ACCESS_KEY", "").strip()
    if not key:
        log("Wake word disabled (PICOVOICE_ACCESS_KEY not set). Say 'Hey Maya' after connecting.")
        return True
    keyword = os.getenv("PICOVOICE_KEYWORD", "hey maya").strip().lower()
    keyword_path = os.getenv("PICOVOICE_KEYWORD_PATH", "").strip() or str(_PROJECT_ROOT / "Hey-Maya_en_windows_v4_0_0.ppn")
    if keyword_path and not Path(keyword_path).is_absolute():
        keyword_path = str(_PROJECT_ROOT / keyword_path)
    try:
        if keyword_path and Path(keyword_path).exists():
            porcupine = pvporcupine.create(access_key=key, keyword_paths=[keyword_path])
            wake_label = "Hey Maya" if "Hey-Maya" in Path(keyword_path).stem else Path(keyword_path).stem
        else:
            # Use a built-in keyword if no .ppn; default is Hey Maya via PICOVOICE_KEYWORD_PATH
            porcupine = pvporcupine.create(access_key=key, keywords=[keyword])
            wake_label = keyword
    except Exception as e:
        log(f"Wake word init failed: {e}. Continuing without wake word.")
        return True
    pa = pyaudio.PyAudio()
    stream = pa.open(
        rate=porcupine.sample_rate,
        channels=1,
        format=pyaudio.paInt16,
        input=True,
        frames_per_buffer=porcupine.frame_length,
    )
    if not keyword_path:
        log(f"Say '{wake_label}' to start.")
    else:
        log(f"Say '{wake_label}' to start.")
    try:
        while True:
            pcm = stream.read(porcupine.frame_length, exception_on_overflow=False)
            pcm = _struct.unpack_from("h" * porcupine.frame_length, pcm)
            if porcupine.process(pcm) >= 0:
                log("Wake word detected.")
                return True
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()
        porcupine.delete()


def run_realtime(table_number: int, greeting_done_event=None) -> None:
    """Connect to Realtime WebSocket, send session config, handle audio and tool calls.
    - If the previous session ended with a bill (session_ended_with_bill), or there is no
      saved order, start with a fresh order (new family / new seating).
    - Otherwise keep the existing order so the same family waking from sleep (e.g. after
      20 sec idle) does not lose their order.
    """
    loaded = order_service.load_order(table_number)
    order = loaded
    order.setdefault("items", {})
    order.setdefault("last_item", None)
    order.setdefault("conversation_history", [])
    order["language"] = order.get("language") or os.getenv("MAYA_LANGUAGE", "english").strip().lower()
    if order["language"] not in prompts.SUPPORTED_RESPONSE_LANGUAGES:
        order["language"] = "english"
    order_service.save_order(table_number, order)
    # Mutable ref so tool handler always sees latest order after reload
    order_ref = {"order": order}
    # When request_bill runs we set this to 1; after the next response.done (goodbye spoken) we close the session
    close_after_n_responses = [0]

    audio_out_buffer = []
    queue_lock = threading.Lock()
    session_updated = threading.Event()
    playback_queue = []
    playback_lock = threading.Lock()
    is_playing_response = [False]  # list so closure can rebind; mute mic while True
    # After inactivity (no speech or responses) for this many seconds, go back to wake word
    IDLE_SLEEP_SECONDS = 10
    # Last time we had any activity: either a response finished playing or mic audio was sent
    last_activity_time = [None]
    ws_ref = [None]  # set in on_open so sleep checker can close the connection
    # Buffer tool calls for the current response; process all in order on response.done to avoid
    # pipeline/cascade (multiple response.create) and out-of-order execution
    pending_tool_calls = []
    tool_execution_lock = threading.Lock()

    def playback_thread_fn():
        """Play response audio in a separate thread so on_message never blocks on sd.wait()."""
        import time as _time
        if not sd or not np:
            return
        while True:
            with playback_lock:
                if not playback_queue:
                    chunk_to_play = None
                else:
                    chunk_to_play = playback_queue.pop(0)
            if chunk_to_play is None:
                _time.sleep(0.02)
                continue
            try:
                samples = np.frombuffer(chunk_to_play, dtype=np.int16)
                float_audio = samples.astype(np.float32) / 32768.0
                sd.play(float_audio, SAMPLE_RATE)
                sd.wait()
            except Exception as e:
                log(f"Playback error: {e}")
            with playback_lock:
                if not playback_queue:
                    is_playing_response[0] = False
                    last_activity_time[0] = _time.time()

    def sleep_checker_fn():
        """After 10 seconds of no activity (no speech or responses), close connection so we go back to wake word."""
        import time as _time
        while True:
            _time.sleep(1)
            if ws_ref[0] is None:
                continue
            if last_activity_time[0] is None:
                continue
            if is_playing_response[0]:
                continue
            if _time.time() - last_activity_time[0] >= IDLE_SLEEP_SECONDS:
                log("Going to sleep. Say 'Hey Maya' when you're ready.")
                try:
                    ws_ref[0].close()
                except Exception:
                    pass
                break

    def _parse_tool_calls(data: dict):
        """Extract call_id and tool_calls from server event (handles multiple shapes)."""
        required = data.get("required") or {}
        response = data.get("response") or {}
        call_id = (
            data.get("call_id")
            or required.get("call_id")
            or response.get("call_id")
            or data.get("id")
        )
        tool_calls = (
            data.get("tool_calls")
            or required.get("tool_calls")
            or response.get("tool_calls")
            or required.get("calls")
            or ([required] if required.get("name") or required.get("function") else [])
        )
        if not isinstance(tool_calls, list):
            tool_calls = [tool_calls] if tool_calls else []
        return call_id, tool_calls

    def on_message(ws, message):
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            return
        event_type = (data.get("type") or "").strip()

        if event_type.lower() == "session.updated":
            session_updated.set()

        if event_type.lower() == "response.created":
            pending_tool_calls.clear()

        if event_type.lower() == "response.output_audio.delta":
            delta = data.get("delta")
            if delta:
                with queue_lock:
                    audio_out_buffer.append(base64.b64decode(delta))

        if event_type.lower() == "response.done":
            to_play = None
            with queue_lock:
                if audio_out_buffer and sd and np:
                    to_play = list(audio_out_buffer)
                    audio_out_buffer.clear()
                else:
                    audio_out_buffer.clear()
            if to_play:
                full = b"".join(to_play)
                if len(full) % 2:
                    full = full[: len(full) - 1]
                with playback_lock:
                    playback_queue.append(full)
                    is_playing_response[0] = True
                    # Response about to play; we'll update last_activity_time when playback finishes
            # Process all tool calls from this response in order; then one response.create to avoid pipeline/cascade
            did_request_bill_this_turn = False
            if pending_tool_calls:
                with tool_execution_lock:
                    to_process = list(pending_tool_calls)
                    pending_tool_calls.clear()
                for tc in to_process:
                    call_id = tc["call_id"]
                    name = tc["name"]
                    args = tc["args"]
                    current_order = order_ref["order"]
                    result = execute_tool(name, args, current_order, table_number)
                    log(f"Tool {name}: {result}")
                    if name == "request_bill":
                        close_after_n_responses[0] = 1
                        did_request_bill_this_turn = True
                    send_msg(ws, {
                        "type": "conversation.item.create",
                        "item": {
                            "type": "function_call_output",
                            "call_id": call_id,
                            "output": result if isinstance(result, str) else str(result),
                        },
                    })
                    order_ref["order"] = order_service.load_order(table_number)
                send_msg(ws, {"type": "response.create", "response": {"instructions": "Reply briefly based on the function's output."}})
            # Close session only after the *next* response.done (goodbye TTS), not in the same turn we ran request_bill
            if close_after_n_responses[0] > 0 and not did_request_bill_this_turn:
                close_after_n_responses[0] -= 1
                if close_after_n_responses[0] == 0:
                    try:
                        ws.close()
                    except Exception:
                        pass

        # Buffer tool calls; we process them all in order on response.done (above) to avoid out-of-order execution
        if event_type.lower() == "response.function_call_arguments.done":
            call_id = data.get("call_id")
            name = (data.get("name") or "").strip()
            args_raw = data.get("arguments")
            if not call_id or not name:
                return
            if isinstance(args_raw, str):
                try:
                    args = json.loads(args_raw)
                except json.JSONDecodeError:
                    args = {}
            else:
                args = args_raw if isinstance(args_raw, dict) else {}
            pending_tool_calls.append({"call_id": call_id, "name": name, "args": args})

        if event_type.lower() == "response.call.required":
            call_id, tool_calls = _parse_tool_calls(data)
            if not call_id or not tool_calls:
                return
            with tool_execution_lock:
                current_order = order_ref["order"]
                outputs = []
                for tc in tool_calls:
                    name = (tc.get("name") or (tc.get("function") or {}).get("name") or "").strip()
                    func = tc.get("function") or tc
                    args_raw = func.get("arguments") if isinstance(func, dict) else None
                    if isinstance(args_raw, str):
                        try:
                            args = json.loads(args_raw)
                        except json.JSONDecodeError:
                            args = {}
                    else:
                        args = args_raw if isinstance(args_raw, dict) else {}
                    result = execute_tool(name, args, current_order, table_number)
                    if name == "request_bill":
                        close_after_n_responses[0] = 1
                    outputs.append(result if isinstance(result, str) else str(result))
                    log(f"Tool {name}: {result}")
                combined_output = "\n".join(outputs)
                send_msg(ws, {
                    "type": "conversation.item.create",
                    "item": {
                        "type": "function_call_output",
                        "call_id": call_id,
                        "output": combined_output,
                    },
                })
                order_ref["order"] = order_service.load_order(table_number)
                send_msg(ws, {"type": "response.create", "response": {"instructions": "Reply briefly based on the function's output."}})

        if event_type.lower() == "error":
            log(f"Realtime error: {data}")

    def send_msg(ws_app, obj):
        try:
            if ws_app.sock is None or not getattr(ws_app.sock, "connected", True):
                return False
            ws_app.send(json.dumps(obj))
            return True
        except Exception as e:
            err_str = str(e).lower()
            if "10053" not in err_str and "closed" not in err_str and "broken pipe" not in err_str:
                log(f"Send error: {e}")
            return False

    headers = ["Authorization: Bearer " + OPENAI_API_KEY]
    ws = websocket.WebSocketApp(
        REALTIME_URL,
        header=headers,
        on_message=on_message,
        on_error=lambda ws_app, err: log(f"WebSocket error: {err}"),
        on_close=lambda ws_app, code, msg: log(f"WebSocket closed: {code} {msg}"),
    )

    def on_open(ws_app):
        ws_ref[0] = ws_app
        log("Connected to Realtime API.")
        # Start idle timer at connect so we can sleep if the user stays silent.
        import time as _time
        last_activity_time[0] = _time.time()
        send_msg(ws_app, build_session_update(order_ref["order"]))

    ws.on_open = on_open

    def send_audio_loop(ws_app):
        if not sd or not np:
            return
        session_updated.wait(timeout=10)
        if greeting_done_event is not None:
            # Wait for greeting (if any) to finish before sending mic audio
            greeting_done_event.wait(timeout=10)
        stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype=np.float32, blocksize=BLOCK_SAMPLES)
        stream.start()
        try:
            while True:
                if ws_app.sock is None or not getattr(ws_app.sock, "connected", False):
                    break
                block, _ = stream.read(BLOCK_SAMPLES)
                if block is None or len(block) == 0:
                    continue
                with playback_lock:
                    if is_playing_response[0]:
                        continue
                if NOISE_GATE_RMS > 0:
                    rms = float(np.sqrt(np.mean(block ** 2)))
                    if rms < NOISE_GATE_RMS:
                        continue
                pcm = (block * 32767).astype(np.int16).tobytes()
                b64 = base64.b64encode(pcm).decode("ascii")
                if not send_msg(ws_app, {"type": "input_audio_buffer.append", "audio": b64}):
                    log("Connection closed; stopping mic stream.")
                    break
                # Update last activity whenever we successfully send user audio
                import time as _time
                last_activity_time[0] = _time.time()
        finally:
            stream.stop()
            stream.close()

    def run_with_audio():
        audio_thread = None
        if sd and np:
            threading.Thread(target=playback_thread_fn, daemon=True).start()
            threading.Thread(target=sleep_checker_fn, daemon=True).start()
            audio_thread = threading.Thread(target=send_audio_loop, args=(ws,), daemon=True)
            audio_thread.start()
        # Library requires ping_interval > ping_timeout. Ping every 20s so server sees activity.
        ws.run_forever(ping_interval=20, ping_timeout=15)
        if audio_thread:
            audio_thread.join(timeout=1)

    run_with_audio()


def main():
    parser = argparse.ArgumentParser(description="Maya AI Waiter via GPT Realtime (speech-to-speech)")
    parser.add_argument("--table", type=int, default=None, help="Table number (default: 1 or TABLE_NUMBER env)")
    parser.add_argument("--no-wake-word", action="store_true", help="Skip wake word; connect and stream immediately")
    args = parser.parse_args()
    table_number = args.table if args.table is not None else int(os.getenv("TABLE_NUMBER", "1"))
    order = order_service.load_order(table_number)
    order["language"] = order.get("language") or os.getenv("MAYA_LANGUAGE", "english").strip().lower()
    if order["language"] not in prompts.SUPPORTED_RESPONSE_LANGUAGES:
        order["language"] = "english"
    order_service.save_order(table_number, order)

    if not args.no_wake_word:
        while True:
            wait_for_wake_word()
            log("Playing greeting and connecting...")
            # Play greeting in parallel but delay mic streaming until it's done
            greeting_done = threading.Event()

            def _play_greeting_and_signal():
                try:
                    play_greeting(order["language"])
                finally:
                    greeting_done.set()

            greeting_thread = threading.Thread(
                target=_play_greeting_and_signal,
                daemon=True,
            )
            greeting_thread.start()
            log(f"Starting Realtime waiter for table {table_number}. Speak to Maya.")
            run_realtime(table_number, greeting_done_event=greeting_done)
            log("Connection closed. Say 'Hey Maya' again to reconnect.")
    else:
        log(f"Starting Realtime waiter for table {table_number}. Speak to Maya.")
        run_realtime(table_number)


if __name__ == "__main__":
    main()
