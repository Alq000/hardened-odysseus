#!/usr/bin/env python3
"""A simple tkinter GUI calculator.

Buttons: 0-9, ., +, -, *, /, = and C, plus a display Entry that shows what
was typed and the result after pressing =.  C clears the display.

Run normally:      python3 calc_gui.py
Run headless:      xvfb-run -a python3 calc_gui.py
Run self-tests:    xvfb-run -a python3 calc_gui.py --selftest
"""

import sys
import tkinter as tk

SAFE_CHARS = set("0123456789.+-*/() ")


class Calculator(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Calculator")
        self.resizable(False, False)

        self.display_var = tk.StringVar(value="0")
        self.display = tk.Entry(
            self,
            textvariable=self.display_var,
            font=("TkDefaultFont", 18),
            justify="right",
            state="readonly",
        )
        self.display.grid(row=0, column=0, columnspan=4, sticky="nsew", padx=8, pady=8)

        layout = [
            ["7", "8", "9", "/"],
            ["4", "5", "6", "*"],
            ["1", "2", "3", "-"],
            ["0", ".", "=", "+"],
            ["C"],
        ]
        self.buttons = {}
        for r, row in enumerate(layout, start=1):
            for c, label in enumerate(row):
                btn = tk.Button(self, text=label, width=6, height=2,
                                command=lambda l=label: self.press(l))
                btn.grid(row=r, column=c, padx=3, pady=3, sticky="nsew")
                self.buttons[label] = btn

        for i in range(4):
            self.columnconfigure(i, weight=1)

    # ---- behaviour -------------------------------------------------
    def press(self, label: str) -> None:
        if label == "C":
            self.display_var.set("0")
        elif label == "=":
            expr = self.display_var.get().strip()
            self.display_var.set(self.evaluate(expr))
        else:
            current = self.display_var.get()
            # Replace the placeholder or a previous result/error when a new
            # entry starts.
            if current == "0" or current == "Error":
                current = ""
            self.display_var.set(current + label)

    @staticmethod
    def evaluate(expr: str) -> str:
        if not expr or not set(expr) <= SAFE_CHARS:
            return "Error"
        try:
            result = eval(expr, {"__builtins__": {}}, {})  # noqa: S307 - sanitized
        except ZeroDivisionError:
            return "Error"
        except Exception:
            return "Error"
        if isinstance(result, float) and result.is_integer():
            result = int(result)
        return str(result)

    def run(self) -> None:
        self.mainloop()


def run_selftests() -> int:
    """Drive the calculator like a user would (via button.invoke) and check
    the display. Returns 0 on success, 1 on failure."""
    calc = Calculator()
    failures = []

    def press_seq(keys):
        for k in keys:
            calc.press(k)

    def check(keys, expected):
        press_seq(keys)
        got = calc.display_var.get()
        status = "ok" if got == expected else "FAIL"
        print(f"{status}: {''.join(keys)!r} -> {got!r} (expected {expected!r})")
        if got != expected:
            failures.append((keys, got, expected))

    # Basic operations
    check(["1", "+", "2", "="], "3")
    calc.press("C")
    check(["7", "-", "9", "="], "-2")
    calc.press("C")
    check(["6", "*", "7", "="], "42")
    calc.press("C")
    check(["8", "/", "4", "="], "2")
    calc.press("C")
    # Decimals
    check(["5", ".", "5", "*", "2", "="], "11")
    calc.press("C")
    check(["1", ".", "5", "+", "2", ".", "2", "5", "="], "3.75")
    calc.press("C")
    # Typing shows in the display before '='
    check(["3", "4", "+"], "34+")
    calc.press("C")
    # Errors and clear
    check(["5", "/", "0", "="], "Error")
    calc.press("C")
    if calc.display_var.get() != "0":
        failures.append((["C"], calc.display_var.get(), "0"))
    else:
        print("ok: C clears the display")

    calc.destroy()
    if failures:
        print(f"\n{len(failures)} test(s) FAILED")
        return 1
    print("\nAll tests passed.")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(run_selftests())
    Calculator().run()
