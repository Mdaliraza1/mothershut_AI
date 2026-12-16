"""PIN checks for the staff-side screens. Leave a PIN empty in .env to keep those screens open (demo)."""
import os

from fastapi import HTTPException, Request

# Kitchen, floor staff and reception.
STAFF_PIN = os.getenv("STAFF_PIN", "").strip()
# Manager back office (menu, sales, settings). Falls back to the staff PIN.
MANAGER_PIN = os.getenv("MANAGER_PIN", "").strip()


def _pin(request: Request) -> str:
    # Live-update connections (EventSource) can't send headers, so they rely on a cookie set by the page.
    # (Not a query parameter: those end up in server access logs.)
    return request.headers.get("X-Staff-Pin") or request.cookies.get("staffPin", "")


def require_staff(request: Request) -> None:
    pin = _pin(request)
    if STAFF_PIN and pin not in (STAFF_PIN, MANAGER_PIN or STAFF_PIN):
        raise HTTPException(401, "Staff PIN required")


def require_manager(request: Request) -> None:
    expected = MANAGER_PIN or STAFF_PIN
    if expected and _pin(request) != expected:
        raise HTTPException(401, "Manager PIN required")
