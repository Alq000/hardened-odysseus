#!/usr/bin/env python3
"""calc.py - a small command-line calculator.

Reads one expression per line from stdin and prints the result of each.
Supports + - * / with usual precedence, parentheses, unary minus and
decimal numbers. Invalid input or division by zero prints 'error'.

Grammar:
    expr   := term (('+' | '-') term)*
    term   := factor (('*' | '/') factor)*
    factor := ('-' | '+') factor | NUMBER | '(' expr ')'
"""

import sys


class CalcError(Exception):
    """Raised on any parse or evaluation problem."""


class Parser:
    def __init__(self, text):
        self.tokens = self._tokenize(text)
        self.pos = 0

    # --- tokenizer -------------------------------------------------------
    def _tokenize(self, text):
        tokens = []
        i = 0
        n = len(text)
        while i < n:
            ch = text[i]
            if ch in " \t":
                i += 1
            elif ch in "+-*/()":
                tokens.append((ch, ch))
                i += 1
            elif ch.isdigit() or ch == ".":
                j = i
                seen_dot = False
                while j < n and (text[j].isdigit() or (text[j] == "." and not seen_dot)):
                    if text[j] == ".":
                        seen_dot = True
                    j += 1
                num = text[i:j]
                # anything left like '2.3.4' is split into multiple numbers -> invalid later
                tokens.append(("num", num))
                i = j
            else:
                raise CalcError(f"unexpected character {ch!r}")
        return tokens

    # --- helpers ---------------------------------------------------------
    def peek(self):
        return self.tokens[self.pos][0] if self.pos < len(self.tokens) else None

    def eat(self, kind):
        if self.peek() == kind:
            tok = self.tokens[self.pos]
            self.pos += 1
            return tok
        raise CalcError(f"expected {kind}, got {self.peek()}")

    # --- parser / evaluator ----------------------------------------------
    def parse(self):
        value = self.expr()
        if self.peek() is not None:  # leftover tokens, e.g. '1 2' or '2)('
            raise CalcError("unexpected trailing input")
        return value

    def expr(self):
        value = self.term()
        while self.peek() in ("+", "-"):
            op = self.eat(self.peek())[1]
            rhs = self.term()
            value = value + rhs if op == "+" else value - rhs
        return value

    def term(self):
        value = self.factor()
        while self.peek() in ("*", "/"):
            op = self.eat(self.peek())[1]
            rhs = self.factor()
            if op == "*":
                value = value * rhs
            else:
                if rhs == 0:
                    raise CalcError("division by zero")
                value = value / rhs
        return value

    def factor(self):
        kind = self.peek()
        if kind == "-":
            self.eat("-")
            return -self.factor()
        if kind == "+":
            self.eat("+")
            return self.factor()
        if kind == "num":
            tok = self.eat("num")
            try:
                return float(tok[1])
            except ValueError:
                raise CalcError(f"bad number {tok[1]!r}")
        if kind == "(":
            self.eat("(")
            value = self.expr()
            self.eat(")")
            return value
        raise CalcError(f"unexpected token {kind!r}")


def evaluate(line):
    return Parser(line).parse()


def format_result(value):
    if value == int(value) and abs(value) < 1e16:
        return str(int(value))
    return repr(value)


def main():
    for raw in sys.stdin:
        line = raw.strip()
        if line == "" or line.lower() == "q":
            break
        try:
            print(format_result(evaluate(line)))
        except CalcError:
            print("error")


if __name__ == "__main__":
    main()
