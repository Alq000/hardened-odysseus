#!/usr/bin/env python3
"""update_check.py PATCHES TREE - which titan patches still apply to an Odysseus tree (e.g. a newer upstream).

odysseus-patches.py stops at the first anchor that moved (on purpose: installs must fail loudly). For an update
preview we want the whole list, so this runs the patch file one top-level statement at a time on a COPY of the
tree and records every failure (moved anchor, missing file, any exception) instead of stopping.
Output: one line per failing statement with its patch number and the patch file's line, then a summary.
Never run it on a tree you care about: it writes into TREE.
"""
import ast
import pathlib
import re
import sys


class Failed(Exception):
    pass


def main():
    patches, tree = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    src = patches.read_text(encoding="utf-8")
    lines = src.splitlines()
    numbers = {}                                  # line -> patch number from the "# N" comments above it
    cur = "?"
    for i, l in enumerate(lines, 1):
        m = re.match(r"#\s*(?:-+\s*titan patch\s*)?(\d+[a-z]?)\b", l)
        if m:
            cur = m.group(1)
        numbers[i] = cur
    ns = {"__name__": "__titan_patches__", "__file__": str(patches)}
    sys.argv = [str(patches), str(tree)]
    real_exit = sys.exit

    def fake_exit(msg=None):
        raise Failed(str(msg))

    fails = []

    def tolerant(fn):
        def run(rel, *a, **k):
            if not (tree / rel).exists():
                raise Failed(f"{rel}: file is gone upstream")
            fn(rel, *a, **k)
        return run

    sys.exit = fake_exit
    try:
        for node in ast.parse(src).body:
            code = compile(ast.Module([node], []), str(patches), "exec")
            try:
                exec(code, ns)
            except Failed as e:
                fails.append((numbers.get(node.lineno, "?"), node.lineno, str(e)))
            except Exception as e:  # noqa: BLE001
                fails.append((numbers.get(node.lineno, "?"), node.lineno, f"{type(e).__name__}: {e}"))
            if isinstance(node, ast.FunctionDef) and node.name in ("edit", "edit_all"):
                ns[node.name] = tolerant(ns[node.name])
    finally:
        sys.exit = real_exit
    for num, line, msg in fails:
        print(f"FAIL patch {num:>4}  (odysseus-patches.py:{line})  {msg.replace('odysseus-patches: ', '')}")
    print(f"== {len(fails)} failing statements in {len({f[0] for f in fails})} patches")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
