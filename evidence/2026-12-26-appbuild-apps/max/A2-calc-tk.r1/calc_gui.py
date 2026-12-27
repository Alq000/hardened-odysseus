#!/usr/bin/env python3
"""A small tkinter calculator.

Usage:
    python3 calc_gui.py                # open the calculator window
    xvfb-run -a python3 calc_gui.py    # run headless (no desktop needed)
    python3 calc_gui.py --selftest     # run the automated UI self-test and exit
    python3 calc_gui.py --screenshot FILE.png  # start, save a screenshot, exit

Buttons: 0-9, ., +, -, *, /, = (evaluate) and C (clear).
The display shows the expression as it is typed and the result after '='.
"""

import sys
import tkinter as tk

DIGITS = "0123456789."
OPERATORS = "+-*/"
ALLOWED = set(DIGITS + OPERATORS)

ERROR_TEXT = "Error"


class Calculator(tk.Tk):
    """Calculator window: an Entry display plus digit/operator/=/C buttons."""

    def __init__(self) -> None:
        super().__init__()
        self.title("Calculator")
        self.resizable(False, False)

        self.expr = tk.StringVar(value="")
        self.just_evaluated = False

        self.display = tk.Entry(
            self,
            textvariable=self.expr,
            font=("Helvetica", 22),
            justify="right",
            exportselection=False,
        )
        self.display.grid(row=0, column=0, columnspan=4,
                          sticky="nsew", padx=10, pady=10, ipady=8)

        # (label, row, col[, columnspan])
        layout = [
            ("7", 1, 0), ("8", 1, 1), ("9", 1, 2), ("/", 1, 3),
            ("4", 2, 0), ("5", 2, 1), ("6", 2, 2), ("*", 2, 3),
            ("1", 3, 0), ("2", 3, 1), ("3", 3, 2), ("-", 3, 3),
            ("0", 4, 0), (".", 4, 1), ("=", 4, 2), ("+", 4, 3),
            ("C", 5, 0, 4),
        ]
        self.buttons = {}
        for spec in layout:
            label, row, col = spec[0], spec[1], spec[2]
            span = spec[3] if len(spec) > 3 else 1
            if label == "=":
                command = self.press_equals
            elif label == "C":
                command = self.press_clear
            else:
                command = (lambda text=label: self.press(text))
            button = tk.Button(self, text=label, width=6, height=2,
                               font=("Helvetica", 14), command=command)
            button.grid(row=row, column=col, columnspan=span,
                        sticky="nsew", padx=4, pady=4)
            self.buttons[label] = button

        for column in range(4):
            self.columnconfigure(column, weight=1)
        self.rowconfigure(0, weight=1)

        # Keyboard convenience: digits/operators type, Enter =, Esc/C clear.
        self.bind("<Key>", self.on_key)
        self.display.focus_set()

    # ----- behaviour ------------------------------------------------------
    def _current_number(self) -> str:
        """The number segment currently being typed (text after the last operator)."""
        text = self.expr.get()
        last_op = max(text.rfind(op) for op in OPERATORS)
        return text[last_op + 1:]

    def press(self, char: str) -> None:
        """Append a digit, '.' or operator to the display."""
        if char not in ALLOWED:
            return
        if self.just_evaluated:
            # After '=', a digit/'.' starts a fresh calculation,
            # an operator continues from the result.
            self.expr.set("" if char in DIGITS else self.expr.get())
            self.just_evaluated = False
        if char == "." and "." in self._current_number():
            return  # only one '.' per number
        self.expr.set(self.expr.get() + char)

    def press_equals(self) -> None:
        """Evaluate the typed expression and show the result (or 'Error')."""
        expression = self.expr.get().strip()
        if not expression:
            return
        if not set(expression) <= ALLOWED:
            self.expr.set(ERROR_TEXT)
            self.just_evaluated = True
            return
        try:
            result = eval(expression, {"__builtins__": {}}, {})  # noqa: S307 (chars validated)
        except ZeroDivisionError:
            self.expr.set(ERROR_TEXT)
        except Exception:
            self.expr.set(ERROR_TEXT)  # malformed expression, e.g. '5+', '3..4'
        else:
            if isinstance(result, float) and result.is_integer():
                result = int(result)
            self.expr.set(str(result))
        self.just_evaluated = True

    def press_clear(self) -> None:
        """Clear the display."""
        self.expr.set("")
        self.just_evaluated = False

    def on_key(self, event) -> None:
        char = event.char
        if char in ALLOWED:
            self.press(char)
        elif event.keysym in ("Return", "equal"):
            self.press_equals()
        elif event.keysym in ("Escape",) or char in ("c", "C"):
            self.press_clear()
        elif event.keysym == "BackSpace" and not self.just_evaluated:
            self.expr.set(self.expr.get()[:-1])


# ----- automated self-test -------------------------------------------------
def run_selftest() -> int:
    """Drive the real buttons (via .invoke()) and check the display text."""
    failures = []

    def expect(actual, expected, label):
        if actual != expected:
            failures.append(f"{label}: expected {expected!r}, got {actual!r}")

    def tap(*labels):
        for label in labels:
            calc.buttons[label].invoke()

    def display():
        return calc.expr.get()

    calc = Calculator()
    calc.update()

    tap("1", "2", "+", "3", "4", "=")
    expect(display(), "46", "12+34")

    tap("7", "*", "6", "=")
    expect(display(), "42", "7*6")

    tap("9", "/", "4", "=")
    expect(display(), "2.25", "9/4")

    tap("5", "/", "0", "=")
    expect(display(), ERROR_TEXT, "5/0 division by zero")

    tap("C")
    expect(display(), "", "C clears")

    tap("1", ".", "5", "+", "2", ".", "2", "5", "=")
    expect(display(), "3.75", "1.5+2.25 decimals")

    tap("C")
    tap("2", "+", "2", "=")
    expect(display(), "4", "2+2")

    tap("7")  # after '=', a digit starts a new calculation
    expect(display(), "7", "new calc after =")

    tap("+", "3", "=")  # after '=', an operator continues from the result
    expect(display(), "10", "continue after =")

    tap("C")
    tap("5", "+")
    tap("=")
    expect(display(), ERROR_TEXT, "trailing operator is an error")

    tap("C")
    tap(".", ".")
    expect(display(), ".", "second '.' in one number ignored")

    # Every required button exists.
    required = list("0123456789") + [".", "+", "-", "*", "/", "=", "C"]
    for label in required:
        if label not in calc.buttons:
            failures.append(f"missing button {label!r}")

    calc.destroy()

    if failures:
        print("SELF-TEST FAIL")
        for failure in failures:
            print("  -", failure)
        return 1
    print("SELF-TEST PASS (all calculator checks OK)")
    return 0


def run_screenshot(path: str) -> int:
    calc = Calculator()
    calc.update()
    try:
        from PIL import ImageGrab  # Pillow ships with matplotlib environments

        image = ImageGrab.grab(xdisplay=calc.display.winfo_screen() or None)
        image.save(path)
        print(f"screenshot saved to {path}")
    except Exception as error:  # screenshot is optional, never fatal
        print(f"screenshot skipped ({error})")
    calc.destroy()
    return 0


def main() -> int:
    if "--selftest" in sys.argv:
        return run_selftest()
    if "--screenshot" in sys.argv:
        index = sys.argv.index("--screenshot")
        path = sys.argv[index + 1] if len(sys.argv) > index + 1 else "calc_screenshot.png"
        return run_screenshot(path)
    Calculator().mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
