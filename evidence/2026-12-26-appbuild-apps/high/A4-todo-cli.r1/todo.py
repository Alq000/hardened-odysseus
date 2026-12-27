#!/usr/bin/env python3
"""Simple command-line to-do list.

Usage:
    python3 todo.py add TEXT     add a new item
    python3 todo.py list         show all items
    python3 todo.py done N       mark item N as done
    python3 todo.py remove N     remove item N
"""

import json
import sys
from pathlib import Path

STORE = Path(__file__).resolve().parent / "todo.json"


def load_items():
    if STORE.exists():
        try:
            with STORE.open("r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return []


def save_items(items):
    with STORE.open("w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def cmd_add(args):
    items = load_items()
    items.append({"text": " ".join(args), "done": False})
    save_items(items)
    print(f"Added #{len(items)}: {items[-1]['text']}")


def cmd_list(args):
    items = load_items()
    if not items:
        print("No items. Add one with: python3 todo.py add TEXT")
        return
    for i, item in enumerate(items, start=1):
        mark = "x" if item.get("done") else " "
        print(f"{i}. [{mark}] {item.get('text', '')}")


def valid_index(args, items):
    if len(args) < 1 or not args[0].isdigit():
        print("Usage: python3 todo.py done N   (N = number shown by list)")
        return None
    n = int(args[0])
    if not 1 <= n <= len(items):
        print(f"Invalid number {n}. You have {len(items)} item(s).")
        return None
    return n


def cmd_done(args):
    items = load_items()
    n = valid_index(args, items)
    if n is None:
        return
    if items[n - 1].get("done"):
        print(f"#{n} is already done.")
        return
    items[n - 1]["done"] = True
    save_items(items)
    print(f"Done #{n}: {items[n - 1]['text']}")


def cmd_remove(args):
    items = load_items()
    n = valid_index(args, items)
    if n is None:
        return
    removed = items.pop(n - 1)
    save_items(items)
    print(f"Removed #{n}: {removed.get('text', '')}")


COMMANDS = {"add": cmd_add, "list": cmd_list, "done": cmd_done, "remove": cmd_remove}


def main():
    args = sys.argv[1:]
    if not args or args[0] not in COMMANDS:
        print(__doc__.strip())
        sys.exit(1)
    if args[0] == "add" and len(args) < 2:
        print("Usage: python3 todo.py add TEXT")
        sys.exit(1)
    COMMANDS[args[0]](args[1:])


if __name__ == "__main__":
    main()
