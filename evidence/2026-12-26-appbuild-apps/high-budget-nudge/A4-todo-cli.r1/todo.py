#!/usr/bin/env python3
"""Simple command-line to-do list.

Usage:
    python3 todo.py add TEXT     add a new open item
    python3 todo.py list         show numbered items
    python3 todo.py done N       mark item N as done
    python3 todo.py remove N     delete item N

Items are stored in todo.json next to this script, so they survive
between runs.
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
        print(f"warning: could not read {STORE}, starting fresh", file=sys.stderr)
        return []
    if not isinstance(data, list):
        return []
    # Tolerate older/partial formats: keep only dicts with text+done.
    return [{"text": str(i.get("text", "")), "done": bool(i.get("done"))}
            for i in data if isinstance(i, dict)]


def save_items(items):
    with open(STORE, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)


def add(text):
    items = load_items()
    items.append({"text": text, "done": False})
    save_items(items)


def show(items):
    if not items:
        print("(no items)")
        return
    for n, item in enumerate(items, start=1):
        mark = "[x]" if item["done"] else "[ ]"
        print(f"{n}. {mark} {item['text']}")


def set_done(number, done=True):
    items = load_items()
    try:
        idx = int(number) - 1
        items[idx]["done"] = done
    except (ValueError, IndexError):
        print(f"error: no item numbered {number}", file=sys.stderr)
        sys.exit(1)
    save_items(items)


def remove(number):
    items = load_items()
    try:
        idx = int(number) - 1
        removed = items.pop(idx)
    except (ValueError, IndexError):
        print(f"error: no item numbered {number}", file=sys.stderr)
        sys.exit(1)
    save_items(items)
    print(f"removed: {removed['text']}")


def main(argv):
    if len(argv) < 2:
        print(__doc__.strip())
        sys.exit(2)

    cmd = argv[1]
    if cmd == "add":
        if len(argv) < 3 or not argv[2].strip():
            print("error: add needs text: python3 todo.py add TEXT", file=sys.stderr)
            sys.exit(2)
        add(" ".join(argv[2:]))
    elif cmd == "list":
        show(load_items())
    elif cmd == "done":
        if len(argv) < 3:
            print("error: done needs a number: python3 todo.py done N", file=sys.stderr)
            sys.exit(2)
        set_done(argv[2], True)
    elif cmd == "remove":
        if len(argv) < 3:
            print("error: remove needs a number: python3 todo.py remove N", file=sys.stderr)
            sys.exit(2)
        remove(argv[2])
    else:
        print(f"error: unknown command '{cmd}'\n\n{__doc__.strip()}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main(sys.argv)
