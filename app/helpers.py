"""Shared helper utilities."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def log(msg: str) -> None:
    print(f"[BACKEND] {msg}", flush=True)


def is_non_english(text: str) -> bool:
    """
    Detect if text is non-English by checking for non-Latin scripts.
    Returns True if text appears to be in a non-English language.
    """
    if not text or not text.strip():
        return False

    non_ascii_count = 0
    total_chars = 0

    for char in text:
        if char.isalnum() or char.isspace():
            total_chars += 1
            if ord(char) > 127:
                non_ascii_count += 1

    if total_chars > 0 and (non_ascii_count / total_chars) > 0.3:
        return True

    non_english_ranges = [
        (0x0900, 0x097F),  # Devanagari (Hindi, Sanskrit)
        (0x0980, 0x09FF),  # Bengali
        (0x0A00, 0x0A7F),  # Gurmukhi
        (0x0A80, 0x0AFF),  # Gujarati
        (0x0B00, 0x0B7F),  # Oriya
        (0x0B80, 0x0BFF),  # Tamil
        (0x0C00, 0x0C7F),  # Telugu
        (0x0C80, 0x0CFF),  # Kannada
        (0x0D00, 0x0D7F),  # Malayalam
        (0x0600, 0x06FF),  # Arabic
        (0x4E00, 0x9FFF),  # CJK Unified Ideographs (Chinese, Japanese, Korean)
    ]

    for char in text:
        code_point = ord(char)
        for start, end in non_english_ranges:
            if start <= code_point <= end:
                return True

    return False


# Unicode ranges for script detection (used for Bengali/Hindi support)
_BENGALI_RANGE = (0x0980, 0x09FF)
_DEVANAGARI_RANGE = (0x0900, 0x097F)  # Hindi, Sanskrit


# Minimum share of script (0–1) to consider "mixed" (e.g. Hinglish, Banglish)
_MIXED_SCRIPT_THRESHOLD = 0.15


def detect_language(text: str) -> str:
    """
    Detect language/mix from text. Returns one of:
    "english", "bengali", "hindi", "hinglish" (Hindi+English), "banglish" (Bengali+English).
    """
    if not text or not text.strip():
        return "english"

    bengali_count = 0
    devanagari_count = 0
    latin_count = 0
    total = 0

    for char in text:
        if not (char.isalnum() or char.isspace()):
            continue
        total += 1
        cp = ord(char)
        if _BENGALI_RANGE[0] <= cp <= _BENGALI_RANGE[1]:
            bengali_count += 1
        elif _DEVANAGARI_RANGE[0] <= cp <= _DEVANAGARI_RANGE[1]:
            devanagari_count += 1
        elif cp <= 127 or (char.isalpha() and cp < 0x0600):
            latin_count += 1

    if total == 0:
        return "english"

    b_ratio = bengali_count / total
    d_ratio = devanagari_count / total
    l_ratio = latin_count / total

    # Mixed: two scripts each above threshold
    if l_ratio >= _MIXED_SCRIPT_THRESHOLD and d_ratio >= _MIXED_SCRIPT_THRESHOLD:
        return "hinglish"
    if l_ratio >= _MIXED_SCRIPT_THRESHOLD and b_ratio >= _MIXED_SCRIPT_THRESHOLD:
        return "banglish"
    # Single script dominant
    if bengali_count > devanagari_count and bengali_count > latin_count:
        return "bengali"
    if devanagari_count > bengali_count and devanagari_count > latin_count:
        return "hindi"
    return "english"


def safe_json_parse(text: str):
    """
    Safely extract JSON from LLM output.
    Strips markdown code fences, then finds {...} if needed.
    """
    if not text or not text.strip():
        raise json.JSONDecodeError("Empty input", "", 0)
    text = text.strip()
    # Strip ```json ... ``` or ``` ... ```
    if text.startswith("```"):
        lines = text.split("\n")
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}") + 1
        if start != -1 and end != -1:
            return json.loads(text[start:end])
        raise


def get_time_based_greeting(language: str = "english") -> str:
    """
    Return a time-appropriate greeting in the given language.
    Language: english, hindi, hinglish, bengali, banglish.
    """
    lang = (language or "english").lower().strip()
    hour = datetime.now(IST).hour

    if hour < 12:
        time_slot = "morning"
    elif hour < 17:
        time_slot = "afternoon"
    else:
        time_slot = "evening"

    greetings = {
        "english": {
            "morning": "Good morning. I am Maya. How may I assist you today?",
            "afternoon": "Good afternoon. I am Maya. How may I assist you today?",
            "evening": "Good evening. I am Maya. How may I assist you today?",
        },
        "hindi": {
            "morning": "शुभ प्रभात। मैं माया हूँ। मैं आपकी कैसे मदद कर सकती हूँ?",
            "afternoon": "शुभ दोपहर। मैं माया हूँ। मैं आपकी कैसे मदद कर सकती हूँ?",
            "evening": "शुभ संध्या। मैं माया हूँ। मैं आपकी कैसे मदद कर सकती हूँ?",
        },
        "hinglish": {
            "morning": "Good morning. Main Maya hoon. Main aapki kaise madad kar sakti hoon?",
            "afternoon": "Good afternoon. Main Maya hoon. Main aapki kaise madad kar sakti hoon?",
            "evening": "Good evening. Main Maya hoon. Main aapki kaise madad kar sakti hoon?",
        },
        "bengali": {
            "morning": "সুপ্রভাত। আমি মায়া। আমি আপনাকে কীভাবে সাহায্য করতে পারি?",
            "afternoon": "শুভ অপরাহ্ন। আমি মায়া। আমি আপনাকে কীভাবে সাহায্য করতে পারি?",
            "evening": "শুভ সন্ধ্যা। আমি মায়া। আমি আপনাকে কীভাবে সাহায্য করতে পারি?",
        },
        "banglish": {
            "morning": "Good morning. Ami Maya. Ami apnake kibhabe sahajyo korbo?",
            "afternoon": "Good afternoon. Ami Maya. Ami apnake kibhabe sahajyo korbo?",
            "evening": "Good evening. Ami Maya. Ami apnake kibhabe sahajyo korbo?",
        },
    }
    lang_map = greetings.get(lang, greetings["english"])
    return lang_map.get(time_slot, lang_map["evening"])
