#!/usr/bin/env python3
"""calc.py -- a tiny line-based calculator.

Reads one expression per line from stdin, evaluates each line with a
hand-written recursive-descent parser (no eval), and prints the result.

Supported syntax: + - * /, parentheses, unary minus/plus, decimal numbers,
and the word 'ans' (case-insensitive), which stands for the previous
successful result. The command 'history' prints all previous results,
numbered. An empty line or 'q' quits. Any invalid line prints a line
containing 'error' and the loop continues.
"""

import math
import re
import sys

NUMBER_RE = re.compile(r'\d+(?:\.\d*)?|\.\d+')
OPERATORS = '+-*/()'


class CalcError(Exception):
    """Raised for any invalid input or arithmetic problem in one line."""


def tokenize(text):
    """Turn one line into ('num', value) / (symbol, None) / ('ans', None) tokens."""
    tokens = []
    i, n = 0, len(text)
    while i < n:
        if text[i].isspace():
            i += 1
            continue
        if text[i:i + 3].lower() == 'ans':
            tokens.append(('ans', None))
            i += 3
            continue
        m = NUMBER_RE.match(text, i)
        if m:
            tokens.append(('num', float(m.group(0))))
            i = m.end()
        elif text[i] in OPERATORS:
            tokens.append((text[i], None))
            i += 1
        else:
            raise CalcError("unexpected character %r" % text[i])
    return tokens


def evaluate(text, ans_value=None):
    """Parse and evaluate one expression line; returns a float.

    Grammar (classic precedence):
        expr   := term (('+'|'-') term)*
        term   := factor (('*'|'/') factor)*
        factor := ('+'|'-') factor | '(' expr ')' | 'ans' | number

    ans_value is the previous result; None means there is none yet.
    """
    tokens = tokenize(text)
    pos = 0

    def peek():
        return tokens[pos][0] if pos < len(tokens) else None

    def advance():
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        return tok

    def expect(symbol):
        if peek() != symbol:
            raise CalcError("expected %r" % symbol)
        advance()

    def expr():
        value = term()
        while peek() in ('+', '-'):
            op = advance()[0]
            rhs = term()
            value = value + rhs if op == '+' else value - rhs
        return value

    def term():
        value = factor()
        while peek() in ('*', '/'):
            op = advance()[0]
            rhs = factor()
            if op == '*':
                value = value * rhs
            else:
                if rhs == 0:
                    raise CalcError("division by zero")
                value = value / rhs
        return value

    def factor():
        if peek() == '+':
            advance()
            return factor()
        if peek() == '-':
            advance()
            return -factor()
        if peek() == '(':
            advance()
            value = expr()
            expect(')')
            return value
        if peek() == 'ans':
            if ans_value is None:
                raise CalcError("no previous result")
            advance()
            return ans_value
        if peek() == 'num':
            return advance()[1]
        raise CalcError("expected a number")

    value = expr()
    if pos != len(tokens):
        raise CalcError("unexpected trailing input")
    return value


def format_result(value):
    """Print whole numbers without a trailing .0 (e.g. 3 instead of 3.0)."""
    if math.isfinite(value) and abs(value) < 1e16 and value == int(value):
        return str(int(value))
    return repr(value)


def main():
    sys.setrecursionlimit(10000)
    history = []
    for raw in sys.stdin:
        line = raw.strip()
        if not line or line.lower() == 'q':
            break
        if line.lower() == 'history':
            if not history:
                print("(no history)", flush=True)
            else:
                for index, value in enumerate(history, 1):
                    print("%d: %s" % (index, format_result(value)), flush=True)
            continue
        try:
            result = evaluate(line, history[-1] if history else None)
        except CalcError as exc:
            print("error: %s" % exc, flush=True)
        except RecursionError:
            print("error: expression too deeply nested", flush=True)
        else:
            history.append(result)
            print(format_result(result), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
