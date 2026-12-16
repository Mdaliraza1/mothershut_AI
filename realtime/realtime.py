"""
Realtime speech-to-speech AI waiter.
"""
import argparse
import base64
import json
import os
import sys
import threading
import time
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
from app import order_service, prompts
from app.helpers import log
from app.waiter import (
    MAX_CONVERSATION_MESSAGES,
    _greeting_directive,
    _realtime_tools,
    build_instructions,
    execute_tool,
    is_meaningful_utterance,
    log_transcript,
    looks_invented,
)
from app import settings_store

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

REALTIME_URL = "wss://api.openai.com/v1/realtime?model=gpt-realtime"
SAMPLE_RATE = 24000
# Smaller chunks = lower latency
BLOCK_MS = 50
BLOCK_SAMPLES = int(SAMPLE_RATE * BLOCK_MS / 1000)
# Same voice for greeting and conversation (the greeting is spoken by the Realtime session itself).
REALTIME_VOICE = os.getenv("MAYA_VOICE", "marin").strip()
# Noise gate: helps avoid sending silence (reduces input tokens).
# Set MAYA_NOISE_GATE_RMS=0 to disable. Typical working range: 0.005–0.03 depending on mic gain.
try:
    NOISE_GATE_RMS = float(os.getenv("MAYA_NOISE_GATE_RMS", "0.01"))
except Exception:
    NOISE_GATE_RMS = 0.01
# Keep sending (quiet) audio this long after the last voiced frame, so the server's turn
# detection hears the pause and knows the guest has finished speaking.
SILENCE_HANGOVER_S = 1.5
# After inactivity (no speech or responses) for this many seconds, go back to wake word.
try:
    IDLE_SLEEP_SECONDS = float(os.getenv("MAYA_IDLE_SECONDS", "90"))
except Exception:
    IDLE_SLEEP_SECONDS = 90.0
# Barge-in: keep the mic open while Maya speaks so guests can interrupt.
# Needs a headset or a mic/speaker with echo cancellation, otherwise Maya hears herself.
BARGE_IN = os.getenv("MAYA_BARGE_IN", "0").strip().lower() in ("1", "true", "yes")
# Mic stays muted this long after playback ends so the speaker tail isn't picked up.
PLAYBACK_TAIL_S = 0.4


def _turn_detection() -> dict:
    if settings_store.get("noisy_mode"):
        # Loud room: only clearly louder, nearby speech counts as a turn; each transcript is checked
        # before Maya replies (see on_message), and background noise can't cut her off.
        return {"type": "server_vad", "threshold": 0.7, "prefix_padding_ms": 300, "silence_duration_ms": 650,
                "create_response": False, "interrupt_response": False}
    return {"type": "semantic_vad", "interrupt_response": BARGE_IN}


def build_session_update(order: dict, table: int) -> dict:
    """Session update with cache-friendly instructions (static prefix + dynamic suffix) + tools."""
    return {
        "type": "session.update",
        "session": {
            "type": "realtime",
            "model": "gpt-realtime",
            "instructions": build_instructions(order, table),
            "tools": _realtime_tools(),
            "audio": {
                "input": {
                    "format": {"type": "audio/pcm", "rate": SAMPLE_RATE},
                    "turn_detection": _turn_detection(),
                    # Transcripts are only used to remember the conversation across sleep/wake.
                    "transcription": {"model": "gpt-4o-mini-transcribe"},
                },
                "output": {
                    "format": {"type": "audio/pcm", "rate": SAMPLE_RATE},
                    "voice": REALTIME_VOICE,
                },
            },
        },
    }


class AudioPlayer:
    """Streams PCM16 audio to the speaker as it arrives, so Maya starts talking immediately."""

    def __init__(self):
        self._buf = bytearray()
        self._lock = threading.Lock()
        self.played_samples = 0  # samples played of the current response (for truncation on barge-in)
        self.last_audio_time = 0.0
        self._stream = sd.OutputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16", callback=self._callback
        )
        self._stream.start()

    def _callback(self, outdata, frames, _time_info, _status):
        need = frames * 2
        with self._lock:
            chunk = bytes(self._buf[:need])
            del self._buf[:len(chunk)]
        n = len(chunk) // 2
        if n:
            outdata[:n, 0] = np.frombuffer(chunk[: n * 2], dtype=np.int16)
            self.played_samples += n
            self.last_audio_time = time.time()
        outdata[n:, 0] = 0

    def feed(self, pcm: bytes) -> None:
        with self._lock:
            self._buf.extend(pcm)

    def clear(self) -> None:
        with self._lock:
            self._buf.clear()

    def new_response(self) -> None:
        self.played_samples = 0

    def is_busy(self) -> bool:
        with self._lock:
            if self._buf:
                return True
        return time.time() - self.last_audio_time < PLAYBACK_TAIL_S

    def wait_idle(self, timeout: float) -> None:
        deadline = time.time() + timeout
        while self.is_busy() and time.time() < deadline:
            time.sleep(0.05)

    def close(self) -> None:
        try:
            self._stream.stop()
            self._stream.close()
        except Exception:
            pass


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


def run_realtime(table_number: int) -> None:
    """Connect to Realtime WebSocket, send session config, handle audio and tool calls.
    - If the previous session ended with close_table (paid), the saved order is gone, so a
      new family starts fresh.
    - Otherwise keep the existing order and conversation so the same family waking Maya
      from sleep does not lose their order or what was discussed.
    """
    order = order_service.load_order(table_number)
    order["language"] = order.get("language") or os.getenv("MAYA_LANGUAGE", "english").strip().lower()
    if order["language"] not in prompts.SUPPORTED_RESPONSE_LANGUAGES:
        order["language"] = "english"
    order_service.save_order(table_number, order)
    # Mutable ref so tool handler always sees latest order after reload
    order_ref = {"order": order}
    # When close_table runs we set this to 1; after the next response.done (goodbye spoken) we close the session
    close_after_n_responses = [0]
    # Set once the table is paid and closed; nothing more is saved for this family after that
    table_closed = [False]

    player = AudioPlayer() if sd and np else None
    session_updated = threading.Event()
    greeted = [False]
    response_active = [False]  # mic is muted while a response is in progress (unless barge-in)
    assistant_item_id = [None]  # current assistant audio item, for truncation on barge-in
    # Last time we heard the guest; playback time is tracked by the player
    last_activity_time = [time.time()]
    ws_ref = [None]  # set in on_open so sleep checker can close the connection
    # Buffer tool calls for the current response; process all in order on response.done to avoid
    # pipeline/cascade (multiple response.create) and out-of-order execution
    pending_tool_calls = []

    def is_speaking() -> bool:
        return response_active[0] or (player is not None and player.is_busy())

    def sleep_checker_fn():
        """After IDLE_SLEEP_SECONDS of no activity (no speech or responses), close connection so we go back to wake word."""
        while True:
            time.sleep(1)
            if ws_ref[0] is None or is_speaking():
                continue
            last = max(last_activity_time[0], player.last_audio_time if player else 0)
            if time.time() - last >= IDLE_SLEEP_SECONDS:
                log("Going to sleep. Say 'Hey Maya' when you're ready.")
                try:
                    ws_ref[0].close()
                except Exception:
                    pass
                break

    def remember(role: str, text: str) -> None:
        text = (text or "").strip()
        if not text or table_closed[0]:
            return
        if role == "user" and looks_invented(text):
            log_transcript(table_number, "NOISE", text.replace("\n", " "))
            return
        log_transcript(table_number, "GUEST" if role == "user" else "MAYA", text)
        current = order_ref["order"]
        history = (current.get("conversation_history") or []) + [{"role": role, "content": text}]
        current["conversation_history"] = history[-MAX_CONVERSATION_MESSAGES:]
        try:
            order_service.save_order(table_number, current)
        except Exception as e:
            log(f"[DEBUG] save conversation failed: {e}")

    def restore_history(ws_app) -> None:
        """Replay the saved conversation so 'yes, that one' still works after waking up."""
        for turn in order_ref["order"].get("conversation_history") or []:
            role = turn.get("role")
            if role not in ("user", "assistant"):
                continue
            content_type = "input_text" if role == "user" else "output_text"
            send_msg(ws_app, {
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": role,
                    "content": [{"type": content_type, "text": turn.get("content", "")}],
                },
            })

    def close_when_done_speaking(ws_app):
        if player:
            player.wait_idle(timeout=20)
        try:
            ws_app.close()
        except Exception:
            pass

    def on_message(ws, message):
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            return
        event_type = (data.get("type") or "").strip().lower()

        if event_type == "session.updated":
            session_updated.set()
            if not greeted[0]:
                greeted[0] = True
                restore_history(ws)
                # Response-level instructions replace the session's, so send the full instructions plus the greeting.
                send_msg(ws, {
                    "type": "response.create",
                    "response": {"instructions": build_instructions(order_ref["order"], table_number) + "\n\nRIGHT NOW: " + _greeting_directive(order_ref["order"])},
                })

        elif event_type == "response.created":
            pending_tool_calls.clear()
            response_active[0] = True
            if player:
                player.new_response()

        elif event_type == "response.output_audio.delta":
            delta = data.get("delta")
            if delta and player:
                assistant_item_id[0] = data.get("item_id")
                player.feed(base64.b64decode(delta))

        elif event_type == "input_audio_buffer.speech_started":
            last_activity_time[0] = time.time()
            # Barge-in: the guest started talking over Maya. Stop playback and tell the server how much was heard.
            if BARGE_IN and player and player.is_busy():
                player.clear()
                if assistant_item_id[0]:
                    send_msg(ws, {
                        "type": "conversation.item.truncate",
                        "item_id": assistant_item_id[0],
                        "content_index": 0,
                        "audio_end_ms": int(player.played_samples * 1000 / SAMPLE_RATE),
                    })

        elif event_type == "conversation.item.input_audio_transcription.completed":
            transcript = data.get("transcript") or ""
            if settings_store.get("noisy_mode"):
                if not is_meaningful_utterance(transcript) or looks_invented(transcript):
                    # Background chatter or a stray sound: drop it so Maya neither answers nor remembers it.
                    send_msg(ws, {"type": "conversation.item.delete", "item_id": data.get("item_id")})
                    return
                send_msg(ws, {"type": "response.create"})
            remember("user", transcript)

        elif event_type == "response.output_audio_transcript.done":
            remember("assistant", data.get("transcript"))

        # Buffer tool calls; we process them all in order on response.done to avoid out-of-order execution
        elif event_type == "response.function_call_arguments.done":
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

        elif event_type == "response.done":
            response_active[0] = False
            # Process all tool calls from this response in order; then one response.create to avoid pipeline/cascade
            did_close_this_turn = False
            if pending_tool_calls:
                to_process = list(pending_tool_calls)
                pending_tool_calls.clear()
                seen_calls = set()
                for tc in to_process:
                    name = tc["name"]
                    # The model sometimes emits the same call twice in one response; run it once.
                    key = (name, json.dumps(tc["args"], sort_keys=True))
                    if key in seen_calls:
                        result = "Duplicate of the call just above; ignored (already done)."
                    else:
                        seen_calls.add(key)
                        result = execute_tool(name, tc["args"], order_ref["order"], table_number)
                    log(f"Tool {name}: {result}")
                    log_transcript(table_number, "TOOL", f"{name}({json.dumps(tc['args'], ensure_ascii=False)}) -> {result}")
                    if name == "close_table" and result.startswith("Payment recorded"):
                        close_after_n_responses[0] = 1
                        did_close_this_turn = True
                        table_closed[0] = True
                    send_msg(ws, {
                        "type": "conversation.item.create",
                        "item": {
                            "type": "function_call_output",
                            "call_id": tc["call_id"],
                            "output": result if isinstance(result, str) else str(result),
                        },
                    })
                    if not table_closed[0]:
                        order_ref["order"] = order_service.load_order(table_number)
                # Refresh the live order / course / bill state so the next reply is based on it,
                # then let Maya answer with her full instructions (no response-level override).
                send_msg(ws, build_session_update(order_ref["order"], table_number))
                send_msg(ws, {"type": "response.create"})
            # Close session only after the *next* response.done (goodbye), once it has finished playing
            if close_after_n_responses[0] > 0 and not did_close_this_turn:
                close_after_n_responses[0] -= 1
                if close_after_n_responses[0] == 0:
                    threading.Thread(target=close_when_done_speaking, args=(ws,), daemon=True).start()

        elif event_type == "error":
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
        last_activity_time[0] = time.time()
        send_msg(ws_app, build_session_update(order_ref["order"], table_number))

    ws.on_open = on_open

    def send_audio_loop(ws_app):
        if not sd or not np:
            return
        session_updated.wait(timeout=10)
        stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype=np.float32, blocksize=BLOCK_SAMPLES)
        stream.start()
        last_voice_time = 0.0
        try:
            while True:
                if ws_app.sock is None or not getattr(ws_app.sock, "connected", False):
                    break
                block, _ = stream.read(BLOCK_SAMPLES)
                if block is None or len(block) == 0:
                    continue
                # Without barge-in, mute the mic while Maya is talking so she doesn't hear herself
                if not BARGE_IN and is_speaking():
                    continue
                now = time.time()
                if NOISE_GATE_RMS > 0:
                    rms = float(np.sqrt(np.mean(block ** 2)))
                    if rms >= NOISE_GATE_RMS:
                        last_voice_time = now
                        last_activity_time[0] = now
                    elif now - last_voice_time > SILENCE_HANGOVER_S:
                        continue
                else:
                    last_activity_time[0] = now
                pcm = (block * 32767).astype(np.int16).tobytes()
                b64 = base64.b64encode(pcm).decode("ascii")
                if not send_msg(ws_app, {"type": "input_audio_buffer.append", "audio": b64}):
                    log("Connection closed; stopping mic stream.")
                    break
        finally:
            stream.stop()
            stream.close()

    audio_thread = None
    if sd and np:
        threading.Thread(target=sleep_checker_fn, daemon=True).start()
        audio_thread = threading.Thread(target=send_audio_loop, args=(ws,), daemon=True)
        audio_thread.start()
    try:
        # Library requires ping_interval > ping_timeout. Ping every 20s so server sees activity.
        ws.run_forever(ping_interval=20, ping_timeout=15)
    finally:
        if audio_thread:
            audio_thread.join(timeout=1)
        if player:
            player.wait_idle(timeout=5)
            player.close()


def main():
    parser = argparse.ArgumentParser(description="Maya AI Waiter via GPT Realtime (speech-to-speech)")
    parser.add_argument("--table", type=int, default=None, help="Table number (default: 1 or TABLE_NUMBER env)")
    parser.add_argument("--no-wake-word", action="store_true", help="Skip wake word; connect and stream immediately")
    args = parser.parse_args()
    table_number = args.table if args.table is not None else int(os.getenv("TABLE_NUMBER", "1"))

    if not args.no_wake_word:
        while True:
            wait_for_wake_word()
            log(f"Starting Realtime waiter for table {table_number}. Speak to Maya.")
            run_realtime(table_number)
            log("Connection closed. Say 'Hey Maya' again to reconnect.")
    else:
        log(f"Starting Realtime waiter for table {table_number}. Speak to Maya.")
        run_realtime(table_number)


if __name__ == "__main__":
    main()
