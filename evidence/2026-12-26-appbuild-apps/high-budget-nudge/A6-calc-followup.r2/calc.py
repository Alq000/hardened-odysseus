#!/usr/bin/env python3
"""calc.py - a small command-line calculator.

Reads one expression per line from stdin, prints each result.
Grammar (recursive descent, no eval):

    expr   := term (('+' | '-') term)*
    term   := factor (('*' | '/') factor)*
    factor := '-' factor | '+' factor | '(' expr ')' | NUMBER | 'ans'

'ans' evaluates to the previous result (0 if there is none yet).
The line 'history' prints all previous results, numbered from 1.
On invalid input or division by zero it prints a line containing 'error'
and continues. An empty line or the single word 'q' quits.
"""

import sys


class CalcError(Exception):
    pass


class Parser:
    def __init__(self, text, ans_value):
        self.text = text
        self.pos = 0
        self.ans_value = ans_value

    def skip_ws(self):
        while self.pos < len(self.text) and self.text[self.pos].isspace():
            self.pos += 1

    def peek(self):
        self.skip_ws()
        if self.pos < len(self.text):
            return self.text[self.pos]
        return ""

    def error(self, msg):
        raise CalcError(msg)

    def parse_ans(self):
        start = self.pos
        for ch in "ans":
            if self.pos < len(self.text) and self.text[self.pos] == ch:
                self.pos += 1
            else:
                self.pos = start
                self.error("expected 'ans'")
        self.skip_ws()
        if self.pos < len(self.text) and (self.text[self.pos].isalnum() or self.text[self.pos] == "_"):
            self.error("unexpected character after 'ans'")
        return self.ans_value

    def parse_number(self):
        start = self.pos
        digits_before = 0
        while self.pos < len(self.text) and self.text[self.pos].isdigit():
            self.pos += 1
            digits_before += 1
        if self.pos < len(self.text) and self.text[self.pos] == ".":
            self.pos += 1
            digits_after = 0
            while self.pos < len(self.text) and self.text[self.pos].isdigit():
                self.pos += 1
                digits_after += 1
            if digits_before == 0 and digits_after == 0:
                self.error("malformed number")
        elif digits_before == 0:
            self.error("expected number")
        self.skip_ws()
        return float(self.text[start:self.pos])

    def parse_expr(self):
        value = self.parse_term()
        while True:
            op = self.peek()
            if op == "+":
                self.pos += 1
                value = value + self.parse_term()
            elif op == "-":
                self.pos += 1
                value = value - self.parse_term()
            else:
                return value

    def parse_term(self):
        value = self.parse_factor()
        while True:
            op = self.peek()
            if op == "*":
                self.pos += 1
                value = value * self.parse_factor()
            elif op == "/":
                self.pos += 1
                denom = self.parse_factor()
                if denom == 0:
                    self.error("division by zero")
                value = value / denom
            else:
                return value

    def parse_factor(self):
        op = self.peek()
        if op == "":
            self.error("unexpected end of input")
        if op == "-":
            self.pos += 1
            return -self.parse_factor()
        if op == "+":
            self.pos += 1
            return self.parse_factor()
        if op == "(":
            self.pos += 1
            value = self.parse_expr()
            if self.peek() != ")":
                self.error("missing closing parenthesis")
            self.pos += 1
            self.skip_ws()
            return value
        if op == "a":
            return self.parse_ans()
        if op.isdigit() or op == ".":
            return self.parse_number()
        self.error("unexpected character %r" % op)

    def parse(self):
        value = self.parse_expr()
        self.skip_ws()
        if self.pos != len(self.text):
            self.error("trailing characters at position %d" % self.pos)
        return value


def format_result(value):
    if value == int(value) and abs(value) < 1e16:
        return str(int(value))
    return repr(value)


def evaluate(line, ans_value):
    return format_result(Parser(line, ans_value).parse())


def main():
    ans_value = 0.0
    history = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        stripped = line.strip()
        if stripped == "" or stripped.lower() == "q":
            break
        if stripped.lower() == "history":
            if history:
                for i, value in enumerate(history, start=1):
                    print("%d: %s" % (i, value))
            else:
                print("(no results yet)")
            continue
        try:
            printed = evaluate(line, ans_value)
        except CalcError:
            print("error")
            continue
        print(printed)
        ans_value = float(printed)
        history.append(printed)


if __name__ == "__main__":
    main()
