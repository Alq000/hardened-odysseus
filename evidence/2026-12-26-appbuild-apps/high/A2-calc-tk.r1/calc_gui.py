#!/usr/bin/env python3
"""A simple tkinter GUI calculator.

Usage:
  python3 calc_gui.py          # normal GUI
  python3 calc_gui.py --test   # headless self-test, exits 0 on success
"""
import sys
import tkinter as tk


class Calculator(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Calculator")

        # Display: shows what was typed, then the result
        self.display = tk.Entry(self, font=("Helvetica", 18), justify="right",
                                borderwidth=2, relief="sunken")
        self.display.grid(row=0, column=0, columnspan=4, sticky="nsew",
                          padx=5, pady=5)

        layout = [
            ["7", "8", "9", "/"],
            ["4", "5", "6", "*"],
            ["1", "2", "3", "-"],
            ["0", ".", "=", "+"],
        ]
        for r, row in enumerate(layout, start=1):
            for c, label in enumerate(row):
                btn = tk.Button(self, text=label, width=5, height=2,
                                font=("Helvetica", 14),
                                command=lambda l=label: self.press(l))
                btn.grid(row=r, column=c, sticky="nsew")

        clear = tk.Button(self, text="C", width=5, height=2,
                          font=("Helvetica", 14),
                          command=self.clear)
        clear.grid(row=5, column=0, columnspan=4, sticky="nsew")

        for i in range(4):
            self.grid_columnconfigure(i, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.bind("<Return>", lambda e: self.press("="))
        self.bind("<Escape>", lambda e: self.clear())

    def press(self, label):
        """Handle a digit, operator, '.', or '=' press."""
        if label == "=":
            expr = self.display.get().strip()
            try:
                result = self.evaluate(expr)
                self.display.delete(0, tk.END)
                self.display.insert(0, str(result))
            except Exception:
                self.display.delete(0, tk.END)
                self.display.insert(0, "Error")
        else:
            self.display.insert(tk.END, label)

    @staticmethod
    def evaluate(expr):
        """Safely evaluate an arithmetic expression string."""
        allowed = set("0123456789.+-*/ ")
        if not expr or not set(expr) <= allowed:
            raise ValueError("bad expression")
        # '/' means true division; eval restricted to a literal expression
        return eval(expr, {"__builtins__": {}}, {})

    def clear(self):
        self.display.delete(0, tk.END)


def self_test():
    """Headless test: simulate presses on the widgets and check the display."""
    app = Calculator()

    def run():
        checks = []
        display = app.display

        # 1+2= -> 3
        app.clear()
        for l in ["1", "+", "2", "="]:
            app.press(l)
        checks.append(("1+2=", display.get() == "3"))

        # 3.5*2= -> 7.0
        app.clear()
        for l in ["3", ".", "5", "*", "2", "="]:
            app.press(l)
        checks.append(("3.5*2=", display.get() == "7.0"))

        # 9/2= -> 4.5
        app.clear()
        for l in ["9", "/", "2", "="]:
            app.press(l)
        checks.append(("9/2=", display.get() == "4.5"))

        # typed expression is visible before '='
        app.clear()
        for l in ["5", "-", "3"]:
            app.press(l)
        checks.append(("typing shown", display.get() == "5-3"))
        app.press("=")
        checks.append(("5-3=", display.get() == "2"))

        # error handling
        app.clear()
        for l in ["5", "/", "0", "="]:
            app.press(l)
        checks.append(("5/0= error", display.get() == "Error"))

        # C clears
        app.clear()
        app.press("7")
        app.clear()
        checks.append(("C clears", display.get() == ""))

        # buttons exist with required labels
        labels = set()
        for w in app.grid_slaves():
            if isinstance(w, tk.Button):
                labels.add(w["text"])
        required = {str(d) for d in range(10)} | {".", "+", "-", "*", "/", "=", "C"}
        checks.append(("buttons present", required <= labels))

        ok = all(passed for _, passed in checks)
        for name, passed in checks:
            print(("PASS" if passed else "FAIL"), name)
        print("SELF-TEST", "OK" if ok else "FAILED")
        app.destroy()
        if not ok:
            sys.exit(1)

    app.after(100, run)
    app.mainloop()


if __name__ == "__main__":
    if "--test" in sys.argv:
        self_test()
    else:
        Calculator().mainloop()
