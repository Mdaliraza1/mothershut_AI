# Maya — AI Waiter

Maya is a voice AI waiter for restaurants. Guests talk to her on a tablet at the table, in English, Hindi, Bengali, Hinglish or Banglish. She welcomes the table, recommends dishes with photos, takes the order with special requests, sends it to the kitchen, calls staff when needed, handles complaints, shows the bill and takes payment.

Around Maya there's a complete restaurant system: kitchen display, floor staff screen, reception (host stand) and a manager back office.

## Screens

Open `/` for links to everything.

| URL | Who | What it does |
|---|---|---|
| `/table?table=5` | Guests (tablet on the table) | Talk to Maya, dish photos, live order with kitchen status, menu, call staff, bill & payment |
| `/kitchen` | Kitchen | Tickets New → Cooking → Ready; **Stock** switches; ✕ "can't make this" on any dish; message a table |
| `/staff` | Floor staff (phone) | Water, cleaning, manager, complaints, food to serve, payments to collect and confirm |
| `/reception` | Host stand | Floor map with live status; seat guests; waiting list; take payment; print bill; move or clear a table |
| `/manager` | Owner / manager | Daily sales & GST, bills (view, print, void), menu & prices & stock & allergens, settings |
| `/setup` | Staff, once per tablet | Locks a tablet to its table so guests can't switch tables |

The kitchen, staff and reception screens use `STAFF_PIN`; the manager uses `MANAGER_PIN`. The kitchen and staff screens chime on new items (tap **Enable sound** once).

## Setup

Requires Python 3.11+.

```bash
pip install -r requirements.txt
cp .env.example .env        # then put your OpenAI key in .env
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Then open `http://localhost:8000/`. On the manager page, set the GSTIN, address, FSSAI number, invoice prefix and number of tables before going live.

**Tablets and phones need HTTPS** for the microphone. Browsers only allow the mic on `https://` or `localhost`. For a demo, run `cloudflared tunnel --url http://localhost:8000` and open the `https://…` link. In production, put the app behind a reverse proxy with a TLS certificate.

To prepare a tablet: open `/setup` on it, enter the staff PIN, and choose its table.

## How a meal flows

1. **Arrival.** Reception seats the guests (or they sit down), optionally from the waiting list. Maya greets the table, asks their name and how many are dining (including seniors and kids), and tailors suggestions to the group.
2. **Ordering.** Maya suggests dishes course by course, and photos appear as she names them. She notes spice levels and special requests, and gives allergen information from the menu. If a dish has no allergen data, she checks with staff rather than guess. She only adds a dish once the guest has clearly chosen it.
3. **Kitchen.** She reads new items back and, on "yes", sends them to the kitchen. The kitchen moves them through *New → Cooking → Ready*. "Ready" asks floor staff to serve, and the guest's screen shows "On its way".
4. **Kitchen problems.**
   - **Can't make a dish:** the kitchen taps ✕ on it. The dish comes off the order and bill, can be switched out of stock for everyone, and Maya apologises and suggests an alternative.
   - **Ran out:** the kitchen flips the dish to *Out of stock* in **Stock**. Maya stops offering it and the menu greys it out.
   - **Message a table:** the kitchen can send a message such as "10 more minutes", which Maya relays.
5. **During the meal.** Guests can ask Maya or tap **Call staff** for water, cleaning or the manager.
   - **"How long?"** gets an honest estimate. If a dish is overdue, staff are asked to chase it.
   - **Complaints:** Maya can ask the kitchen for a remake, take the dish off the bill, or call the manager.
   - **Cancelling:** dishes being cooked can't be cancelled.
6. **Bill & payment.** Maya offers dessert once, then shows an itemised bill with GST included and asks for cash, card or UPI, with an equal split if asked.
   - **UPI:** the screen shows a QR code. The guest taps *I've paid*, and staff can verify it on their screen.
   - **Cash and card:** staff are called to the table. **Only staff can confirm these**, on the staff screen or at reception. Guests can't close the table themselves.
   - **On payment:** the bill gets a sequential **tax invoice number** (e.g. `INV/2026-27/00042`), the table frees up, and the bill is saved and appears in the manager's sales.

Every conversation is saved to `orders/conversations/` (guest, Maya, and every action) for review.

## Noise

By default Maya uses the browser's echo cancellation and noise suppression, OpenAI's noise reduction and meaning-based turn detection. She also asks the guest to repeat anything she didn't catch.

For loud dining rooms, switch on **Noisy dining room mode** in *Manager > Settings*:
- Quieter background voices don't count as the guest speaking.
- Stray sounds and chatter (empty, filler or foreign-script transcripts) are ignored before Maya replies.
- Background noise can't cut her off mid-sentence.

**Tap-to-talk** makes guests tap the mic for each sentence, for very loud venues. The biggest single improvement is hardware: a beamforming speakerphone at each table (e.g. Jabra Speak).

## Configuration

`.env` (see [.env.example](.env.example)) holds secrets and starting values. Everything restaurant-specific is then edited on the manager page and saved in `data/`:

| Setting | Where | Notes |
|---|---|---|
| `OPENAI_API_KEY` | `.env` | Required; account needs credits. Voice uses `gpt-realtime`. |
| `STAFF_PIN`, `MANAGER_PIN` | `.env` | Empty = open (demo only). |
| `MAYA_VOICE` | `.env` | `marin` (default), `cedar`, `coral`, … The Indian accent comes from Maya's instructions. |
| Name, tagline, address, phone, GSTIN, FSSAI | Manager › Settings | Printed on bills and invoices. |
| Invoice prefix, number of tables, UPI ID | Manager › Settings | UPI ID enables the payment QR. |
| GST % | Manager › Settings | Menu prices **include** GST; this only sets the CGST/SGST split shown. Restaurants are normally 5%. |
| Service charge % | Manager › Settings | Optional, added on top. |
| Menu, prices, serving times, allergens, daily limits, stock | Manager › Menu & stock | Live for every table immediately. The base menu is [app/menu.py](app/menu.py); changes layer on top. |

## Project layout

```
app/
  waiter.py          Maya's brain: instructions, tools, tool execution (shared by web and terminal)
  floor.py           Kitchen tickets and staff requests
  tables.py          Floor overview, kitchen notices, reject item, move/clear table, waiting list
  billing.py         Bills (GST-inclusive), tax invoice numbers, payment records, daily report, UPI
  menu_store.py      Live menu: edits, out-of-stock switches, daily limits (data/menu_state.json)
  settings_store.py  Restaurant settings (data/settings.json)
  order_service.py   Per-table order storage
  dish_catalog.py    Dish photos/descriptions for the screens
  table_routes.py    Table, kitchen and staff screens + APIs
  ops_routes.py      Home, tablet setup, reception, kitchen stock, manager + APIs
  auth.py            Staff / manager PINs
  menu.py            Base menu
templates/, static/  Screens (no build step)
realtime/realtime.py Terminal version: "Hey Maya" wake word, laptop mic/speaker (same brain)
scripts/
  smoke_test.py            Offline end-to-end test of everything (free; restores data afterwards)
  simulate_conversation.py Full scripted meal against the real model (text mode, uses credits)
  generate_dish_assets.py  Dish descriptions and photos (uses credits; resumable)
orders/              Live data: orders, bills, kitchen tickets, staff requests, transcripts
data/                Restaurant state: settings, menu changes, invoice counter, waiting list — back this up
legacy/              The old push-to-talk version, kept for reference only; safe to delete
```

## Checks before a demo

```bash
python scripts/smoke_test.py              # must print "All checks passed."
python scripts/simulate_conversation.py   # read through Maya's replies
```

## Known limitations

- **UPI payments aren't verified automatically.** Staff should check the payment arrived; a payment-gateway webhook would remove this step.
- **Data is stored as JSON files** (`orders/`, `data/`). That suits one outlet on one server; use a database for multiple outlets.
- **Reservations aren't built.** The waiting list covers walk-ins.
- **Screen text is in English.** Maya herself speaks all five languages.
- **Tablet lock is per browser.** It stops casual table switching, not a determined user. The table APIs themselves are open on the restaurant network.
