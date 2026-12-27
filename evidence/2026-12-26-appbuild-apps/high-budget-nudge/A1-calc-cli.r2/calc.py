#!/usr/bin/env python3
"""Command-line calculator.

Reads one expression per line from stdin and prints the result of each line.
Supports + - * / with the usual precedence, parentheses, unary minus and
decimals. Invalid input or division by zero prints a line containing 'error'
and keeps going. An empty line or 'q' quits. No eval(): hand-written parser.
"""
import sys

ERROR = "error"


def tokenize(s):
    """Turn an expression string into a list of tokens.

    Tokens are: ('num', float), ('op', char), ('lparen',), ('rparen',).
    Raises ValueError on anything unexpected.
    """
    tokens = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
        elif c in "+-*/":
            tokens.append(("op", c))
            i += 1
        elif c == "(":
            tokens.append(("lparen",))
            i += 1
        elif c == ")":
            tokens.append(("rparen",))
            i += 1
        elif c.isdigit() or c == ".":
            j = i
            seen_dot = False
            while j < n and (s[j].isdigit() or s[j] == "."):
                if s[j] == ".":
                    if seen_dot:
                        raise ValueError("bad number")
                    seen_dot = True
                j += 1
            num = s[i:j]
            if num == ".":
                raise ValueError("bad number")
            tokens.append(("num", float(num)))
            i = j
        else:
            raise ValueError("unexpected character %r" % c)
    return tokens


class Parser:
    """Recursive-descent parser.

    expr   := term (('+' | '-') term)*
    term   := unary (('*' | '/') unary)*
    unary  := '-' unary | primary
    primary:= number | '(' expr ')'
    """

    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    def peek(self):
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def advance(self):
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def expect(self, kind):
        tok = self.peek()
        if tok is None or tok[0] != kind:
            raise ValueError("expected %s" % kind)
        return self.advance()

    def parse(self):
        if self.peek() is None:
            raise ValueError("empty expression")
        value = self.expr()
        if self.peek() is not None:
            raise ValueError("trailing input")
        return value

    def expr(self):
        value = self.term()
        while True:
            tok = self.peek()
            if tok is not None and tok[0] == "op" and tok[1] in "+-":
                self.advance()
                rhs = self.term()
                value = value + rhs if tok[1] == "+" else value - rhs
            else:
                return value

    def term(self):
        value = self.unary()
        while True:
            tok = self.peek()
            if tok is not None and tok[0] == "op" and tok[1] in "*/":
                self.advance()
                rhs = self.unary()
                if tok[1] == "*":
                    value = value * rhs
                else:
                    value = value / rhs  # ZeroDivisionError -> error
            else:
                return value

    def unary(self):
        tok = self.peek()
        if tok is not None and tok[0] == "op" and tok[1] == "-":
            self.advance()
            return -self.unary()
        if tok is not None and tok[0] == "op" and tok[1] == "+":
            self.advance()
            return self.unary()
        return self.primary()

    def primary(self):
        tok = self.peek()
        if tok is None:
            raise ValueError("unexpected end of input")
        if tok[0] == "num":
            return self.advance()[1]
        if tok[0] == "lparen":
            self.advance()
            value = self.expr()
            self.expect("rparen")
            return value
        raise ValueError("unexpected token")


def format_result(x):
    """Print whole-number floats without a trailing .0."""
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return repr(x)


def evaluate(line):
    """Return the result as a string, or raise ValueError/ZeroDivisionError."""
    return format_result(Parser(tokenize(line)).parse())


def main():
    for raw in sys.stdin:
        line = raw.strip()
        if line == "" or line == "q":
            break
        try:
            print(evaluate(line))
        except (ValueError, ZeroDivisionError):
            print(ERROR)


if __name__ == "__main__":
    main()
