#!/usr/bin/env python3
"""GUI calculator built with tkinter.

Buttons: 0-9, ., +, -, *, /, = and C. The display (a Label) shows what was
typed while entering an expression and the result after pressing =.
C clears the display.

Runs headless for testing: xvfb-run -a python3 calc_gui.py --selftest
"""

import sys
import tkinter as tk


class Calculator:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("Calculator")
        root.resizable(False, False)

        self.display_var = tk.StringVar(value="0")
        self.just_evaluated = False
        self.display = tk.Label(
            root,
            textvariable=self.display_var,
            anchor="e",
            font=("TkDefaultFont", 20),
            bg="white",
            fg="black",
            width=16,
            padx=10,
            pady=10,
        )
        self.display.grid(row=0, column=0, columnspan=4, sticky="nsew")

        # Button layout
        buttons = [
            ["7", "8", "9", "/"],
            ["4", "5", "6", "*"],
            ["1", "2", "3", "-"],
            ["0", ".", "=", "+"],
        ]
        self.buttons: dict[str, tk.Button] = {}
        for r, row in enumerate(buttons, start=1):
            for c, label in enumerate(row):
                btn = tk.Button(
                    root,
                    text=label,
                    width=4,
                    height=2,
                    font=("TkDefaultFont", 14),
                    command=lambda l=label: self.press(l),
                )
                btn.grid(row=r, column=c, sticky="nsew")
                self.buttons[label] = btn

        # C button spans the bottom row
        clear_btn = tk.Button(
            root,
            text="C",
            width=18,
            height=2,
            font=("TkDefaultFont", 14),
            command=self.clear,
        )
        clear_btn.grid(row=5, column=0, columnspan=4, sticky="nsew")
        self.buttons["C"] = clear_btn

        for i in range(4):
            root.columnconfigure(i, weight=1)
        root.rowconfigure(5, weight=1)

        # Keyboard support (nice to have)
        for key in "0123456789.+-*/":
            root.bind(key, lambda e, k=key: self.press(k))
        root.bind("<Return>", lambda e: self.press("="))
        root.bind("<Escape>", lambda e: self.clear())

    # ---- behaviour -------------------------------------------------
    def press(self, label: str) -> None:
        """Handle a digit/operator/= press."""
        if label == "=":
            self.evaluate()
        elif label == "C":
            self.clear()
        else:
            current = self.display_var.get()
            if label in "+-*/":
                self.just_evaluated = False
                if current in ("Error", ""):
                    current = "0"
            else:
                # After "=" or an error, a digit/dot starts a fresh entry.
                if self.just_evaluated or current in ("Error", ""):
                    current = "0" if label != "." else ""
                    self.just_evaluated = False
                if current == "0" and label != ".":
                    current = ""
            self.display_var.set(current + label)

    def clear(self) -> None:
        self.display_var.set("0")

    def evaluate(self) -> None:
        expr = self.display_var.get()
        try:
            result = self._compute(expr)
        except ZeroDivisionError:
            self.display_var.set("Error")
            return
        except Exception:
            self.display_var.set("Error")
            return
        # Format: keep integers without trailing .0
        if isinstance(result, float) and result.is_integer():
            result = int(result)
        self.display_var.set(str(result))
        self.just_evaluated = True

    @staticmethod
    def _compute(expr: str):
        # Only allow characters produced by the keypad, then evaluate safely.
        allowed = set("0123456789.+-*/ ")
        if not expr or not set(expr) <= allowed:
            raise ValueError("invalid expression")
        return eval(expr, {"__builtins__": {}}, {})


def main() -> None:
    selftest = "--selftest" in sys.argv
    root = tk.Tk()
    app = Calculator(root)

    if selftest:
        # Automated checks: simulate key presses, assert results, exit.
        checks = [
            (["1", "+", "2", "="], "3"),
            (["C"], "0"),
            (["9", "*", "9", "="], "81"),
            (["8", "/", "2", "="], "4"),
            (["7", "-", "1", "0", "="], "-3"),
            (["1", ".", "5", "+", "2", "="], "3.5"),
            (["5", "/", "0", "="], "Error"),
            (["C", "6", ".", "3", "*", "2", "="], "12.6"),
        ]
        for keys, expected in checks:
            for k in keys:
                app.press(k)
            got = app.display_var.get()
            assert got == expected, f"pressing {keys}: expected {expected!r}, got {got!r}"
        # Verify the required buttons exist on screen
        required = set("0123456789") | {".", "+", "-", "*", "/", "=", "C"}
        missing = required - set(app.buttons)
        assert not missing, f"missing buttons: {missing}"
        root.update()
        print("SELFTEST OK")
        root.destroy()
        sys.exit(0)

    root.mainloop()


if __name__ == "__main__":
    main()
