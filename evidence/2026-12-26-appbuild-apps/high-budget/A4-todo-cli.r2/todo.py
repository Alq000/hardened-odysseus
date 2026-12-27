#!/usr/bin/env python3
"""Simple command-line to-do list.

Usage:
  python3 todo.py add TEXT    add a new open item
  python3 todo.py list        show all items with numbers
  python3 todo.py done N      mark item number N as done
  python3 todo.py remove N    remove item number N

Items are stored in todo.json next to this script, so they survive
between runs. Numbers shown by `list` are 1-based and refer to the
current listing.
"""

import json
import os
import sys

STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "todo.json")


def load_items():
    """Return the saved list of items: {'text': str, 'done': bool} dicts."""
    try:
        with open(STORE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return []
    except (json.JSONDecodeError, OSError) as exc:
        sys.exit(f"error: cannot read {STORE}: {exc}")
    if not isinstance(data, list):
        sys.exit(f"error: {STORE} has an unexpected format")
    # Keep only well-formed entries.
    return [item for item in data if isinstance(item, dict) and "text" in item]


def save_items(items):
    try:
        with open(STORE, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
    except OSError as exc:
        sys.exit(f"error: cannot write {STORE}: {exc}")


def parse_number(arg, max_n):
    try:
        n = int(arg)
    except ValueError:
        sys.exit(f"error: '{arg}' is not a number")
    if not 1 <= n <= max_n:
        sys.exit(f"error: no item number {n} (valid range: 1-{max_n})")
    return n


def cmd_add(args):
    text = " ".join(args).strip()
    if not text:
        sys.exit("error: usage: python3 todo.py add TEXT")
    items = load_items()
    items.append({"text": text, "done": False})
    save_items(items)
    print(f"Added {len(items)}: {text}")


def cmd_list():
    items = load_items()
    if not items:
        print("No items.")
        return
    for i, item in enumerate(items, start=1):
        mark = "x" if item.get("done") else " "
        print(f"{i}. [{mark}] {item['text']}")


def cmd_done(arg):
    items = load_items()
    n = parse_number(arg, len(items))
    items[n - 1]["done"] = True
    save_items(items)
    print(f"Done: {items[n - 1]['text']}")


def cmd_remove(arg):
    items = load_items()
    n = parse_number(arg, len(items))
    removed = items.pop(n - 1)
    save_items(items)
    print(f"Removed: {removed['text']}")


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__.strip())
        sys.exit(1)
    command = args[0].lower()
    if command == "add":
        cmd_add(args[1:])
    elif command == "list":
        cmd_list()
    elif command == "done":
        cmd_done(args[1] if len(args) > 1 else "")
    elif command == "remove":
        cmd_remove(args[1] if len(args) > 1 else "")
    else:
        print(f"error: unknown command '{args[0]}'\n\n{__doc__.strip()}")
        sys.exit(1)


if __name__ == "__main__":
    main()
