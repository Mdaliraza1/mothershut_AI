"""Application configuration and constants."""
import os
from pathlib import Path

from dotenv import load_dotenv
import openai

from app import menu

load_dotenv()

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    raise RuntimeError("OPENAI_API_KEY missing")

openai.api_key = OPENAI_API_KEY

BASE_DIR = Path(__file__).resolve().parent.parent
ORDERS_DIR = BASE_DIR / "orders"
ORDERS_DIR.mkdir(parents=True, exist_ok=True)

SESSION_END_MARKER = "##SESSION_END##"
VOICE = "nova"
WS_CHUNK_TIMEOUT = 15.0
WS_RECORDING_MAX_SECONDS = 60.0
# Max time for full pipeline (Whisper + GPT + TTS). Prevents stuck requests when API hangs.
VOICE_PROCESS_TIMEOUT = 120.0
# Timeout for each OpenAI API call (transcribe, chat, TTS) so one slow call doesn't block forever.
OPENAI_REQUEST_TIMEOUT = 90.0

MENU = menu.MENU
WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
