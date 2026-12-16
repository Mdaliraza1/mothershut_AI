"""
Test Maya end to end without a microphone: a scripted guest talks to the real gpt-realtime model
in text mode, with the same instructions and tools as the live waiter. Tool calls run for real
(kitchen tickets, bill), on a throwaway table that is cleaned up afterwards.

  python scripts/simulate_conversation.py
  python scripts/simulate_conversation.py --keep      # keep the bill / tickets / transcript
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

import websocket

from app import billing, floor, order_service, waiter

TABLE = 990
URL = "wss://api.openai.com/v1/realtime?model=gpt-realtime"

GUEST_SCRIPT = [
    "Hi!",
    "I'm Rahul.",
    "We're four of us — me and my wife, my mother, she's 72, and my son, he's 8.",
    "What would you recommend for starters?",
    "Okay, one Paneer Tikka. And something not spicy for my son?",
    "Sure, add that. That's all for starters.",
    "Yes, please send it.",
    "For the main course, what chicken curries do you have?",
    "Two plates of the first one you said, medium spicy. And naan for everyone.",
    "Yes, that's right, go ahead.",
    "Everything was lovely. Can we have the bill?",
    "No dessert, thanks. Just the bill.",
    "UPI, and split it between two of us.",
    "Done, we've both paid.",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="Keep the bill, kitchen tickets and transcript")
    args = ap.parse_args()

    order_service.delete_order(TABLE)
    ws = websocket.create_connection(URL, header=[f"Authorization: Bearer {os.environ['OPENAI_API_KEY']}"])

    def send(obj):
        ws.send(json.dumps(obj))

    def order():
        return order_service.load_order(TABLE)

    def run_turn(response: dict | None = None) -> None:
        """One model turn; keeps going while Maya calls tools."""
        send({"type": "response.create", **({"response": response} if response else {})})
        while True:
            text, calls = "", []
            while True:
                ev = json.loads(ws.recv())
                t = ev.get("type")
                if t == "response.output_text.delta":
                    text += ev.get("delta", "")
                elif t == "error":
                    print(f"  !! {ev.get('error')}")
                elif t == "response.done":
                    calls = [o for o in ev["response"].get("output", []) if o.get("type") == "function_call"]
                    break
            if text.strip():
                print(f"MAYA : {text.strip()}\n")
                waiter.log_transcript(TABLE, "MAYA", text)
            if not calls:
                return
            seen = set()
            for c in calls:
                call_args = json.loads(c.get("arguments") or "{}")
                key = (c["name"], json.dumps(call_args, sort_keys=True))
                result = ("Duplicate of the call just above; ignored (already done)." if key in seen
                          else waiter.execute_tool(c["name"], call_args, order(), TABLE))
                seen.add(key)
                print(f"   [tool] {c['name']}({json.dumps(call_args, ensure_ascii=False)}) -> {result}\n")
                waiter.log_transcript(TABLE, "TOOL", f"{c['name']}({json.dumps(call_args, ensure_ascii=False)}) -> {result}")
                send({"type": "conversation.item.create",
                      "item": {"type": "function_call_output", "call_id": c["call_id"], "output": result}})
            send({"type": "session.update", "session": {"type": "realtime", "instructions": waiter.build_instructions(order(), TABLE)}})
            send({"type": "response.create"})

    send({"type": "session.update", "session": {
        "type": "realtime",
        "output_modalities": ["text"],
        "instructions": waiter.build_instructions(order(), TABLE),
        "tools": waiter._realtime_tools(),
    }})
    run_turn({"instructions": waiter.build_instructions(order(), TABLE) + "\n\nRIGHT NOW: " + waiter._greeting_directive(order())})

    for line in GUEST_SCRIPT:
        print(f"GUEST: {line}\n")
        waiter.log_transcript(TABLE, "GUEST", line)
        send({"type": "conversation.item.create",
              "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": line}]}})
        run_turn()
    ws.close()

    if not args.keep:
        for pattern in (f"kitchen/table_{TABLE}_*", f"bills/T{TABLE}-*", f"conversations/table_{TABLE}_*"):
            for f in billing.ORDERS_DIR.glob(pattern):
                f.unlink()
        for f in floor.STAFF_DIR.glob("*.json"):
            if f'"table": {TABLE},' in f.read_text(encoding="utf-8"):
                f.unlink()
        order_service.delete_order(TABLE)


if __name__ == "__main__":
    main()
