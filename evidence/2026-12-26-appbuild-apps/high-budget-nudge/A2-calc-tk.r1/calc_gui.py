#!/usr/bin/env python3
"""Simple tkinter GUI calculator.

Layout:
  - Display (Entry) shows what was typed and then the result.
  - Buttons: 0-9, ., +, -, *, /, =, C.

Run normally (GUI) or headless:
  python3 calc_gui.py
  xvfb-run -a python3 calc_gui.py --selftest
"""

import sys
import tkinter as tk


class Calculator(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Calculator")
        self.resizable(False, False)

        self.display = tk.Entry(
            self, font=("TkDefaultFont", 20), justify="right",
            bd=2, relief="sunken"
        )
        self.display.grid(row=0, column=0, columnspan=4, sticky="nsew",
                          padx=8, pady=8)

        labels = [
            ("7", "8", "9", "/"),
            ("4", "5", "6", "*"),
            ("1", "2", "3", "-"),
            ("C", "0", ".", "+"),
        ]
        self.buttons = {}
        for r, row in enumerate(labels, start=1):
            for c, text in enumerate(row):
                btn = tk.Button(self, text=text, width=5, height=2,
                                font=("TkDefaultFont", 14),
                                command=lambda t=text: self.press(t))
                btn.grid(row=r, column=c, sticky="nsew", padx=3, pady=3)
                self.buttons[text] = btn

        eq = tk.Button(self, text="=", width=22, height=2,
                       font=("TkDefaultFont", 14),
                       command=self.evaluate)
        eq.grid(row=5, column=0, columnspan=4, sticky="nsew", padx=3, pady=3)
        self.buttons["="] = eq

    def press(self, key):
        """Append a digit/operator to the display, or clear it for 'C'."""
        if key == "C":
            self.display.delete(0, tk.END)
        else:
            self.display.insert(tk.END, key)

    def evaluate(self):
        """Evaluate the expression in the display and show the result."""
        expr = self.display.get().strip()
        if not expr:
            return
        try:
            # Evaluate a plain arithmetic expression, no names/functions.
            result = eval(expr, {"__builtins__": {}}, {})
            self.display.delete(0, tk.END)
            self.display.insert(tk.END, format_number(result))
        except Exception:
            self.display.delete(0, tk.END)
            self.display.insert(tk.END, "Error")

    def set_display(self, text):
        self.display.delete(0, tk.END)
        self.display.insert(tk.END, text)

    def get_display(self):
        return self.display.get()


def format_number(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def selftest():
    """Headless test: simulate button presses and check the display."""
    app = Calculator()
    app.update()

    # Digits and operators build up the typed expression.
    for key in "12+34*":
        app.press(key)
        app.update()
    assert app.get_display() == "12+34*", "typing failed: %r" % app.get_display()

    # '=' evaluates: 12 + 34 * 5? -> expression is 12+34* -> error path
    app.evaluate()
    app.update()
    assert app.get_display() == "Error", "error handling failed: %r" % app.get_display()

    # C clears.
    app.press("C")
    app.update()
    assert app.get_display() == "", "clear failed"

    # Normal evaluation: 12+34 = 46
    for key in "12+34":
        app.press(key)
        app.update()
    app.evaluate()
    app.update()
    assert app.get_display() == "46", "evaluation failed: %r" % app.get_display()

    # Division producing a float: 7/2 = 3.5
    app.press("C")
    app.update()
    for key in "7/2":
        app.press(key)
        app.update()
    app.evaluate()
    app.update()
    assert app.get_display() == "3.5", "division failed: %r" % app.get_display()

    # Invalid input gives Error, calculator stays usable afterwards.
    app.press("C")
    for key in "5+" * 2:  # 5++ 
        app.press(key)
        app.update()
    app.evaluate()
    app.update()
    assert app.get_display() == "Error", "invalid input should show Error"
    app.press("C")
    for key in "3*4":
        app.press(key)
        app.update()
    app.evaluate()
    app.update()
    assert app.get_display() == "12", "calculator not usable after error"

    # Buttons exist with the required labels.
    expected = set("0123456789.+-*/=") | {"C"}
    assert set(app.buttons) == expected, "button set mismatch: %s" % sorted(app.buttons)

    app.destroy()
    print("ALL TESTS PASSED")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        Calculator().mainloop()
