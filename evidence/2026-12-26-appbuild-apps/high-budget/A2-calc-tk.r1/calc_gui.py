import tkinter as tk


class Calculator(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Calculator")

        self.display_var = tk.StringVar(value="0")
        self.display = tk.Label(
            self, textvariable=self.display_var, anchor="e",
            font=("Helvetica", 20), width=16, relief="sunken", bg="white"
        )
        self.display.grid(row=0, column=0, columnspan=4, sticky="nsew", padx=5, pady=5)

        self.expression = ""
        self.error = False

        layout = [
            ["7", "8", "9", "/"],
            ["4", "5", "6", "*"],
            ["1", "2", "3", "-"],
            ["C", "0", ".", "+"],
            ["="],
        ]
        for r, row in enumerate(layout, start=1):
            for c, label in enumerate(row):
                btn = tk.Button(self, text=label, font=("Helvetica", 14),
                                command=lambda l=label: self.press(l))
                if label == "=":
                    btn.grid(row=r, column=0, columnspan=4, sticky="nsew", padx=2, pady=2)
                else:
                    btn.grid(row=r, column=c, sticky="nsew", padx=2, pady=2)

        for i in range(4):
            self.columnconfigure(i, weight=1)
        for i in range(6):
            self.rowconfigure(i, weight=1)

        # Keyboard support
        for ch in "0123456789.+-*/":
            self.bind(ch, self._key)
        self.bind("<Return>", self._key)
        self.bind("=", self._key)
        self.bind("<Escape>", self._key)

    def press(self, label):
        if self.error:
            self.clear()
        if label == "C":
            self.clear()
        elif label == "=":
            self.evaluate()
        else:
            self.expression += label
            self.display_var.set(self.expression)

    def clear(self):
        self.expression = ""
        self.error = False
        self.display_var.set("0")

    def evaluate(self):
        if not self.expression:
            self.display_var.set("0")
            return
        try:
            result = str(eval(self.expression))  # expression is built from digits and . + - * / only
        except ZeroDivisionError:
            self.error = True
            self.display_var.set("Error: divide by zero")
            return
        except Exception:
            self.error = True
            self.display_var.set("Error")
            return
        self.expression = result
        self.display_var.set(result)

    def _key(self, event):
        if event.char in "0123456789.+-*/":
            self.press(event.char)
        elif event.char in ("=", "\r") or event.keysym in ("Return", "equal"):
            self.press("=")
        elif event.keysym == "Escape":
            self.press("C")


if __name__ == "__main__":
    app = Calculator()
    app.mainloop()
