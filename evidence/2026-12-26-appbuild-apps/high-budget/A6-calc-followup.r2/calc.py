#!/usr/bin/env python3
"""Command-line calculator.

Reads one expression per line from stdin, evaluates it, and prints the result.
Supports + - * /, unary minus, parentheses, decimals, and the word 'ans'
(meaning the previous result). The line 'history' prints all previous
results, numbered. Prints a line containing 'error' for invalid input or
division by zero. An empty line or 'q' quits. No eval() — a small
recursive-descent parser.
"""

import sys


# --- Tokenizer -----------------------------------------------------------

def tokenize(s):
    """Turn an expression string into a list of (kind, value) tokens."""
    tokens = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
        elif c.isdigit() or c == '.':
            j = i
            seen_dot = False
            while j < n and (s[j].isdigit() or s[j] == '.'):
                if s[j] == '.':
                    if seen_dot:
                        raise ValueError("bad number")
                    seen_dot = True
                j += 1
            text = s[i:j]
            if text == '.':
                raise ValueError("bad number")
            tokens.append(('num', float(text)))
            i = j
        elif c.isalpha() or c == '_':
            j = i
            while j < n and (s[j].isalnum() or s[j] == '_'):
                j += 1
            word = s[i:j]
            if word.lower() == 'ans':
                tokens.append(('ans', 'ans'))
            else:
                raise ValueError("unknown name %r" % word)
            i = j
        elif c in '+-*/':
            tokens.append(('op', c))
            i += 1
        elif c == '(':
            tokens.append(('lparen', c))
            i += 1
        elif c == ')':
            tokens.append(('rparen', c))
            i += 1
        else:
            raise ValueError("bad character %r" % c)
    tokens.append(('end', None))
    return tokens


# --- Parser (recursive descent) -----------------------------------------
#
#   expr   := term (('+'|'-') term)*
#   term   := factor (('*'|'/') factor)*
#   factor := '-' factor | '+' factor | '(' expr ')' | number | 'ans'
#

class Parser:
    def __init__(self, tokens, ans=None):
        self.tokens = tokens
        self.pos = 0
        self.ans = ans

    def peek(self):
        return self.tokens[self.pos]

    def next(self):
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse(self):
        value = self.expr()
        kind, _ = self.peek()
        if kind != 'end':
            raise ValueError("unexpected token")
        return value

    def expr(self):
        value = self.term()
        while self.peek() == ('op', '+') or self.peek() == ('op', '-'):
            op = self.next()[1]
            rhs = self.term()
            value = value + rhs if op == '+' else value - rhs
        return value

    def term(self):
        value = self.factor()
        while self.peek() == ('op', '*') or self.peek() == ('op', '/'):
            op = self.next()[1]
            rhs = self.factor()
            if op == '*':
                value = value * rhs
            else:
                if rhs == 0:
                    raise ZeroDivisionError()
                value = value / rhs
        return value

    def factor(self):
        kind, val = self.next()
        if kind == 'op' and val == '-':
            return -self.factor()
        if kind == 'op' and val == '+':
            return self.factor()
        if kind == 'num':
            return val
        if kind == 'ans':
            if self.ans is None:
                raise ValueError("no previous result")
            return self.ans
        if kind == 'lparen':
            value = self.expr()
            kind2, _ = self.next()
            if kind2 != 'rparen':
                raise ValueError("missing )")
            return value
        raise ValueError("unexpected token")


def evaluate(expr, ans=None):
    return Parser(tokenize(expr), ans).parse()


# --- REPL ----------------------------------------------------------------

def main():
    history = []
    ans = None
    for line in sys.stdin:
        s = line.strip()
        if s == '' or s.lower() == 'q':
            break
        if s.lower() == 'history':
            if not history:
                print("(no history)")
            for n, value in enumerate(history, 1):
                print("%d: %s" % (n, value))
            continue
        try:
            result = evaluate(s, ans)
            history.append(result)
            ans = result
            print(result)
        except ZeroDivisionError:
            print("error: division by zero")
        except Exception:
            print("error")


if __name__ == '__main__':
    main()
