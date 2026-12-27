#!/usr/bin/env python3
"""calc.py - a tiny command-line calculator.

Reads one expression per line from stdin, prints the result of each.
Supported: + - * / with usual precedence, parentheses, unary minus,
decimal numbers, and 'ans' meaning the previous result.
Division by zero and invalid input print 'error'.
The line 'history' prints all previous results, numbered.
An empty line or 'q' quits. No eval(); a recursive-descent parser is used.
"""

import sys


class CalcError(Exception):
    """Raised for any invalid expression or division by zero."""


# ------------------------- Tokenizer -------------------------

def tokenize(text):
    """Turn the input string into a list of tokens.

    Tokens are: ('num', float), ('name', 'ans') and one-character
    operator/paren strings. Raises CalcError on anything unexpected.
    """
    tokens = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ' \t':
            i += 1
        elif ch in '+-*/()':
            tokens.append(ch)
            i += 1
        elif ch.isdigit() or ch == '.':
            start = i
            seen_dot = False
            while i < n and (text[i].isdigit() or text[i] == '.'):
                if text[i] == '.':
                    if seen_dot:
                        raise CalcError('invalid number')
                    seen_dot = True
                i += 1
            lit = text[start:i]
            if lit == '.':
                raise CalcError('invalid number')
            tokens.append(('num', float(lit)))
        elif ch.isalpha():
            start = i
            while i < n and text[i].isalpha():
                i += 1
            tokens.append(('name', text[start:i]))
        else:
            raise CalcError('unexpected character: %r' % ch)
    return tokens


# ------------------------- Parser -------------------------
# Grammar (classic precedence climbing via recursive descent):
#   expr   := term (('+'|'-') term)*
#   term   := factor (('*'|'/') factor)*
#   factor := '-' factor | '(' expr ')' | number | 'ans'

class Parser:
    def __init__(self, tokens, ans):
        self.tokens = tokens
        self.pos = 0
        self.ans = ans

    def peek(self):
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def next(self):
        tok = self.peek()
        self.pos += 1
        return tok

    def expect(self, tok):
        got = self.next()
        if got != tok:
            raise CalcError("expected '%s'" % tok)
        return got

    def parse(self):
        value = self.expr()
        if self.peek() is not None:
            raise CalcError('unexpected trailing input')
        return value

    def expr(self):
        value = self.term()
        while self.peek() in ('+', '-'):
            op = self.next()
            rhs = self.term()
            if op == '+':
                value += rhs
            else:
                value -= rhs
        return value

    def term(self):
        value = self.factor()
        while self.peek() in ('*', '/'):
            op = self.next()
            rhs = self.factor()
            if op == '*':
                value *= rhs
            else:
                if rhs == 0:
                    raise CalcError('division by zero')
                value /= rhs
        return value

    def factor(self):
        tok = self.next()
        if tok is None:
            raise CalcError('unexpected end of expression')
        if tok == '-':
            return -self.factor()
        if tok == '(':
            value = self.expr()
            self.expect(')')
            return value
        if isinstance(tok, tuple):
            if tok[0] == 'num':
                return tok[1]
            if tok[0] == 'name':
                if tok[1] == 'ans':
                    return self.ans
                raise CalcError("unknown name '%s'" % tok[1])
        raise CalcError('unexpected token')


def evaluate(text, ans):
    return Parser(tokenize(text), ans).parse()


def format_result(value):
    """Print integers without a trailing .0."""
    if value == int(value) and abs(value) < 1e16:
        return str(int(value))
    return repr(value)


def main():
    ans = 0.0
    results = []
    for raw in sys.stdin:
        line = raw.strip()
        if line == '' or line == 'q':
            break
        if line == 'history':
            if results:
                for num, val in enumerate(results, start=1):
                    print('%d: %s' % (num, format_result(val)))
            else:
                print('(no results yet)')
            continue
        try:
            value = evaluate(line, ans)
        except CalcError:
            print('error')
            continue
        except (ValueError, OverflowError):
            print('error')
            continue
        results.append(value)
        ans = value
        print(format_result(value))


if __name__ == '__main__':
    main()
