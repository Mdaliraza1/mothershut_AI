#!/usr/bin/env python3
"""
Table Management Script

Run this before starting the client to set the table number:
    python set_table.py 5

Or view active orders:
    python set_table.py --list

Or clear a specific table:
    python set_table.py --clear 5
"""

import sys
from datetime import datetime
from pathlib import Path

from app.config import ORDERS_DIR
from app import order_service

CLIENT_FILE = Path(__file__).resolve().parent / "wake_word_maya.py"


def list_active_orders():
    """List all active orders (schema: items, language, last_item)."""
    if not ORDERS_DIR.exists():
        print("No orders directory found.")
        return

    order_files = list(ORDERS_DIR.glob("table_*.json"))
    if not order_files:
        print("No active orders.")
        return

    print("\n" + "=" * 60)
    print("           📊 ACTIVE ORDERS")
    print("=" * 60 + "\n")

    for order_file in sorted(order_files):
        try:
            table_num = order_file.stem.replace("table_", "")
            table_int = int(table_num)
            data = order_service.load_order(table_int)

            items = data.get("items", {})
            language = data.get("language", "english")
            last_item = data.get("last_item") or "—"
            try:
                updated = order_file.stat().st_mtime
                updated_str = datetime.fromtimestamp(updated).strftime("%Y-%m-%d %H:%M")
            except OSError:
                updated_str = "N/A"

            total_items = sum(items.values())
            lines = [f"   {qty}× {name}" for name, qty in items.items()]

            print(f"🪑 Table {table_int}")
            print(f"   Language: {language}")
            print(f"   Items: {total_items} total")
            print(f"   Last item: {last_item}")
            print(f"   Last update: {updated_str}")
            if lines:
                for line in lines[:10]:
                    print(line)
                if len(lines) > 10:
                    print(f"   ... and {len(lines) - 10} more")
            print()
        except Exception as e:
            print(f"Error reading {order_file.name}: {e}")

def clear_table(table_number):
    """Clear order for a specific table (uses order_service so one source of truth)."""
    if order_service.order_path(table_number).exists():
        order_service.delete_order(table_number)
        print(f"✅ Cleared order for Table {table_number}")
    else:
        print(f"❌ No active order for Table {table_number}")

def set_table_number(table_number):
    """Update the TABLE_NUMBER in wake_word_maya.py"""
    if not CLIENT_FILE.exists():
        print(f"Error: {CLIENT_FILE} not found")
        return False
    
    try:
        with open(CLIENT_FILE, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        
        for i, line in enumerate(lines):
            if line.strip().startswith("TABLE_NUMBER = "):
                lines[i] = f"TABLE_NUMBER = {table_number}  # Default to table {table_number}\n"
                break
        
        with open(CLIENT_FILE, 'w', encoding='utf-8') as f:
            f.writelines(lines)
        
        print(f"✅ Set TABLE_NUMBER to {table_number}")
        print(f"   Run: python app/wake_word_maya.py")
        return True
    except Exception as e:
        print(f"Error updating file: {e}")
        return False

def main():
    if len(sys.argv) < 2:
        print("Usage:")
        print("  Set table:   python set_table.py <number>")
        print("  List orders: python set_table.py --list")
        print("  Clear table: python set_table.py --clear <number>")
        sys.exit(1)
    
    arg = sys.argv[1]
    
    if arg == "--list":
        list_active_orders()
    elif arg == "--clear":
        if len(sys.argv) < 3:
            print("Error: Provide table number to clear")
            sys.exit(1)
        clear_table(int(sys.argv[2]))
    else:
        try:
            table_num = int(arg)
            if 1 <= table_num <= 100:
                set_table_number(table_num)
            else:
                print("Error: Table number must be between 1 and 100")
        except ValueError:
            print("Error: Invalid table number")

if __name__ == "__main__":
    main()
