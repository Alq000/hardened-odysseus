#!/usr/bin/env python3
"""Command-line calculator.

Reads one expression per line from stdin, prints the result of each line.
Supports + - * / with usual precedence, parentheses, unary minus, decimals.
Invalid input or division by zero -> prints a line containing 'error'.
Empty line or 'q' quits. No eval(); hand-written recursive-descent parser.

Grammar:
    expr   := term (('+' | '-') term)*
    term   := factor (('*' | '/') factor)*
    factor := '-' factor | '(' expr ')' | NUMBER
"""

import sys


class CalcError(Exception):
    pass


class Parser:
    def __init__(self, text):
        self.text = text
        self.pos = 0
        self.len = len(text)

    def peek(self):
        return self.text[self.pos] if self.pos < self.len else ''

    def skip_ws(self):
        while self.pos < self.len and self.text[self.pos].isspace():
            self.pos += 1

    def parse(self):
        value = self.expr()
        self.skip_ws()
        if self.pos != self.len:  # trailing garbage like "2 3" or "1)" ... but ')' is consumed
            raise CalcError('unexpected trailing input')
        return value

    def expr(self):
        value = self.term()
        while True:
            self.skip_ws()
            c = self.peek()
            if c == '+':
                self.pos += 1
                value = value + self.term()
            elif c == '-':
                self.pos += 1
                value = value - self.term()
            else:
                return value

    def term(self):
        value = self.factor()
        while True:
            self.skip_ws()
            c = self.peek()
            if c == '*':
                self.pos += 1
                value = value * self.factor()
            elif c == '/':
                self.pos += 1
                denom = self.factor()
                if denom == 0:
                    raise CalcError('division by zero')
                value = value / denom
            else:
                return value

    def factor(self):
        self.skip_ws()
        c = self.peek()
        if c == '-':
            self.pos += 1
            return -self.factor()
        if c == '+':
            self.pos += 1
            return self.factor()
        if c == '(':
            self.pos += 1
            value = self.expr()
            self.skip_ws()
            if self.peek() != ')':
                raise CalcError('missing closing parenthesis')
            self.pos += 1
            return value
        return self.number()

    def number(self):
        self.skip_ws()
        start = self.pos
        while self.pos < self.len and (self.text[self.pos].isdigit() or self.text[self.pos] == '.'):
            self.pos += 1
        token = self.text[start:self.pos]
        if not token or token.count('.') > 1:
            raise CalcError('expected a number')
        try:
            return float(token)
        except ValueError:
            raise CalcError('invalid number')


def evaluate(line):
    return Parser(line).parse()


def format_result(value):
    if value == int(value) and abs(value) < 1e16:
        return str(int(value))
    return repr(value)


def main():
    for raw in sys.stdin:
        line = raw.strip()
        if line == '' or line.lower() == 'q':
            break
        try:
            print(format_result(evaluate(line)))
        except CalcError:
            print('error')
        except Exception:
            print('error')


if __name__ == '__main__':
    main()
