#!/usr/bin/env python3
"""A simple tkinter GUI calculator.

Buttons: 0-9, ., +, -, *, /, = and C, plus a display Entry that shows
what was typed and then the result. '=' evaluates, 'C' clears.

Self-test: run with --selftest (works headless under xvfb) to simulate
button presses, verify results, print PASS/FAIL and exit without
entering the main loop.
"""

import sys
import tkinter as tk


class Calculator(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Calculator")
        self.resizable(False, False)

        # Display: shows what was typed and then the result
        self.display_var = tk.StringVar(value="0")
        self.display = tk.Entry(
            self, textvariable=self.display_var, justify="right",
            font=("TkDefaultFont", 16), state="readonly", readonlybackground="white",
        )
        self.display.grid(row=0, column=0, columnspan=4, sticky="nsew", padx=6, pady=6)

        # Button layout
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
                colspan = 4 if label == "C" else 1
                btn = tk.Button(
                    self, text=label, width=6, height=2,
                    font=("TkDefaultFont", 14),
                    command=lambda l=label: self.press(l),
                )
                btn.grid(row=r, column=c, columnspan=colspan, sticky="nsew", padx=2, pady=2)
                self.buttons[label] = btn
        for i in range(4):
            self.columnconfigure(i, weight=1)

    # ------------------------------------------------------------------
    def press(self, label: str) -> None:
        """Handle a button press. C clears, = evaluates, digits append."""
        if label == "C":
            self.display_var.set("0")
            return
        if label == "=":
            self.evaluate()
            return
        current = self.display_var.get()
        if current == "0" and label != ".":
            current = ""
        self.display_var.set(current + label)

    def evaluate(self) -> None:
        expr = self.display_var.get()
        try:
            # Only allow the characters the buttons can produce.
            allowed = set("0123456789.+-*/() ")
            if expr and set(expr) <= allowed:
                result = eval(expr, {"__builtins__": {}}, {})  # noqa: S307 (safe, restricted)
                # Format nicely: avoid long floats like 0.30000000000000004
                if isinstance(result, float):
                    result = round(result, 10)
                    if result == int(result):
                        result = int(result)
                self.display_var.set(str(result))
            else:
                self.display_var.set("Error")
        except ZeroDivisionError:
            self.display_var.set("Error")
        except Exception:
            self.display_var.set("Error")


# ----------------------------------------------------------------------
def run_self_test() -> int:
    """Simulate button presses headlessly and verify the results."""
    app = Calculator()

    def click_seq(seq):
        for label in seq:
            app.press(label)

    cases = [
        # (button sequence, expected display afterwards)
        (list("2+3="), "5"),
        (list("9*9="), "81"),
        (list("8/4="), "2"),
        (list("7-3="), "4"),
        (list("1.5+2.5="), "4"),
        (list("0.1+0.2="), "0.3"),
        (list("5/0="), "Error"),
        (list("2+"), "2+"),          # typing shows what was pressed
        (list("12"), "12"),
        (list("3+=C"), "0"),         # C clears back to 0
        (list("C2*2="), "4"),        # C then a fresh calculation
        (list("++="), "Error"),      # malformed expression
    ]
    failures = 0
    for seq, expected in cases:
        app.display_var.set("0")
        click_seq(seq)
        got = app.display_var.get()
        status = "PASS" if got == expected else "FAIL"
        if got != expected:
            failures += 1
        print(f"{status}: {''.join(seq)!r:<16} -> {got!r} (expected {expected!r})")

    # Verify all required buttons exist with the right labels.
    required = list("0123456789") + [".", "+", "-", "*", "/", "=", "C"]
    missing = [l for l in required if l not in app.buttons]
    if missing:
        print(f"FAIL: missing buttons {missing}")
        failures += 1
    else:
        print("PASS: all required buttons present (0-9, ., +, -, *, /, =, C)")
    print(f"Display widget: {type(app.display).__name__} (Entry)")

    app.destroy()
    print(f"\n{'ALL TESTS PASSED' if failures == 0 else f'{failures} TEST(S) FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(run_self_test())
    app = Calculator()
    app.mainloop()
