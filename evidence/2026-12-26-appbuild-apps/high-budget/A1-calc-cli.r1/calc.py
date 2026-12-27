#!/usr/bin/env python3
"""Command-line calculator: reads one expression per line from stdin and prints
the result of each line. Supports + - * / with normal precedence,
parentheses, unary minus and decimals. Invalid input or division by zero
prints an 'error' line. Empty line or 'q' quits.

No eval(): hand-written recursive-descent parser.

Grammar:
    expr   := term  (('+' | '-') term)*
    term   := factor (('*' | '/') factor)*
    factor := '-' factor | NUMBER | '(' expr ')'
"""

import sys


class CalcError(Exception):
    """Raised on invalid input or division by zero."""


# ---------------------------------------------------------------- tokenizer

def tokenize(s):
    """Turn a string into a list of tokens: ('num', float), ('op', c), ('(',), (')',)."""
    tokens = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
        elif c.isdigit() or c == '.':
            j = i
            while j < n and s[j].isdigit():
                j += 1
            if j < n and s[j] == '.':
                j += 1
                while j < n and s[j].isdigit():
                    j += 1
            num_text = s[i:j]
            # reject '.', '1.2.3' (handled by float()), or a lone '.' token
            try:
                value = float(num_text)
            except ValueError:
                raise CalcError(f"bad number {num_text!r}")
            if num_text == '.':
                raise CalcError("bad number '.'")
            tokens.append(('num', value))
            i = j
        elif c in '+-*/':
            tokens.append(('op', c))
            i += 1
        elif c == '(':
            tokens.append(('(', None))
            i += 1
        elif c == ')':
            tokens.append((')', None))
            i += 1
        else:
            raise CalcError(f"unexpected character {c!r}")
    return tokens


# ------------------------------------------------------------------- parser

class Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    def peek(self):
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return (None, None)

    def advance(self):
        tok = self.peek()
        self.pos += 1
        return tok

    def expect(self, kind):
        tok = self.advance()
        if tok[0] != kind:
            raise CalcError("expected " + kind)
        return tok

    def parse(self):
        value = self.expr()
        if self.pos != len(self.tokens):
            raise CalcError("unexpected trailing input")
        return value

    def expr(self):
        value = self.term()
        while self.peek() == ('op', '+') or self.peek() == ('op', '-'):
            op = self.advance()[1]
            rhs = self.term()
            value = value + rhs if op == '+' else value - rhs
        return value

    def term(self):
        value = self.factor()
        while self.peek() == ('op', '*') or self.peek() == ('op', '/'):
            op = self.advance()[1]
            rhs = self.factor()
            if op == '*':
                value = value * rhs
            else:
                if rhs == 0:
                    raise CalcError("division by zero")
                value = value / rhs
        return value

    def factor(self):
        kind, val = self.peek()
        if kind == 'op' and val == '-':
            self.advance()
            return -self.factor()
        if kind == 'num':
            self.advance()
            return val
        if kind == '(':
            self.advance()
            value = self.expr()
            self.expect(')')
            return value
        raise CalcError("unexpected token")


# -------------------------------------------------------------------- main

def fmt(value):
    """Print whole-number results without a trailing .0."""
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e16:
        return str(int(value))
    return str(value)


def evaluate(line):
    """Evaluate one expression string; raise CalcError on bad input."""
    if not line.strip():
        raise CalcError("empty expression")
    return Parser(tokenize(line)).parse()


def main():
    for raw in sys.stdin:
        line = raw.rstrip('\n')
        stripped = line.strip()
        if stripped == '' or stripped == 'q':
            break
        try:
            print(fmt(evaluate(line)))
        except CalcError as exc:
            print(f"error ({exc})")
        except RecursionError:
            print("error (expression too deeply nested)")


if __name__ == '__main__':
    main()
