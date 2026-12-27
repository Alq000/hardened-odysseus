#!/usr/bin/env python3
"""todo.py - a tiny command-line to-do list.

Usage:
    python3 todo.py add TEXT    add a new open item
    python3 todo.py list        show all items, numbered, [x] done / [ ] open
    python3 todo.py done N      mark item number N as done
    python3 todo.py remove N    delete item number N

Items are stored in todo.json next to this script, so they survive
between runs.
"""

import json
import os
import sys
import tempfile

STORE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "todo.json")


def load_items():
    """Return the list of items (dicts with 'text' and 'done')."""
    if not os.path.exists(STORE):
        return []
    try:
        with open(STORE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"Error: cannot read {STORE} ({exc}). Fix or delete the file.")
    if not isinstance(data, list):
        sys.exit(f"Error: {STORE} does not contain a list of items.")
    items = []
    for entry in data:
        if isinstance(entry, dict) and "text" in entry:
            items.append({"text": str(entry["text"]), "done": bool(entry.get("done"))})
        elif isinstance(entry, str):  # tolerate a plain-string format
            items.append({"text": entry, "done": False})
    return items


def save_items(items):
    """Write the item list to disk atomically."""
    directory = os.path.dirname(STORE) or "."
    fd, tmp = tempfile.mkstemp(prefix=".todo-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, STORE)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def parse_number(raw, command):
    """Parse N as a 1-based item number shown by list."""
    try:
        number = int(raw)
    except ValueError:
        sys.exit(f"Error: '{raw}' is not a valid item number for '{command}'.")
    items = load_items()
    if not 1 <= number <= len(items):
        sys.exit(f"Error: no item {number} (list shows items 1-{len(items)}).")
    return items, number


def cmd_add(args):
    text = " ".join(args).strip()
    if not text:
        sys.exit("Error: please give the item text, e.g. python3 todo.py add 'Buy milk'.")
    items = load_items()
    items.append({"text": text, "done": False})
    save_items(items)
    print(f"Added {len(items)}: {text}")


def cmd_list(_args):
    items = load_items()
    if not items:
        print("No items.")
        return
    for i, item in enumerate(items, start=1):
        print(f"{i}. [{'x' if item['done'] else ' '}] {item['text']}")


def cmd_done(args):
    if len(args) != 1:
        sys.exit("Error: usage: python3 todo.py done N")
    items, number = parse_number(args[0], "done")
    items[number - 1]["done"] = True
    save_items(items)
    print(f"Done: {items[number - 1]['text']}")


def cmd_remove(args):
    if len(args) != 1:
        sys.exit("Error: usage: python3 todo.py remove N")
    items, number = parse_number(args[0], "remove")
    removed = items.pop(number - 1)
    save_items(items)
    print(f"Removed {number}: {removed['text']}")


COMMANDS = {"add": cmd_add, "list": cmd_list, "done": cmd_done, "remove": cmd_remove}


def main(argv):
    if len(argv) < 1 or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 1 if not argv else 0
    command = argv[0]
    handler = COMMANDS.get(command)
    if handler is None:
        sys.exit(f"Error: unknown command '{command}'. "
                 "Commands: add, list, done, remove.")
    handler(argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
