#!/usr/bin/env python3
"""calc.py - a small command-line calculator.

Reads one expression per line from stdin and prints the result of each line.

Grammar (recursive descent):
    expr   := term  (('+' | '-') term)*
    term   := factor (('*' | '/') factor)*
    factor := ('-' | '+') factor | '(' expr ')' | NUMBER | ANS

The word 'ans' in an expression stands for the previous result.
The line 'history' prints all previous results, numbered from 1.

Division by zero or malformed input prints a line containing 'error';
the program keeps going (error lines do not change 'ans' or the history).
An empty line or the line 'q' quits. No eval() is used on the input.
"""

import sys

EOF_TYPE = 'EOF'
NUMBER = 'NUMBER'
ANS = 'ANS'


class CalcError(Exception):
    pass


def tokenize(text):
    tokens = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c.isdigit() or (c == '.' and i + 1 < n and text[i + 1].isdigit()):
            start = i
            dots = 0
            while i < n and (text[i].isdigit() or text[i] == '.'):
                if text[i] == '.':
                    dots += 1
                    if dots > 1:
                        raise CalcError('bad number')
                i += 1
            num = text[start:i]
            if num == '.':
                raise CalcError('bad number')
            tokens.append((NUMBER, num))
        elif text.startswith('ans', i):
            # the whole word 'ans'; anything glued to it is invalid
            j = i + 3
            if j < n and (text[j].isalnum() or text[j] == '_' or text[j] == '.'):
                raise CalcError('unexpected character %r' % text[j])
            tokens.append((ANS, 'ans'))
            i = j
        elif c in '+-*/()':
            tokens.append((c, c))
            i += 1
        else:
            raise CalcError('unexpected character %r' % c)
    tokens.append((EOF_TYPE, None))
    return tokens


class Parser:
    def __init__(self, tokens, ans):
        self.tokens = tokens
        self.pos = 0
        self.ans = ans

    def peek(self):
        return self.tokens[self.pos]

    def advance(self):
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def expect(self, kind):
        tok = self.peek()
        if tok[0] != kind:
            raise CalcError('expected %s, got %r' % (kind, tok[1]))
        return self.advance()

    def expr(self):
        value = self.term()
        while self.peek()[0] in ('+', '-'):
            op = self.advance()[0]
            rhs = self.term()
            value = value + rhs if op == '+' else value - rhs
        return value

    def term(self):
        value = self.factor()
        while self.peek()[0] in ('*', '/'):
            op = self.advance()[0]
            rhs = self.factor()
            if op == '*':
                value = value * rhs
            else:
                if rhs == 0:
                    raise CalcError('division by zero')
                value = value / rhs
        return value

    def factor(self):
        tok = self.peek()
        if tok[0] == '-':
            self.advance()
            return -self.factor()
        if tok[0] == '+':
            self.advance()
            return self.factor()
        if tok[0] == '(':
            self.advance()
            value = self.expr()
            self.expect(')')
            return value
        if tok[0] == NUMBER:
            self.advance()
            return float(tok[1])
        if tok[0] == ANS:
            self.advance()
            if self.ans is None:
                raise CalcError('ans used before any result')
            return self.ans
        raise CalcError('unexpected token %r' % (tok[1],))

    def parse(self):
        value = self.expr()
        self.expect(EOF_TYPE)
        return value


def evaluate(text, ans=None):
    return Parser(tokenize(text), ans).parse()


def format_result(value):
    if value == int(value) and abs(value) < 1e16:
        return str(int(value))
    return repr(value)


def main():
    ans = None
    history = []
    for line in sys.stdin:
        text = line.strip()
        if text == '' or text == 'q':
            break
        if text == 'history':
            for num, value in enumerate(history, start=1):
                print('%d: %s' % (num, format_result(value)))
            continue
        try:
            value = evaluate(text, ans)
            print(format_result(value))
            ans = value
            history.append(value)
        except (CalcError, ZeroDivisionError, RecursionError):
            print('error')


if __name__ == '__main__':
    main()
