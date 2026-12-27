#!/usr/bin/env python3
"""Command-line calculator: reads one expression per line from stdin.

Grammar (recursive descent, no eval):
    expr   := term (('+'|'-') term)*
    term   := factor (('*'|'/') factor)*
    factor := '-' factor | '(' expr ')' | NUMBER
"""

import sys


def tokenize(s):
    """Split a line into tokens: numbers, operators and parentheses."""
    tokens = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
        elif c.isdigit() or (c == '.' and i + 1 < n and s[i + 1].isdigit()):
            j = i
            seen_dot = False
            while j < n and (s[j].isdigit() or (s[j] == '.' and not seen_dot)):
                if s[j] == '.':
                    seen_dot = True
                j += 1
            tokens.append(('num', s[i:j]))
            i = j
        elif c in '+-*/()':
            tokens.append((c, c))
            i += 1
        else:
            raise ValueError("unexpected character %r" % c)
    return tokens


class Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else (None, None)

    def eat(self, kind):
        k, v = self.peek()
        if k != kind:
            raise ValueError("expected %r, got %r" % (kind, v))
        self.pos += 1
        return v

    def expr(self):
        value = self.term()
        while self.peek()[0] in ('+', '-'):
            op = self.eat(self.peek()[0])
            rhs = self.term()
            value = value + rhs if op == '+' else value - rhs
        return value

    def term(self):
        value = self.factor()
        while self.peek()[0] in ('*', '/'):
            op = self.eat(self.peek()[0])
            rhs = self.factor()
            if op == '*':
                value = value * rhs
            else:
                if rhs == 0:
                    raise ZeroDivisionError()
                value = value / rhs
        return value

    def factor(self):
        k, v = self.peek()
        if k == '-':
            self.eat('-')
            return -self.factor()
        if k == '+':
            self.eat('+')
            return self.factor()
        if k == '(':
            self.eat('(')
            value = self.expr()
            self.eat(')')
            return value
        if k == 'num':
            self.eat('num')
            return float(v)
        raise ValueError("unexpected token %r" % v)


def evaluate(line):
    tokens = tokenize(line)
    if not tokens:
        return None
    parser = Parser(tokens)
    value = parser.expr()
    if parser.pos != len(tokens):
        raise ValueError("trailing input")
    return value


def format_result(value):
    if value == int(value) and abs(value) < 1e16:
        return str(int(value))
    return repr(value)


def main():
    for line in sys.stdin:
        line = line.strip()
        if line == '' or line == 'q':
            break
        try:
            value = evaluate(line)
        except (ValueError, ZeroDivisionError):
            print('error')
        else:
            print(format_result(value))


if __name__ == '__main__':
    main()
