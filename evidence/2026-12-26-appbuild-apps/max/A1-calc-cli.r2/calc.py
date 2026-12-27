#!/usr/bin/env python3
"""calc.py - tiny command-line calculator.

Reads one expression per line from stdin and prints the result of each line.
Supported: + - * / with usual precedence, parentheses, unary minus, decimals.
Invalid input or division by zero prints a line containing 'error' (no crash).
An empty line or 'q' quits.
"""
import math
import sys

DIGITS = "0123456789"
PUNCT = "+-*/()"


class CalcError(Exception):
    """Any invalid input or bad arithmetic."""


def tokenize(text):
    """Turn a line into ('num', float) / ('op', char) tokens."""
    tokens = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if c in PUNCT:
            tokens.append(("op", c))
            i += 1
            continue
        if c in DIGITS or c == ".":
            j = i
            seen_dot = False
            while j < n and (text[j] in DIGITS or (text[j] == "." and not seen_dot)):
                if text[j] == ".":
                    seen_dot = True
                j += 1
            number = text[i:j]
            if not any(ch in DIGITS for ch in number):
                raise CalcError("invalid number %r" % number)
            tokens.append(("num", float(number)))
            i = j
            continue
        raise CalcError("unexpected character %r" % c)
    return tokens


def parse(tokens):
    """Recursive-descent parser.

    expr   := term (('+' | '-') term)*
    term   := factor (('*' | '/') factor)*
    factor := ('+' | '-') factor | primary
    primary:= number | '(' expr ')'
    """
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else (None, None)

    def expr():
        nonlocal pos
        value = term()
        while True:
            kind, op = peek()
            if kind == "op" and op in "+-":
                pos += 1
                rhs = term()
                value = value + rhs if op == "+" else value - rhs
            else:
                return value

    def term():
        nonlocal pos
        value = factor()
        while True:
            kind, op = peek()
            if kind == "op" and op in "*/":
                pos += 1
                rhs = factor()
                if op == "*":
                    value = value * rhs
                else:
                    if rhs == 0:
                        raise CalcError("division by zero")
                    value = value / rhs
            else:
                return value

    def factor():
        nonlocal pos
        kind, op = peek()
        if kind == "op" and op in "+-":
            pos += 1
            value = factor()
            return value if op == "+" else -value
        return primary()

    def primary():
        nonlocal pos
        kind, val = peek()
        if kind == "num":
            pos += 1
            return val
        if kind == "op" and val == "(":
            pos += 1
            value = expr()
            kind2, val2 = peek()
            if not (kind2 == "op" and val2 == ")"):
                raise CalcError("missing closing parenthesis")
            pos += 1
            return value
        if kind is None:
            raise CalcError("unexpected end of expression")
        raise CalcError("unexpected token %r" % val)

    result = expr()
    if pos != len(tokens):
        raise CalcError("unexpected token %r" % tokens[pos][1])
    return result


def fmt(value):
    """Format a float for printing: whole numbers without trailing .0."""
    if math.isfinite(value):
        if abs(value) < 1e16 and value == int(value):
            return str(int(value))
        return repr(value)
    return repr(value)  # inf / -inf / nan (only from extreme overflow)


def evaluate(line):
    return fmt(parse(tokenize(line)))


def main():
    for line in sys.stdin:
        stripped = line.strip()
        if stripped == "" or stripped == "q":
            break
        try:
            print(evaluate(stripped))
        except CalcError as exc:
            print("error: %s" % exc)
        except Exception as exc:  # never crash the loop
            print("error: %s" % exc.__class__.__name__)


if __name__ == "__main__":
    main()
