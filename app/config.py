"""Application configuration and constants."""
import os
from pathlib import Path

from dotenv import load_dotenv

from app import menu

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
if not OPENAI_API_KEY:
    raise RuntimeError("OPENAI_API_KEY missing")

# Runtime data: live orders, bills, kitchen tickets, staff requests, transcripts.
ORDERS_DIR = BASE_DIR / "orders"
ORDERS_DIR.mkdir(parents=True, exist_ok=True)
# Restaurant state the manager edits: settings, menu changes, stock, invoice counter, waitlist.
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

MENU = menu.MENU
WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
