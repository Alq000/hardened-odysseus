#!/usr/bin/env python3
"""Simple command-line to-do list app.

Usage:
    python3 todo.py add TEXT    - add a new item
    python3 todo.py list        - show all items (numbered)
    python3 todo.py done N      - mark item N as done
    python3 todo.py remove N    - delete item N

Items are stored in todo.json next to this script, so they
survive between runs.
"""

import json
import os
import sys

STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "todo.json")


def load_items():
    if not os.path.exists(STORE):
        return []
    try:
        with open(STORE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        print(f"Warning: could not read {STORE}, starting fresh.", file=sys.stderr)
        return []
    if not isinstance(data, list):
        return []
    # Keep only well-formed entries: {"text": str, "done": bool}
    return [i for i in data if isinstance(i, dict) and isinstance(i.get("text"), str)]


def save_items(items):
    with open(STORE, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def cmd_add(args):
    text = " ".join(args).strip()
    if not text:
        print("Usage: python3 todo.py add TEXT")
        return 1
    items = load_items()
    items.append({"text": text, "done": False})
    save_items(items)
    print(f"Added {len(items)}: {text}")
    return 0


def cmd_list(args):
    items = load_items()
    if not items:
        print("No items.")
        return 0
    for n, item in enumerate(items, start=1):
        mark = "x" if item["done"] else " "
        print(f"{n}. [{mark}] {item['text']}")
    return 0


def cmd_done(args):
    try:
        n = int(args[0])
    except (IndexError, ValueError):
        print("Usage: python3 todo.py done N")
        return 1
    items = load_items()
    if not 1 <= n <= len(items):
        print(f"Error: no item {n} (valid range: 1-{len(items)}).")
        return 1
    items[n - 1]["done"] = True
    save_items(items)
    print(f"Done {n}: {items[n - 1]['text']}")
    return 0


def cmd_remove(args):
    try:
        n = int(args[0])
    except (IndexError, ValueError):
        print("Usage: python3 todo.py remove N")
        return 1
    items = load_items()
    if not 1 <= n <= len(items):
        print(f"Error: no item {n} (valid range: 1-{len(items)}).")
        return 1
    removed = items.pop(n - 1)
    save_items(items)
    print(f"Removed {n}: {removed['text']}")
    return 0


COMMANDS = {"add": cmd_add, "list": cmd_list, "done": cmd_done, "remove": cmd_remove}


def main():
    argv = sys.argv[1:]
    if not argv or argv[0] not in COMMANDS:
        print(__doc__.strip())
        return 1
    return COMMANDS[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main())
