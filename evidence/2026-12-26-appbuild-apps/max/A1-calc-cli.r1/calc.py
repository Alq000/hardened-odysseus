#!/usr/bin/env python3
"""calc.py - a small command-line calculator.

Reads one expression per line from stdin and prints the result of each line.
Supported: + - * / (usual precedence), parentheses, unary minus, decimals.
Invalid input or division by zero prints a line containing 'error' and the
program keeps going. An empty line or 'q' quits. No eval(): the input is
parsed with a hand-written recursive-descent parser.

Grammar:
    expr   := term  (('+'|'-') term)*
    term   := factor (('*'|'/') factor)*
    factor := ('-'|'+') factor | '(' expr ')' | NUMBER
"""

import math
import sys


class CalcError(Exception):
    """Any tokenizing or parsing problem."""


def tokenize(text):
    """Turn the input line into a list of tokens (floats and operator strings)."""
    tokens = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c in "+-*/()":
            tokens.append(c)
            i += 1
        elif c.isdigit() or c == ".":
            j, seen_dot = i, False
            while j < n and (text[j].isdigit() or text[j] == "."):
                if text[j] == ".":
                    if seen_dot:
                        raise CalcError("malformed number near column %d" % (i + 1))
                    seen_dot = True
                j += 1
            num = text[i:j]
            if num == ".":
                raise CalcError("malformed number near column %d" % (i + 1))
            tokens.append(float(num))
            i = j
        else:
            raise CalcError("unexpected character %r" % c)
    return tokens


class Parser:
    """Recursive-descent parser/evaluator over the token list."""

    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def advance(self):
        tok = self.peek()
        self.pos += 1
        return tok

    def parse(self):
        if not self.tokens:
            raise CalcError("empty expression")
        value = self.expr()
        if self.peek() is not None:
            raise CalcError("unexpected trailing input")
        return value

    def expr(self):
        value = self.term()
        while self.peek() in ("+", "-"):
            op = self.advance()
            rhs = self.term()
            value = value + rhs if op == "+" else value - rhs
        return value

    def term(self):
        value = self.factor()
        while self.peek() in ("*", "/"):
            op = self.advance()
            rhs = self.factor()
            if op == "*":
                value = value * rhs
            else:
                if rhs == 0:
                    raise CalcError("division by zero")
                value = value / rhs
        return value

    def factor(self):
        tok = self.advance()
        if tok in ("-", "+"):  # unary minus (and unary plus)
            value = self.factor()
            return -value if tok == "-" else value
        if tok == "(":
            value = self.expr()
            if self.advance() != ")":
                raise CalcError("missing closing parenthesis")
            return value
        if isinstance(tok, float):
            return tok
        raise CalcError("unexpected token %r" % (tok,))


def evaluate(text):
    return Parser(tokenize(text)).parse()


def format_result(value):
    """Print whole numbers without a trailing '.0' (2*3 -> 6, 7/2 -> 3.5)."""
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return str(int(value))
    return str(value)


def main():
    for raw in sys.stdin:
        line = raw.strip()
        if line == "" or line.lower() == "q":
            break
        try:
            print(format_result(evaluate(line)))
        except CalcError:
            print("error")
        except Exception:
            print("error")  # never crash on weird input


if __name__ == "__main__":
    main()
