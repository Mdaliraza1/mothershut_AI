"""Voice pipeline: transcription, TTS, GPT processing, smart commands."""
import json
import tempfile
from pathlib import Path
from typing import Optional

import openai

from app.config import OPENAI_REQUEST_TIMEOUT, VOICE
from app import helpers
from app import menu_helpers
from app import order_service
from app import prompts


def detect_audio_suffix(
    audio_data: bytes,
    mime_type: Optional[str] = None,
    filename: Optional[str] = None,
) -> str:
    """Best-effort audio suffix detection for accurate transcription."""
    if filename:
        suffix = Path(filename).suffix.lower()
        if suffix in {".wav", ".mp3", ".m4a", ".mp4", ".webm", ".ogg", ".opus", ".flac"}:
            return suffix
    if mime_type:
        mime_map = {
            "audio/wav": ".wav", "audio/x-wav": ".wav",
            "audio/mpeg": ".mp3", "audio/mp3": ".mp3",
            "audio/webm": ".webm", "video/webm": ".webm",
            "audio/ogg": ".ogg", "audio/opus": ".opus", "audio/flac": ".flac",
            "audio/mp4": ".m4a", "audio/x-m4a": ".m4a",
        }
        if mime_type in mime_map:
            return mime_map[mime_type]
    if audio_data[:4] == b"RIFF" and audio_data[8:12] == b"WAVE":
        return ".wav"
    if audio_data[:4] == b"OggS":
        return ".ogg"
    if audio_data[:4] == b"fLaC":
        return ".flac"
    if audio_data[:3] == b"ID3" or audio_data[:2] == b"\xff\xfb":
        return ".mp3"
    if audio_data[:4] == b"\x1aE\xdf\xa3":
        return ".webm"
    if len(audio_data) > 12 and audio_data[4:8] == b"ftyp":
        return ".m4a"
    return ".wav"


def _whisper_language_code(lang: str) -> str:
    """Map our language name to Whisper language code. Mixed modes use the Indian language for better transcription."""
    lang = (lang or "english").lower().strip()
    if lang == "bengali" or lang == "banglish":
        return "bn"
    if lang == "hindi" or lang == "hinglish":
        return "hi"
    return "en"


# Whisper often hallucinates these when input is silence or very low volume (e.g. from YouTube-style training).
# Treat as no speech so we don't send to GPT or speak a reply.
# Do NOT add real user replies here: "yes", "no", "ok", "thanks", "please", "hi", "hello" must always go through.
WHISPER_SILENCE_HALLUCINATIONS = (
    "thanks for watching",
    "thank you for watching",
    "thanks for watching.",
    "subscribe",
    "see you in the next video",
    "see you next time",
    "bye",
    "bye.",
    "you",
    "the end",
    "end of",
    "peace out",
    "peace.",
    "music",
    "applause",
    "silence",
    "[silence]",
    "[music]",
    "...",
    ".",
)


def _is_whisper_silence_hallucination(transcript: str) -> bool:
    """Return True if transcript is a known Whisper hallucination for silence/low-volume audio."""
    if not transcript or not transcript.strip():
        return False
    t = transcript.strip().lower()
    if not t or t in (".", "..", "..."):
        return True
    for phrase in WHISPER_SILENCE_HALLUCINATIONS:
        # Exact or near-exact match (with/without trailing period)
        if t == phrase or t == phrase.rstrip(".") or t.rstrip(".") == phrase.rstrip("."):
            return True
    return False


def transcribe_audio(
    audio_data: bytes,
    mime_type: Optional[str] = None,
    filename: Optional[str] = None,
    language_hint: Optional[str] = None,
) -> str:
    """Transcribe audio using OpenAI Whisper. Supports English, Bengali, and Hindi."""
    suffix = detect_audio_suffix(audio_data, mime_type, filename)
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as f:
        f.write(audio_data)
        wav_path = f.name
    try:
        lang_code = _whisper_language_code(language_hint or "english")
        prompt = prompts.build_transcription_prompt(language_hint or "english")
        with open(wav_path, "rb") as af:
            transcript = openai.audio.transcriptions.create(
                file=af,
                model="whisper-1",
                language=lang_code,
                prompt=prompt,
                temperature=0.0,
                timeout=OPENAI_REQUEST_TIMEOUT,
            )
        return transcript.text.strip()
    finally:
        try:
            Path(wav_path).unlink()
        except OSError:
            pass


def generate_tts_file(text: str) -> str:
    """Generate TTS audio file and return the URL path. Returns empty string if TTS fails (e.g. unsupported language)."""
    if not text or not text.strip():
        return ""
    try:
        speech = openai.audio.speech.create(
            model="gpt-4o-mini-tts",
            voice=VOICE,
            input=text,
            response_format="wav",
            timeout=OPENAI_REQUEST_TIMEOUT,
        )
        out = tempfile.NamedTemporaryFile(delete=False, suffix=".wav")
        speech.stream_to_file(out.name)
        return f"/audio/{Path(out.name).name}"
    except Exception as e:
        helpers.log(f"⚠️ TTS failed (reply may be in unsupported language): {e}")
        return ""


def handle_smart_commands(
    lower_text: str, order: dict, table_number: int
) -> Optional[dict]:
    """Handle smart commands like 'add one more', 'cancel last', etc."""
    if "add one more" in lower_text:
        ok, msg = order_service.add_one_more(order)
        order_service.save_order(table_number, order)
        return {"reply_text": msg, "audio_path": "", "session_end": False}
    if "cancel last" in lower_text or "remove last" in lower_text:
        ok, msg = order_service.cancel_last_item(order)
        order_service.save_order(table_number, order)
        return {"reply_text": msg, "audio_path": "", "session_end": False}
    if "reduce one" in lower_text or "minus one" in lower_text:
        ok, msg = order_service.reduce_one(order)
        order_service.save_order(table_number, order)
        return {"reply_text": msg, "audio_path": "", "session_end": False}
    return None


# Max conversation turns to send to the model so it remembers the full order and context
MAX_CONVERSATION_MESSAGES = 20  # last 10 user + 10 assistant messages


def fetch_gpt_reply(
    system_prompt: dict,
    user_text: str,
    conversation_history: Optional[list] = None,
) -> str:
    """Fetch model reply with full conversation history. Uses JSON mode so output is always valid JSON."""
    history = conversation_history or []
    # Keep last N messages so we stay within context limits
    trimmed = history[-MAX_CONVERSATION_MESSAGES:] if len(history) > MAX_CONVERSATION_MESSAGES else history
    messages = [system_prompt] + trimmed + [{"role": "user", "content": user_text}]
    try:
        completion = openai.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            response_format={"type": "json_object"},
            timeout=OPENAI_REQUEST_TIMEOUT,
        )
        return completion.choices[0].message.content or ""
    except Exception as e:
        err = str(e).lower()
        if "unsupported_format" not in err and "does not support the format" not in err:
            raise
        if not hasattr(openai, "responses"):
            raise
        input_list = [{"role": "system", "content": system_prompt.get("content", "")}] + trimmed + [{"role": "user", "content": user_text}]
        response = openai.responses.create(
            model="gpt-4o-mini",
            input=input_list,
            timeout=OPENAI_REQUEST_TIMEOUT,
        )
        if getattr(response, "output_text", None):
            return response.output_text
        try:
            return response.output[0].content[0].text
        except Exception:
            raise RuntimeError("Empty response from model")


def process_gpt_response(
    user_text: str, order: dict, table_number: int
) -> dict:
    """Process user text through GPT and return response data. Uses full conversation history so the AI remembers the order and prior exchanges."""
    system_prompt = prompts.get_system_prompt(order)
    history = order.get("conversation_history") or []
    raw_reply = fetch_gpt_reply(system_prompt, user_text, conversation_history=history)
    try:
        data = helpers.safe_json_parse(raw_reply or "")
        if not isinstance(data, dict):
            data = {"spoken_text": str(data) if data else "How may I help you?", "actions": []}
    except json.JSONDecodeError as e:
        helpers.log(f"⚠️ GPT returned invalid JSON, using fallback: {e}")
        # If GPT returned plain text (e.g. suggestions) instead of JSON, use it as the reply
        raw_stripped = (raw_reply or "").strip()
        if raw_stripped and len(raw_stripped) > 10 and not raw_stripped.startswith("{"):
            data = {"spoken_text": raw_stripped, "actions": []}
        else:
            data = {"spoken_text": "Sorry, I didn't catch that. Could you please repeat your order?", "actions": []}

    session_end = False
    spoken = (data.get("spoken_text") or "").strip()
    actions = data.get("actions")
    if not isinstance(actions, list):
        actions = []
    for action in actions:
        if not isinstance(action, dict):
            continue
        if action.get("type") == "add":
            item_name = action.get("item") or ""
            if not item_name:
                continue
            qty = menu_helpers.normalize_quantity(action.get("quantity"))

            if not menu_helpers.is_item_in_menu(item_name):
                spoken += "\nSorry, we don't have that item on the menu."
                continue
            if not menu_helpers.is_time_available(item_name):
                window = menu_helpers.format_item_available_time(item_name)
                if window:
                    spoken += f"\n{item_name} is available only during {window}."
                else:
                    spoken += f"\n{item_name} is available only during its serving hours."
                continue
            if not menu_helpers.has_stock(item_name, qty):
                spoken += f"\nSorry, {item_name} is currently out of stock."
                continue

            order["items"].setdefault(item_name, 0)
            order["items"][item_name] += qty
            menu_helpers.reduce_stock(item_name, qty)
            order["last_item"] = item_name
        elif action.get("type") == "remove":
            order["items"].pop(action.get("item"), None)
        elif action.get("type") == "bill":
            total = sum(
                menu_helpers.get_item_price(i) * q
                for i, q in order["items"].items()
                if menu_helpers.get_item_price(i)
            )
            spoken += f"\nYour total is ₹{total}. Thank you for dining with us."
            session_end = True

    if session_end:
        order_service.delete_order(table_number)
    else:
        # Append this turn to conversation history so the AI remembers everything about the order
        new_turn = [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": spoken.strip()},
        ]
        order["conversation_history"] = (order.get("conversation_history") or []) + new_turn
        if len(order["conversation_history"]) > MAX_CONVERSATION_MESSAGES:
            order["conversation_history"] = order["conversation_history"][-MAX_CONVERSATION_MESSAGES:]
        order_service.save_order(table_number, order)

    spoken_text = spoken.strip()
    audio_path = generate_tts_file(spoken_text)

    return {
        "reply_text": spoken_text,
        "audio_path": audio_path,
        "session_end": session_end,
        "transcript": user_text,
    }


def _resolve_response_language(
    selected_language: Optional[str], order_language: Optional[str], transcript: str
) -> str:
    """Reply in the same language the user is speaking. Prefer explicit selected_language
    (e.g. MAYA_LANGUAGE=banglish) so Bengali speakers get Bengali replies even when
    Whisper transcribes in Devanagari and we would otherwise detect 'hindi'."""
    normalized = (selected_language or "").lower().strip()
    if normalized in ("english", "bengali", "hindi", "hinglish", "banglish"):
        # Explicit client preference (e.g. banglish): use it so Bengali speech gets Bengali reply
        return normalized

    transcript_clean = (transcript or "").strip()
    detected = helpers.detect_language(transcript_clean) if transcript_clean else None
    if detected and detected in ("english", "bengali", "hindi", "hinglish", "banglish"):
        return detected

    if order_language:
        ol = order_language.lower().strip()
        if ol in ("english", "bengali", "hindi", "hinglish", "banglish"):
            return ol
    return "english"


def process_voice_input(
    audio_data: bytes,
    table_number: int,
    selected_language: str = "english",
    mime_type: Optional[str] = None,
    filename: Optional[str] = None,
) -> dict:
    """Main processing: transcription, language detection, smart commands or GPT. Supports English, Bengali, Hindi."""
    min_audio_size = 8000
    if len(audio_data) < min_audio_size:
        helpers.log(f"⚠️ Audio too small ({len(audio_data)} bytes), skipping transcription")
        return {"reply_text": "", "audio_path": "", "session_end": False, "transcript": ""}

    # Transcribe with hint from selected language for better accuracy
    user_text = transcribe_audio(
        audio_data,
        mime_type=mime_type,
        filename=filename,
        language_hint=selected_language or "english",
    )
    # Whisper often hallucinates phrases like "Thanks for watching." on silence — treat as no speech
    if _is_whisper_silence_hallucination(user_text):
        helpers.log(f"🎧 TRANSCRIPTION: [silence/hallucination ignored] \"{user_text}\"")
        return {"reply_text": "", "audio_path": "", "session_end": False, "transcript": ""}
    helpers.log(f"🎧 TRANSCRIPTION: {user_text}")

    order = order_service.load_order(table_number)
    response_language = _resolve_response_language(
        selected_language, order.get("language"), user_text
    )
    order["language"] = response_language

    # Smart commands only match English phrases; keep in English
    smart_response = handle_smart_commands(user_text.lower(), order, table_number)
    if smart_response:
        smart_response["transcript"] = user_text
        return smart_response

    return process_gpt_response(user_text, order, table_number)
