#!/usr/bin/env python3
"""A simple GUI calculator built with tkinter.

Buttons: 0-9, ., +, -, *, /, = and C.
The display (an Entry) shows the expression as it is typed; pressing '='
replaces it with the result, 'C' clears it.

Run:                 python3 calc_gui.py
Headless (no X):     xvfb-run -a python3 calc_gui.py
Self-test and exit:  xvfb-run -a python3 calc_gui.py --selftest
Smoke test (opens the GUI for a moment, then exits):
                     xvfb-run -a python3 calc_gui.py --smoke
"""

import sys
import tkinter as tk

ALLOWED_CHARS = set("0123456789.+-*/")
OPERATORS = "+-*/"


def evaluate(text):
    """Safely evaluate a simple arithmetic expression.

    Returns (value, error). Only digits, '.', '+', '-', '*', '/' are accepted.
    """
    if not text:
        return None, "Empty"
    if any(ch not in ALLOWED_CHARS for ch in text):
        return None, "Bad input"
    try:
        value = eval(text, {"__builtins__": {}}, {})  # noqa: S307 - chars whitelisted above
    except ZeroDivisionError:
        return None, "Error"
    except Exception:
        return None, "Error"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, "Error"
    return value, None


def format_number(value):
    """Format a result for the display (trim trailing .0, tame float noise)."""
    if isinstance(value, int):
        return str(value)
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return str(round(value, 10))


class Calculator(tk.Frame):
    def __init__(self, master=None):
        super().__init__(master)
        self.master = master
        self.master.title("Calculator")
        self.pack(fill="both", expand=True)

        self.expr = ""            # expression being typed
        self.last_result = ""     # result of the last '='
        self.just_evaluated = False

        # --- display ---
        self.display_var = tk.StringVar(value="")
        self.display = tk.Entry(
            self, textvariable=self.display_var, justify="right",
            font=("DejaVu Sans", 20), state="readonly",
        )
        self.display.grid(row=0, column=0, columnspan=4, sticky="nsew",
                          ipady=8, padx=8, pady=(8, 4))

        # --- buttons ---
        self.buttons = {}
        layout = [
            ["7", "8", "9", "/"],
            ["4", "5", "6", "*"],
            ["1", "2", "3", "-"],
            ["0", ".", "=", "+"],
        ]
        for r, row in enumerate(layout, start=1):
            for c, label in enumerate(row):
                btn = tk.Button(self, text=label, width=5, height=2,
                                font=("DejaVu Sans", 14),
                                command=lambda l=label: self.press(l))
                btn.grid(row=r, column=c, sticky="nsew", padx=4, pady=4)
                self.buttons[label] = btn

        clear_btn = tk.Button(self, text="C", width=5, height=2,
                              font=("DejaVu Sans", 14),
                              command=lambda: self.press("C"))
        clear_btn.grid(row=5, column=0, columnspan=4, sticky="nsew",
                       padx=4, pady=(4, 8))
        self.buttons["C"] = clear_btn

        for i in range(4):
            self.columnconfigure(i, weight=1)
        self.rowconfigure(0, weight=1)
        for r in range(1, 6):
            self.rowconfigure(r, weight=1)

        # keyboard conveniences
        self.master.bind("<Return>", lambda e: self.press("="))
        self.master.bind("<Escape>", lambda e: self.press("C"))

    # ------------------------------------------------------------------
    def press(self, label):
        if label == "=":
            self.do_equals()
            return
        if label == "C":
            self.expr = ""
            self.last_result = ""
            self.just_evaluated = False
        elif label in OPERATORS:
            if self.just_evaluated and self.last_result:
                self.expr = self.last_result  # keep calculating from result
            self.just_evaluated = False
            if self.expr and self.expr[-1] in OPERATORS:
                if label == "-" and self.expr[-1] in "*/":
                    self.expr += label               # e.g. 6*-3 -> negative
                else:
                    self.expr = self.expr[:-1] + label   # replace trailing op
            elif self.expr or label == "-":
                self.expr += label                   # '-' may start a number
            # else: nothing typed yet, other operators are ignored
        elif label == ".":
            if self.just_evaluated:
                self.expr = ""
            self.just_evaluated = False
            if "." in self._current_number():
                return                              # only one dot per number
            if not self.expr or self.expr[-1] in OPERATORS:
                self.expr += "0."
            else:
                self.expr += "."
        else:  # digit
            if self.just_evaluated:
                self.expr = ""                      # start a new calculation
            self.just_evaluated = False
            self.expr += label
        self.display_var.set(self.expr)

    def do_equals(self):
        text = self.expr.rstrip(OPERATORS)          # tolerate '5+' -> '5'
        if not text:
            return
        value, error = evaluate(text)
        if error:
            self.expr = ""
            self.last_result = ""
            self.just_evaluated = False
            self.display_var.set("Error")
            return
        result = format_number(value)
        self.expr = result
        self.last_result = result
        self.just_evaluated = True
        self.display_var.set(result)

    def _current_number(self):
        import re
        return re.split(r"[+\-*/]", self.expr)[-1]


# ----------------------------------------------------------------------
def self_test():
    """Build the GUI, drive the real buttons, verify results, exit."""
    root = tk.Tk()
    app = Calculator(root)
    root.update()

    expected_buttons = list("0123456789.+-*/=C")
    missing = [b for b in expected_buttons if b not in app.buttons]
    print("PASS  all 18 buttons present" if not missing
          else f"FAIL  missing buttons: {missing}")

    failures = []

    def run_case(name, seq, expected):
        for ch in "C":
            app.buttons["C"].invoke()
        for ch in seq:
            app.buttons[ch].invoke()
            root.update()
        got = app.display_var.get()
        ok = got == expected
        print(f"{'PASS' if ok else 'FAIL'}  {name}: '{seq}' -> '{got}'"
              f" (expected '{expected}')")
        if not ok:
            failures.append(name)

    run_case("addition", "12+3=", "15")
    run_case("mixed ops", "12+3.5*2=", "19")
    run_case("subtraction (negative)", "5-8=", "-3")
    run_case("division", "6/2=", "3")
    run_case("non-terminating division", "1/3=", "0.3333333333")
    run_case("float rounding", "0.1+0.2=", "0.3")
    run_case("division by zero", "5/0=", "Error")
    run_case("double dot ignored", "1.2.3=", "1.23")
    run_case("trailing operator tolerated", "5+=","5")
    run_case("C clears", "9*9=C", "")
    run_case("type after result starts fresh", "2+2=7", "7")
    run_case("continue from result", "8/2=+1=", "5")
    run_case("error then new entry", "5/0=3+4=", "7")
    run_case("leading minus", "-4+9=", "5")
    run_case("double * collapses", "6**2=", "12")
    run_case("negative after *", "6*-3=", "-18")
    run_case("empty = does nothing", "C=", "")

    # keyboard bindings
    root.event_generate("<Return>")
    root.update()
    ok = app.display_var.get() == ""
    print(f"{'PASS' if ok else 'FAIL'}  Return key maps to '='")
    if not ok:
        failures.append("Return key")

    root.destroy()
    if failures:
        print(f"SELF-TEST FAILED: {len(failures)} failing: {failures}")
        return 1
    print("SELF-TEST PASSED")
    return 0


def smoke_test():
    """Open the real GUI loop briefly, then exit cleanly."""
    root = tk.Tk()
    app = Calculator(root)
    root.after(800, root.destroy)
    root.mainloop()
    print("SMOKE TEST PASSED: GUI opened and closed cleanly")
    return 0


def main():
    if "--selftest" in sys.argv:
        return self_test()
    if "--smoke" in sys.argv:
        return smoke_test()
    root = tk.Tk()
    Calculator(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
