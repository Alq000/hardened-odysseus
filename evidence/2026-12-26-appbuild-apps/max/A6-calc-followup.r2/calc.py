#!/usr/bin/env python3
"""calc.py -- tiny command-line calculator.

Reads one expression per line from stdin and prints the result of each line.

Supported syntax:
    +  -  *  /        (usual precedence: * and / bind tighter than + and -,
                       arithmetic is left-associative)
    parentheses ( )
    unary minus      (e.g. -5, 2*-3, 3--2, -(1+2))
    decimal numbers  (e.g. 0.5, .5, 1., 3.14)
    ans              the result of the previous successful line
                     (error: no previous result, if used before one exists)

Command (a whole line by itself):
    history          print all previous results, numbered from 1

Behaviour:
    * invalid input or division by zero -> prints a line containing 'error'
      and the program keeps going (no crash)
    * 'ans' only changes on successful lines; a failed line leaves it unchanged
    * an empty line or 'q' quits
    * no eval(): hand-written tokenizer + recursive-descent parser
"""

import sys


class CalcError(Exception):
    """Any parse or evaluation problem: caught per line and reported as error."""


# ---------------------------------------------------------------- tokenizer
def tokenize(text):
    """Turn a line of input into tokens: ('num', float), ('ans', None)
    or (char, char)."""
    tokens = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c in "+-*/()":
            tokens.append((c, c))
            i += 1
        elif c.isdigit() or c == ".":
            start = i
            seen_dot = False
            while i < n and (text[i].isdigit() or (text[i] == "." and not seen_dot)):
                if text[i] == ".":
                    seen_dot = True
                i += 1
            num = text[start:i]
            try:
                value = float(num)
            except ValueError:
                raise CalcError("invalid number '%s'" % num)
            tokens.append(("num", value))
        elif c.isalpha():
            start = i
            while i < n and (text[i].isalnum() or text[i] == "_"):
                i += 1
            word = text[start:i]
            if word != "ans":
                raise CalcError("unknown word '%s'" % word)
            tokens.append(("ans", None))
        else:
            raise CalcError("unexpected character '%s'" % c)
    return tokens


# ------------------------------------------------------------------- parser
class Parser:
    """Recursive-descent parser for the grammar:

        expr   := term  (('+'|'-') term)*
        term   := factor (('*'|'/') factor)*
        factor := '-' factor | '(' expr ')' | 'ans' | number
    """

    def __init__(self, tokens, history=None):
        self.tokens = tokens
        self.pos = 0
        self.history = history if history is not None else []

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def advance(self):
        tok = self.peek()
        self.pos += 1
        return tok

    def expect(self, kind):
        tok = self.advance()
        if tok is None or tok[0] != kind:
            raise CalcError("expected '%s'" % kind)
        return tok

    def parse(self):
        if not self.tokens:
            raise CalcError("empty expression")
        value = self.expr()
        if self.peek() is not None:
            raise CalcError("unexpected trailing input")
        return value

    def expr(self):
        value = self.term()
        while True:
            tok = self.peek()
            if tok is not None and tok[0] in ("+", "-"):
                self.advance()
                rhs = self.term()
                value = value + rhs if tok[0] == "+" else value - rhs
            else:
                return value

    def term(self):
        value = self.factor()
        while True:
            tok = self.peek()
            if tok is not None and tok[0] in ("*", "/"):
                self.advance()
                rhs = self.factor()
                if tok[0] == "*":
                    value = value * rhs
                else:
                    if rhs == 0:
                        raise CalcError("division by zero")
                    value = value / rhs
            else:
                return value

    def factor(self):
        tok = self.advance()
        if tok is None:
            raise CalcError("unexpected end of expression")
        kind, value = tok
        if kind == "-":                       # unary minus (right-associative)
            return -self.factor()
        if kind == "+":                       # tolerate unary plus too
            return self.factor()
        if kind == "(":
            inner = self.expr()
            self.expect(")")
            return inner
        if kind == "ans":                     # previous successful result
            if not self.history:
                raise CalcError("no previous result")
            return self.history[-1]
        if kind == "num":
            return value
        raise CalcError("syntax error")


# ------------------------------------------------------------------ output
def format_result(x):
    """Print whole-number results without a trailing .0, floats as repr()."""
    if x != x or x == float("inf") or x == float("-inf"):
        return repr(x)                      # nan / inf cannot be int()'d
    if x == int(x) and abs(x) < 1e16:
        return str(int(x))
    return repr(x)


def evaluate(line, history):
    return Parser(tokenize(line), history).parse()


# -------------------------------------------------------------------- main
def main():
    interactive = sys.stdin.isatty()
    results = []                            # every successful result, in order
    while True:
        if interactive:
            sys.stdout.write("calc> ")
            sys.stdout.flush()
        raw = sys.stdin.readline()
        if raw == "":                       # EOF: quit quietly
            break
        line = raw.strip()
        if line == "" or line == "q":       # empty line or 'q': quit
            break
        if line == "history":               # command: list previous results
            if not results:
                print("(no results yet)")
            else:
                for idx, val in enumerate(results, 1):
                    print("%d: %s" % (idx, format_result(val)))
            continue
        try:
            value = evaluate(line, results)
            results.append(value)           # 'ans' := this value from now on
            print(format_result(value))
        except CalcError as exc:
            print("error: %s" % exc)        # failed line leaves 'ans' unchanged
        except Exception as exc:            # belt and braces: never crash
            print("error: %s" % exc)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
