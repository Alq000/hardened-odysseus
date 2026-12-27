#!/usr/bin/env python3
"""Simple command-line to-do list app.

Usage:
    python3 todo.py add TEXT    add a new open item
    python3 todo.py list        show all items (numbered)
    python3 todo.py done N      mark item N as done
    python3 todo.py remove N    remove item N

Items are stored in todo.json next to this script.
"""

import json
import sys
from pathlib import Path

TODO_FILE = Path(__file__).resolve().parent / "todo.json"


def load_items():
    if not TODO_FILE.exists():
        return []
    try:
        with TODO_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        sys.exit(f"Error: could not read {TODO_FILE}")
    if not isinstance(data, list):
        sys.exit(f"Error: {TODO_FILE} does not contain a list")
    return data


def save_items(items):
    with TODO_FILE.open("w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
        f.write("\n")


def cmd_add(args):
    text = " ".join(args).strip()
    if not text:
        sys.exit('Usage: python3 todo.py add "some text"')
    items = load_items()
    items.append({"text": text, "done": False})
    save_items(items)
    print(f"Added: {text}")


def cmd_list(args):
    items = load_items()
    if not items:
        print("(no items)")
        return
    for i, item in enumerate(items, start=1):
        box = "[x]" if item.get("done") else "[ ]"
        print(f"{i}. {box} {item.get('text', '')}")


def parse_index(args, items):
    if len(args) != 1 or not args[0].isdigit():
        sys.exit("Usage: python3 todo.py done N   (N = the number shown by list)")
    n = int(args[0])
    if not 1 <= n <= len(items):
        sys.exit(f"Error: no item number {n} (list has {len(items)} items)")
    return n - 1


def cmd_done(args):
    items = load_items()
    idx = parse_index(args, items)
    items[idx]["done"] = True
    save_items(items)
    print(f"Done: {items[idx]['text']}")


def cmd_remove(args):
    items = load_items()
    idx = parse_index(args, items)
    removed = items.pop(idx)
    save_items(items)
    print(f"Removed: {removed.get('text', '')}")


COMMANDS = {
    "add": cmd_add,
    "list": cmd_list,
    "done": cmd_done,
    "remove": cmd_remove,
}


def main(argv):
    if len(argv) < 2 or argv[1] not in COMMANDS:
        sys.exit(__doc__.strip())
    COMMANDS[argv[1]](argv[2:])


if __name__ == "__main__":
    main(sys.argv)
