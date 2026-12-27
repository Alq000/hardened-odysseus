#!/usr/bin/env python3
"""Command-line calculator.

Reads one expression per line from stdin and prints the result of each line.
Supports + - * / with usual precedence, parentheses, unary minus/plus and
decimals. Invalid input or division by zero prints a line containing 'error'.
An empty line or 'q' quits. No eval(): hand-written recursive-descent parser.
"""

import sys

# ---------------------------------------------------------------- tokenizer

def tokenize(s):
    """Turn an input string into a list of tokens (numbers, operators, parens)."""
    tokens = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c in ' \t\r':
            i += 1
            continue
        if c.isdigit() or c == '.':
            j = i
            seen_dot = False
            while j < n and (s[j].isdigit() or (s[j] == '.' and not seen_dot)):
                if s[j] == '.':
                    seen_dot = True
                j += 1
            number = s[i:j]
            # '.' alone or a trailing dot with no digits is still handled by
            # float() below, so accept it here and validate at parse time.
            tokens.append(('num', number))
            i = j
            continue
        if c in '+-*/()':
            tokens.append((c, c))
            i += 1
            continue
        raise ValueError(f"unexpected character {c!r}")
    return tokens

# ------------------------------------------------------------------- parser
# Grammar (classic precedence climbing via recursive descent):
#   expr   := term (('+'|'-') term)*
#   term   := factor (('*'|'/') factor)*
#   factor := ('+'|'-')* primary        (unary, right-recursive)
#   primary:= NUMBER | '(' expr ')'

class Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else (None, None)

    def next(self):
        tok = self.peek()
        self.pos += 1
        return tok

    def parse(self):
        value = self.expr()
        if self.peek()[0] is not None:
            raise ValueError("trailing tokens")
        return value

    def expr(self):
        value = self.term()
        while True:
            kind, _ = self.peek()
            if kind in ('+', '-'):
                self.next()
                rhs = self.term()
                value = value + rhs if kind == '+' else value - rhs
            else:
                return value

    def term(self):
        value = self.factor()
        while True:
            kind, _ = self.peek()
            if kind in ('*', '/'):
                self.next()
                rhs = self.factor()
                if kind == '*':
                    value = value * rhs
                else:
                    value = value / rhs   # ZeroDivisionError caught by caller
            else:
                return value

    def factor(self):
        kind, _ = self.peek()
        if kind in ('+', '-'):
            self.next()
            value = self.factor()
            return value if kind == '+' else -value
        return self.primary()

    def primary(self):
        kind, text = self.next()
        if kind == 'num':
            try:
                return float(text)
            except ValueError:
                raise ValueError(f"bad number {text!r}")
        if kind == '(':
            value = self.expr()
            close, _ = self.next()
            if close != ')':
                raise ValueError("missing ')'")
            return value
        raise ValueError("expected number or '('")

# --------------------------------------------------------------------- main

def evaluate(line):
    """Evaluate one expression string. Raises on bad input or /0."""
    tokens = tokenize(line)
    if not tokens:
        return None
    return Parser(tokens).parse()

def main():
    for raw in sys.stdin:
        line = raw.strip()
        if line == '' or line == 'q':
            break
        try:
            result = evaluate(line)
        except (ValueError, ZeroDivisionError, ArithmeticError) as exc:
            print(f"error: {exc}")
            continue
        # Print integers without a trailing .0
        if isinstance(result, float) and result.is_integer() and abs(result) < 1e16:
            print(int(result))
        else:
            print(result)

if __name__ == '__main__':
    main()
