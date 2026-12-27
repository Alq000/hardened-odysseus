#!/usr/bin/env python3
"""Command-line calculator.

Reads one expression per line from stdin and prints the result.
Supports + - * / with normal precedence, parentheses, unary minus,
and decimal numbers. The word 'ans' evaluates to the previous result;
the line 'history' prints all previous results, numbered.
Errors print a line containing 'error'.
An empty line or 'q' quits. No eval(); uses a recursive-descent parser.
"""

import sys

ERROR = "error"


class CalcError(Exception):
    pass


class Tokenizer:
    def __init__(self, text: str):
        self.tokens = []
        i = 0
        n = len(text)
        while i < n:
            c = text[i]
            if c.isspace():
                i += 1
            elif c in "+-*/()":
                self.tokens.append((c, c))
                i += 1
            elif c.isdigit() or c == ".":
                start = i
                seen_dot = False
                while i < n and (text[i].isdigit() or text[i] == "."):
                    if text[i] == ".":
                        if seen_dot:
                            raise CalcError("bad number")
                        seen_dot = True
                    i += 1
                num = text[start:i]
                if num == ".":
                    raise CalcError("bad number")
                self.tokens.append(("num", num))
            elif c.isalpha():
                start = i
                while i < n and text[i].isalpha():
                    i += 1
                word = text[start:i]
                if word.lower() != "ans":
                    raise CalcError("unknown word")
                self.tokens.append(("ans", "ans"))
            else:
                raise CalcError("bad character")
        self.pos = 0

    def peek(self):
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def next(self):
        tok = self.peek()
        if tok is not None:
            self.pos += 1
        return tok


class Parser:
    """Grammar:
    expr   := term (('+' | '-') term)*
    term   := factor (('*' | '/') factor)*
    factor := '-' factor | '(' expr ')' | number | 'ans'
    """

    def __init__(self, text: str, ans: float):
        self.tok = Tokenizer(text)
        self.ans = ans

    def parse(self) -> float:
        value = self.expr()
        if self.tok.peek() is not None:
            raise CalcError("trailing input")
        return value

    def expr(self) -> float:
        value = self.term()
        while True:
            t = self.tok.peek()
            if t and t[0] in ("+", "-"):
                self.tok.next()
                rhs = self.term()
                value = value + rhs if t[0] == "+" else value - rhs
            else:
                return value

    def term(self) -> float:
        value = self.factor()
        while True:
            t = self.tok.peek()
            if t and t[0] in ("*", "/"):
                self.tok.next()
                rhs = self.factor()
                if t[0] == "*":
                    value = value * rhs
                else:
                    if rhs == 0:
                        raise CalcError("division by zero")
                    value = value / rhs
            else:
                return value

    def factor(self) -> float:
        t = self.tok.next()
        if t is None:
            raise CalcError("unexpected end")
        kind, val = t
        if kind == "-":
            return -self.factor()
        if kind == "+":
            return self.factor()
        if kind == "(":
            value = self.expr()
            close = self.tok.next()
            if close is None or close[0] != ")":
                raise CalcError("missing )")
            return value
        if kind == "num":
            return float(val)
        if kind == "ans":
            return self.ans
        raise CalcError("unexpected token")


def evaluate(line: str, ans: float) -> float:
    return Parser(line, ans).parse()


def format_result(value: float) -> str:
    if value == int(value) and abs(value) < 1e16:
        return str(int(value))
    return repr(value)


def main() -> None:
    ans = None
    history = []
    for raw in sys.stdin:
        line = raw.strip()
        if line == "" or line.lower() == "q":
            break
        if line.lower() == "history":
            for i, item in enumerate(history, 1):
                print(f"{i}. {format_result(item)}")
            continue
        try:
            if ans is None:
                result = evaluate(line, 0.0)
            else:
                result = evaluate(line, ans)
            ans = result
            history.append(result)
            print(format_result(result))
        except (CalcError, ValueError):
            print(ERROR)


if __name__ == "__main__":
    main()
