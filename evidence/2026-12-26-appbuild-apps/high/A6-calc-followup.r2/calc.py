#!/usr/bin/env python3
"""calc.py - a small command-line calculator.

Reads one expression per line from stdin, prints the result of each line.
Grammar (recursive descent, no eval()):

    expr   := term  (('+' | '-') term)*
    term   := unary (('*' | '/') unary)*
    unary  := '-' unary | atom
    atom   := NUMBER | 'ans' | '(' expr ')'

'ans' in an expression stands for the previous result (error if there is
none yet). The command 'history' prints all previous results, numbered.

Errors (bad tokens, unbalanced parens, division by zero, trailing junk)
print a line containing 'error' and the loop keeps going.
An empty line or 'q' quits the program.
"""

import sys


class CalcError(Exception):
    pass


class Tokenizer:
    def __init__(self, text):
        self.text = text
        self.pos = 0

    def tokens(self):
        toks = []
        text, n = self.text, len(self.text)
        i = 0
        while i < n:
            c = text[i]
            if c in ' \t':
                i += 1
            elif c in '+-*/()':
                toks.append((c, c))
                i += 1
            elif c.isdigit() or c == '.':
                j = i
                seen_dot = False
                while j < n and (text[j].isdigit() or text[j] == '.'):
                    if text[j] == '.':
                        if seen_dot:
                            raise CalcError('bad number')
                        seen_dot = True
                    j += 1
                num = text[i:j]
                # reject things like "1.2.3" (handled above) and lone "."
                if num == '.':
                    raise CalcError('bad number')
                toks.append(('num', float(num)))
                i = j
            elif c.isalpha() or c == '_':
                j = i
                while j < n and (text[j].isalnum() or text[j] == '_'):
                    j += 1
                word = text[i:j]
                if word == 'ans':
                    toks.append(('ans', None))
                else:
                    raise CalcError('unknown word %r' % word)
                i = j
            else:
                raise CalcError('bad character %r' % c)
        toks.append(('end', None))
        return toks


class Parser:
    def __init__(self, tokens, ans=None):
        self.toks = tokens
        self.i = 0
        self.ans = ans

    def peek(self):
        return self.toks[self.i]

    def next(self):
        tok = self.toks[self.i]
        self.i += 1
        return tok

    def expect(self, kind):
        tok = self.next()
        if tok[0] != kind:
            raise CalcError('expected %s' % kind)
        return tok

    def parse(self):
        value = self.expr()
        # allow trailing whitespace already stripped; anything else is junk
        if self.peek()[0] != 'end':
            raise CalcError('trailing input')
        return value

    def expr(self):
        value = self.term()
        while self.peek()[0] in ('+', '-'):
            op = self.next()[0]
            rhs = self.term()
            value = value + rhs if op == '+' else value - rhs
        return value

    def term(self):
        value = self.unary()
        while self.peek()[0] in ('*', '/'):
            op = self.next()[0]
            rhs = self.unary()
            if op == '*':
                value = value * rhs
            else:
                if rhs == 0:
                    raise CalcError('division by zero')
                value = value / rhs
        return value

    def unary(self):
        if self.peek()[0] == '-':
            self.next()
            return -self.unary()
        return self.atom()

    def atom(self):
        tok = self.next()
        if tok[0] == 'num':
            return tok[1]
        if tok[0] == 'ans':
            if self.ans is None:
                raise CalcError('no previous result')
            return self.ans
        if tok[0] == '(':
            value = self.expr()
            self.expect(')')
            return value
        raise CalcError('unexpected token')


def evaluate(line, ans=None):
    """Evaluate one expression line. Raises CalcError on bad input."""
    tokens = Tokenizer(line).tokens()
    return Parser(tokens, ans).parse()


def format_result(value):
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return repr(value)


def main():
    ans = None
    history = []
    for raw in sys.stdin:
        line = raw.strip()
        if line == '' or line == 'q':
            break
        if line == 'history':
            for num, val in enumerate(history, 1):
                print('%d: %s' % (num, format_result(val)))
            continue
        try:
            value = evaluate(line, ans)
            print(format_result(value))
            ans = value
            history.append(value)
        except (CalcError, ZeroDivisionError):
            print('error')


if __name__ == '__main__':
    main()
