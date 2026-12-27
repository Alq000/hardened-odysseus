#!/usr/bin/env python3
"""Command-line to-do list app.

Usage:
    python3 todo.py add TEXT    add a new item
    python3 todo.py list        show all items
    python3 todo.py done N      mark item N as done
    python3 todo.py remove N    delete item N

Items are stored in todo.json next to this script, so they survive
between runs.
"""

import json
import sys
from pathlib import Path

STORAGE = Path(__file__).resolve().parent / "todo.json"


def load_items():
    if STORAGE.exists():
        try:
            with open(STORAGE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            print(f"warning: could not read {STORAGE}, starting fresh",
                  file=sys.stderr)
    return []


def save_items(items):
    with open(STORAGE, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)


def cmd_add(text):
    if not text.strip():
        sys.exit("usage: python3 todo.py add TEXT")
    items = load_items()
    items.append({"text": text, "done": False})
    save_items(items)
    print(f"Added: {text}")


def cmd_list():
    items = load_items()
    if not items:
        print("No items yet. Add one with: python3 todo.py add TEXT")
        return
    for i, item in enumerate(items, start=1):
        mark = "x" if item.get("done") else " "
        print(f"{i}. [{mark}] {item.get('text', '')}")


def cmd_toggle(args, mark_done):
    if len(args) != 1 or not args[0].isdigit() or int(args[0]) < 1:
        action = "done" if mark_done else "remove"
        sys.exit(f"usage: python3 todo.py {action} N   (N = number shown by list)")
    n = int(args[0])
    items = load_items()
    if n > len(items):
        sys.exit(f"No item number {n}. Run 'python3 todo.py list' to see numbers.")
    item = items[n - 1]
    if mark_done:
        item["done"] = True
        save_items(items)
        print(f"Done: {item['text']}")
    else:
        del items[n - 1]
        save_items(items)
        print(f"Removed: {item['text']}")


def main(argv):
    if len(argv) < 2 or argv[1] == "--help":
        print(__doc__.strip())
        return 0
    cmd, *args = argv[1:]
    if cmd == "add":
        cmd_add(" ".join(args))
    elif cmd == "list":
        cmd_list()
    elif cmd == "done":
        cmd_toggle(args, mark_done=True)
    elif cmd == "remove":
        cmd_toggle(args, mark_done=False)
    else:
        print(__doc__.strip())
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
