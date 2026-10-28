"""Bills, tax invoices, payment records, UPI links, and the daily sales report.

Menu prices are INCLUSIVE of GST: the bill shows the GST contained in the total, it never adds it.
The bill shown at the table is a preview; the sequential tax-invoice number is assigned only when
the bill is paid, so invoice numbers have no gaps (GST rules require a continuous series).
"""
import json
import math
from collections import Counter
from datetime import date, datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

from filelock import FileLock

from app import events, menu_helpers, settings_store
from app.config import DATA_DIR, ORDERS_DIR
from app.helpers import log

IST = ZoneInfo("Asia/Kolkata")

BILLS_DIR = ORDERS_DIR / "bills"
INVOICE_COUNTER = DATA_DIR / "invoice_counter.json"
_INVOICE_LOCK = FileLock(str(DATA_DIR / "invoice_counter.lock"))
_BILLS_LOCK = FileLock(str(ORDERS_DIR / "bills.lock"))

PAYMENT_METHODS = ("cash", "card", "upi")


def _now() -> datetime:
    return datetime.now(IST)


def restaurant_name() -> str:
    return settings_store.get("restaurant_name")


def upi_id() -> str:
    return settings_store.get("upi_id")


def party_summary(party: dict | None) -> str:
    """'Rahul · 4 guests (2 adults, 1 senior, 1 kid)' from whatever is known."""
    party = party or {}
    counts = [(party.get("adults") or 0, "adult"), (party.get("seniors") or 0, "senior"), (party.get("kids") or 0, "kid")]
    total = sum(n for n, _ in counts)
    parts = []
    if party.get("name"):
        parts.append(party["name"])
    if total:
        detail = ", ".join(f"{n} {label}{'s' if n > 1 else ''}" for n, label in counts if n)
        parts.append(f"{total} guest{'s' if total > 1 else ''} ({detail})")
    return " · ".join(parts)


def compute_bill(order: dict, table: int) -> dict:
    """Itemized bill; GST is already inside the prices, so it is extracted for display, not added."""
    cfg = settings_store.all_settings()
    gst_percent, service_percent = cfg["gst_percent"], cfg["service_charge_percent"]
    notes = order.get("notes") or {}
    lines = []
    for item, qty in order.get("items", {}).items():
        rate = menu_helpers.get_item_price(item) or 0
        lines.append({"item": item, "qty": qty, "rate": rate, "amount": rate * qty, "notes": notes.get(item, "")})
    subtotal = round(sum(line["amount"] for line in lines), 2)
    service = round(subtotal * service_percent / 100, 2)
    total = subtotal + service
    taxable_value = round(total * 100 / (100 + gst_percent), 2)
    gst = round(total - taxable_value, 2)
    cgst = round(gst / 2, 2)
    grand_total = int(round(total))
    party = order.get("party") or {}
    now = _now()
    return {
        "bill_no": f"T{table}-{now.strftime('%Y%m%d-%H%M%S')}",
        "invoice_no": None,
        "table": table,
        "session": order.get("session_id"),
        "guest": party_summary(party),
        "covers": sum(party.get(k) or 0 for k in ("adults", "seniors", "kids")),
        "created_at": now.isoformat(timespec="seconds"),
        "restaurant": {k: cfg[k] for k in ("restaurant_name", "address", "phone", "gstin", "fssai")},
        "lines": lines,
        "subtotal": subtotal,
        "service_charge_percent": service_percent,
        "service_charge": service,
        "gst_percent": gst_percent,
        "tax_inclusive": True,
        "taxable_value": taxable_value,
        "cgst": cgst,
        "sgst": round(gst - cgst, 2),
        "round_off": round(grand_total - total, 2),
        "grand_total": grand_total,
    }


def format_bill(bill: dict) -> str:
    width = 46
    r = bill.get("restaurant") or {"restaurant_name": restaurant_name()}
    out = ["=" * width, r["restaurant_name"].center(width)]
    for key, label in (("address", ""), ("phone", "Ph: "), ("gstin", "GSTIN: "), ("fssai", "FSSAI: ")):
        if r.get(key):
            out.append(f"{label}{r[key]}".center(width))
    out += [
        "-" * width,
        "TAX INVOICE" .center(width) if bill.get("invoice_no") else "BILL".center(width),
        *([f"Invoice: {bill['invoice_no']}"] if bill.get("invoice_no") else []),
        f"Bill: {bill['bill_no']}   Table: {bill['table']}",
        f"Date: {bill['created_at'].replace('T', ' ')[:16]}",
        *([f"Guest: {bill['guest']}"] if bill.get("guest") else []),
        "-" * width,
        f"{'Item':<26}{'Qty':>4}{'Rate':>7}{'Amt':>9}",
        "-" * width,
    ]
    for line in bill["lines"]:
        out.append(f"{line['item'][:26]:<26}{line['qty']:>4}{line['rate']:>7}{line['amount']:>9.2f}")
        if line["notes"]:
            out.append(f"  ({line['notes'][:40]})")
    out.append("-" * width)
    out.append(f"{'Subtotal':<37}{bill['subtotal']:>9.2f}")
    if bill["service_charge"]:
        out.append(f"{'Service charge ' + str(bill['service_charge_percent']) + '%':<37}{bill['service_charge']:>9.2f}")
    if bill["round_off"]:
        out.append(f"{'Round off':<37}{bill['round_off']:>9.2f}")
    out.append("=" * width)
    out.append(f"{'GRAND TOTAL (Rs.)':<37}{bill['grand_total']:>9}")
    out.append("=" * width)
    half = bill["gst_percent"] / 2
    out.append("Prices are inclusive of GST. Total includes:")
    out.append(f"{'  Taxable value':<37}{bill.get('taxable_value', bill['grand_total'] - bill['cgst'] - bill['sgst']):>9.2f}")
    out.append(f"{'  CGST ' + str(half) + '%':<37}{bill['cgst']:>9.2f}")
    out.append(f"{'  SGST ' + str(half) + '%':<37}{bill['sgst']:>9.2f}")
    payment = bill.get("payment") or {}
    if payment.get("status") == "paid":
        out.append("-" * width)
        out.append(f"Paid by {payment['method'].upper()}" + (f", split {payment['split_ways']} ways" if payment.get("split_ways", 1) > 1 else ""))
    if bill.get("void"):
        out.append(f"*** VOID: {bill['void']['reason']} ***")
    out.append("Thank you! Visit again.".center(width))
    return "\n".join(out)


def _financial_year(d: date) -> str:
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def next_invoice_no() -> str:
    """Sequential per financial year, e.g. INV/2026-27/00042. Only called once a bill is paid."""
    fy = _financial_year(_now().date())
    with _INVOICE_LOCK:
        counters = json.loads(INVOICE_COUNTER.read_text(encoding="utf-8")) if INVOICE_COUNTER.exists() else {}
        counters[fy] = counters.get(fy, 0) + 1
        INVOICE_COUNTER.write_text(json.dumps(counters, indent=2), encoding="utf-8")
    prefix = settings_store.get("invoice_prefix") or "INV"
    return f"{prefix}/{fy}/{counters[fy]:05d}"


def save_bill(bill: dict, payment: dict | None = None) -> dict:
    """Write the bill as JSON + printable text. On payment, assigns the invoice number and records the payment."""
    BILLS_DIR.mkdir(parents=True, exist_ok=True)
    record = dict(bill, payment=payment)
    if payment and payment.get("status") == "paid" and not record.get("invoice_no"):
        record["invoice_no"] = next_invoice_no()
    with _BILLS_LOCK:
        (BILLS_DIR / f"{bill['bill_no']}.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        (BILLS_DIR / f"{bill['bill_no']}.txt").write_text(format_bill(record), encoding="utf-8")
    events.bump()
    return record


def show_bill(bill: dict) -> None:
    """Print the bill to the server console (the table screen shows it too)."""
    print("\n" + format_bill(bill) + "\n", flush=True)


def get_bill_record(bill_no: str) -> dict | None:
    if "/" in bill_no or "\\" in bill_no:
        return None
    path = BILLS_DIR / f"{bill_no}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def paid_bills(day: date) -> list[dict]:
    """Settled bills (including voided ones) paid on the given day, newest first."""
    out = []
    if BILLS_DIR.exists():
        prefix = day.isoformat()
        for path in BILLS_DIR.glob("*.json"):
            try:
                b = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            p = b.get("payment") or {}
            if p.get("status") == "paid" and p.get("paid_at", "").startswith(prefix):
                out.append(b)
    out.sort(key=lambda b: b["payment"]["paid_at"], reverse=True)
    return out


def void_bill(bill_no: str, reason: str) -> dict:
    """Cancel a settled bill (e.g. refunded). It stays in the records, marked void, and drops out of sales."""
    record = get_bill_record(bill_no)
    if not record or (record.get("payment") or {}).get("status") != "paid":
        raise ValueError("Only paid bills can be voided")
    if not reason.strip():
        raise ValueError("A reason is required")
    record["void"] = {"reason": reason.strip(), "at": _now().isoformat(timespec="seconds")}
    with _BILLS_LOCK:
        (BILLS_DIR / f"{bill_no}.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
        (BILLS_DIR / f"{bill_no}.txt").write_text(format_bill(record), encoding="utf-8")
    events.bump()
    log(f"[BILL] {record.get('invoice_no') or bill_no} voided: {reason}")
    return record


def daily_report(day: date) -> dict:
    bills = paid_bills(day)
    valid = [b for b in bills if not b.get("void")]
    voided = [b for b in bills if b.get("void")]
    by_method = Counter()
    dish_qty, dish_revenue = Counter(), Counter()
    by_hour = Counter()
    for b in valid:
        by_method[b["payment"]["method"]] += b["grand_total"]
        by_hour[b["payment"]["paid_at"][11:13]] += b["grand_total"]
        for line in b["lines"]:
            dish_qty[line["item"]] += line["qty"]
            dish_revenue[line["item"]] += line["amount"]
    sales = sum(b["grand_total"] for b in valid)
    covers = sum(b.get("covers") or 0 for b in valid)
    return {
        "date": day.isoformat(),
        "bills": len(valid),
        "sales": sales,
        # Bills from before GST-inclusive pricing have no taxable_value; derive it.
        "taxable_value": round(sum(b.get("taxable_value", b["grand_total"] - b.get("cgst", 0) - b.get("sgst", 0)) for b in valid), 2),
        "cgst": round(sum(b.get("cgst", 0) for b in valid), 2),
        "sgst": round(sum(b.get("sgst", 0) for b in valid), 2),
        "service_charge": round(sum(b.get("service_charge", 0) for b in valid), 2),
        "covers": covers,
        "average_bill": round(sales / len(valid)) if valid else 0,
        "per_cover": round(sales / covers) if covers else 0,
        "by_method": {m: by_method.get(m, 0) for m in PAYMENT_METHODS},
        "by_hour": dict(sorted(by_hour.items())),
        "top_dishes": [{"item": i, "qty": q, "revenue": dish_revenue[i]} for i, q in dish_qty.most_common(10)],
        "voids": {"count": len(voided), "amount": sum(b["grand_total"] for b in voided)},
    }


def split_amount(total: int, ways: int) -> int:
    return math.ceil(total / max(1, ways))


def upi_link(amount: int, note: str) -> str:
    return (
        f"upi://pay?pa={quote(upi_id(), safe='@.')}&pn={quote(restaurant_name())}"
        f"&am={amount:.2f}&cu=INR&tn={quote(note)}"
    )


def show_upi_qr(amount: int, bill_no: str) -> str | None:
    """Print a scannable UPI QR for the amount (terminal waiter). Returns the link, or None if UPI is not configured."""
    if not upi_id():
        return None
    link = upi_link(amount, f"Bill {bill_no}")
    try:
        import qrcode
        qr = qrcode.QRCode(border=1)
        qr.add_data(link)
        qr.make(fit=True)
        print(f"\nScan to pay Rs.{amount} via UPI:", flush=True)
        qr.print_ascii(invert=True)
    except ImportError:
        log("qrcode not installed (pip install qrcode[pil]); showing UPI link only.")
    print(f"UPI link: {link}\n", flush=True)
    return link
