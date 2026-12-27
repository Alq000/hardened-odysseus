#!/usr/bin/env python3
"""Simple command-line to-do list.

Usage:
    python3 todo.py add TEXT    add a new item
    python3 todo.py list        show all items (numbered)
    python3 todo.py done N      mark item N as done
    python3 todo.py remove N    delete item N

Items are stored in todo.json next to this script, so they survive
between runs. The N in done/remove is the number shown by list.
"""

import json
import os
import sys

STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "todo.json")


def load_items():
    try:
        with open(STORE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return []
    except (json.JSONDecodeError, OSError) as exc:
        sys.exit(f"error: could not read {STORE}: {exc}")
    if not isinstance(data, list):
        sys.exit(f"error: {STORE} has unexpected content")
    return data


def save_items(items):
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, STORE)


def print_usage():
    print(__doc__.strip())


def main(argv):
    if len(argv) < 2:
        print_usage()
        return 1
    cmd = argv[1].lower()
    items = load_items()

    if cmd == "add":
        text = " ".join(argv[2:]).strip()
        if not text:
            print("usage: python3 todo.py add TEXT")
            return 1
        items.append({"text": text, "done": False})
        save_items(items)
        print(f"Added #{len(items)}: {text}")
        return 0

    if cmd == "list":
        if not items:
            print("No items.")
            return 0
        for i, item in enumerate(items, 1):
            mark = "x" if item.get("done") else " "
            print(f"{i}. [{mark}] {item.get('text', '')}")
        return 0

    if cmd in ("done", "remove"):
        if len(argv) != 3:
            print(f"usage: python3 todo.py {cmd} N")
            return 1
        try:
            n = int(argv[2])
        except ValueError:
            print(f"error: {cmd} needs a number, got {argv[2]!r}")
            return 1
        if n < 1 or n > len(items):
            print(f"error: no item #{n} (list has {len(items)})")
            return 1
        if cmd == "done":
            items[n - 1]["done"] = True
            save_items(items)
            print(f"Done: {items[n - 1]['text']}")
        else:
            removed = items.pop(n - 1)
            save_items(items)
            print(f"Removed: {removed.get('text', '')}")
        return 0

    print(f"error: unknown command {argv[1]!r}")
    print_usage()
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
