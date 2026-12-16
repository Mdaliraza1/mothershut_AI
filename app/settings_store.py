"""Restaurant settings the manager can edit (saved in data/settings.json). Defaults come from .env."""
import json
import os

from filelock import FileLock

from app import events
from app.config import DATA_DIR

SETTINGS_PATH = DATA_DIR / "settings.json"
_LOCK = FileLock(str(DATA_DIR / "settings.lock"))


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_bool(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


def _as_bool(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


DEFAULTS = {
    "restaurant_name": os.getenv("RESTAURANT_NAME", "Mothershut").strip(),
    "tagline": "Fine Indian & Bengali Dining",
    "address": "",
    "phone": "",
    "gstin": "",
    "fssai": "",
    "invoice_prefix": "INV",
    "tables": 12,
    "upi_id": os.getenv("RESTAURANT_UPI_ID", "").strip(),
    # Menu prices INCLUDE GST; this only sets the CGST/SGST split printed on the bill.
    "gst_percent": _env_float("GST_PERCENT", 5.0),
    "service_charge_percent": _env_float("SERVICE_CHARGE_PERCENT", 0.0),
    # Noisy dining room: stricter speech detection, ignore noise/junk turns, no interruptions.
    "noisy_mode": _env_bool("MAYA_NOISY_MODE", "1"),
    # Guests tap the mic for each sentence instead of an open mic (very loud venues).
    "tap_to_talk": _env_bool("MAYA_TAP_TO_TALK"),
}

EDITABLE = {
    "restaurant_name": str, "tagline": str, "address": str, "phone": str, "gstin": str, "fssai": str,
    "invoice_prefix": str, "tables": int, "upi_id": str, "gst_percent": float, "service_charge_percent": float,
    "noisy_mode": _as_bool, "tap_to_talk": _as_bool,
}

_cache: dict | None = None
_mtime = 0.0


def all_settings() -> dict:
    global _cache, _mtime
    mtime = SETTINGS_PATH.stat().st_mtime if SETTINGS_PATH.exists() else 0.0
    if _cache is None or mtime != _mtime:
        saved = {}
        if SETTINGS_PATH.exists():
            try:
                saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                saved = {}
        _cache = {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}
        _mtime = mtime
    return dict(_cache)


def get(key: str):
    return all_settings()[key]


def update(changes: dict) -> dict:
    """Validate and save; unknown keys are ignored."""
    clean = {}
    for key, value in changes.items():
        if key not in EDITABLE:
            continue
        try:
            value = EDITABLE[key](value)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid value for {key}")
        if isinstance(value, str):
            value = value.strip()
        clean[key] = value
    if "tables" in clean and not 1 <= clean["tables"] <= 200:
        raise ValueError("Tables must be between 1 and 200")
    if "gst_percent" in clean and not 0 <= clean["gst_percent"] <= 28:
        raise ValueError("GST must be between 0 and 28%")
    if "service_charge_percent" in clean and not 0 <= clean["service_charge_percent"] <= 20:
        raise ValueError("Service charge must be between 0 and 20%")
    with _LOCK:
        current = {**all_settings(), **clean}
        saved = {k: v for k, v in current.items() if k in DEFAULTS}
        SETTINGS_PATH.write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
    events.bump()
    return all_settings()
