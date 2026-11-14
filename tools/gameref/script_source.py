#!/usr/bin/env python3
"""Parsing the source text of a FNV script into an explicit tree.

The game ships the source of every script in ``FalloutNV.esm`` (all 2,576
``SCPT`` records, and every quest/response fragment that has a body).  That
source is authored data: it is the same text the compiler in the modding tools
consumed.  This module turns it into a tree a small interpreter can run without
re-implementing the compiler's bytecode.

Why source and not bytecode?  Both are present, and the bytecode is the
authority on what the game actually ran.  But the bytecode's argument encoding
is declared per command (see the analysis in ``docs/UPSTREAM-GAMEPLAY.md``), so
decoding it needs a parameter table for every command - a table that no
permissively licensed source provides.  The source needs the same parameter
knowledge, but only to split ``Foo a b`` into arguments, which the parser can
do structurally and which the compiled bytes can then *check*: the companion
``audit.py`` compares control-flow counts between this tree and ``SCDA`` for
every script in the file.  A script whose source and bytecode disagree is not
executed.

The grammar implemented, from the shipped corpus:

    script      := header? declaration* block*
    header      := ('ScriptName' | 'scn') IDENT
    declaration := ('short'|'int'|'long'|'float'|'ref') IDENT
    block       := 'begin' EVENT argument* statement* 'end'
    statement   := 'set' lvalue 'to' expression
                 | 'if' expression 'then'? statement* ('elseif' expression statement*)*
                   ('else' statement*)? 'endif'
                 | 'while' expression statement* 'endwhile'
                 | 'return' expression?
                 | call
    call        := IDENT argument*
    lvalue      := IDENT ('.' IDENT)?
    expression  := or_expr
    or_expr     := and_expr ('||' and_expr)*
    and_expr    := compare ('&&' compare)*
    compare     := additive (('=='|'!='|'>'|'<'|'>='|'<=') additive)?
    additive    := multiplicative (('+'|'-') multiplicative)*
    multiplicative := unary (('*'|'/'|'%') unary)*
    unary       := '-' unary | primary
    primary     := NUMBER | STRING | '(...)' | reference

``reference`` covers ``name``, ``ref.var``, ``ref.function args`` and
``function args``.  Function arguments are parsed as primaries, because that is
how the compiler treats them: ``AddItem Stimpak 3`` is two arguments, not
``AddItem`` applied to ``Stimpak 3``.  Operators still bind, so
``Set x to a + b`` is arithmetic, and ``if GetItemCount X >= 5`` is a call with
one argument compared to five.

The parser is total: it never raises on a malformed script it did not expect.
It returns the statements it understood plus a list of diagnostics, so one odd
script in the base game cannot stop a whole-file audit.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import commands

KEYWORDS = {
    "scriptname", "scn", "begin", "end", "set", "to", "if", "elseif", "else",
    "endif", "while", "endwhile", "return", "short", "int", "long", "float",
    "ref",
}

EVENT_ARG_TYPES = {
    # Events whose begin line carries a reference argument.  The corpus uses
    # these spellings; anything else is kept as a bare event name.
    "onadd", "onactivate", "onsell", "ontrigger", "ontriggerenter",
    "ontriggerleave", "onhit", "onhitwith", "oncombatstart", "onequip",
    "onunequip", "ondeath", "onload", "ongamemode", "onmenumode",
    "onscriptexecute",
}

_BINARY = [
    ("||", "||"),
    ("&&", "&&"),
    ("==", "=="),
    ("!=", "!="),
    (">=", ">="),
    ("<=", "<="),
    (">", ">"),
    ("<", "<"),
    ("+", "+"),
    ("-", "-"),
    ("*", "*"),
    ("/", "/"),
    ("%", "%"),
]

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"\d+(?:\.\d+)?|\.\d+")


# --------------------------------------------------------------------------
# Tokens
# --------------------------------------------------------------------------

@dataclass(slots=True)
class Token:
    kind: str       # ident, number, string, op, newline, eof
    value: str
    line: int


def tokenize(text: str) -> tuple[list[Token], list[str]]:
    tokens: list[Token] = []
    errors: list[str] = []
    i = 0
    line = 1
    n = len(text)
    while i < n:
        c = text[i]
        if c in "\r\n":
            if c == "\r" and i + 1 < n and text[i + 1] == "\n":
                i += 1
            tokens.append(Token("newline", "\n", line))
            line += 1
            i += 1
            continue
        if c in " \t\f\v":
            i += 1
            continue
        if c == ";":
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if c in "'\"":
            j = i + 1
            buf = []
            while j < n and text[j] != c and text[j] not in "\r\n":
                buf.append(text[j])
                j += 1
            if j >= n or text[j] != c:
                errors.append(f"line {line}: unterminated string")
            tokens.append(Token("string", "".join(buf), line))
            i = j + 1 if j < n and text[j] == c else j
            continue
        if c.isdigit():
            # Identifiers may start with a digit in this corpus
            # (``REPCONHQFreeform.1stFloorAlarm``).  A run that contains a
            # letter is a name; a pure run of digits is a number.
            m = re.match(r"[A-Za-z0-9_]+", text[i:])
            assert m
            run = m.group(0)
            if any(ch.isalpha() or ch == "_" for ch in run):
                tokens.append(Token("ident", run, line))
                i += len(run)
                continue
            m = _NUMBER.match(text, i)
            assert m
            tokens.append(Token("number", m.group(0), line))
            i = m.end()
            continue
        if c == "." and i + 1 < n and text[i + 1].isdigit():
            # ``REPCONHQFreeform.1stFloorAlarm``: a member name may begin with
            # a digit, in which case the dot is not the start of a float.
            m = re.match(r"\.[A-Za-z0-9_]+", text[i:])
            assert m
            run = m.group(0)[1:]
            if any(ch.isalpha() or ch == "_" for ch in run):
                tokens.append(Token("op", ".", line))
                tokens.append(Token("ident", run, line))
                i += 1 + len(run)
                continue
            m = _NUMBER.match(text, i)
            assert m
            tokens.append(Token("number", m.group(0), line))
            i = m.end()
            continue
        if c.isalpha() or c == "_":
            m = _IDENT.match(text, i)
            assert m
            tokens.append(Token("ident", m.group(0), line))
            i = m.end()
            continue
        if c == ".":
            tokens.append(Token("op", ".", line))
            i += 1
            continue
        matched = False
        for op, _name in _BINARY:
            if text.startswith(op, i):
                tokens.append(Token("op", op, line))
                i += len(op)
                matched = True
                break
        if matched:
            continue
        if c in "()[],":   # arrays/parentheses; commas are tolerated no-ops
            tokens.append(Token("op", c, line))
            i += 1
            continue
        errors.append(f"line {line}: unexpected character {c!r}")
        i += 1
    tokens.append(Token("eof", "", line))
    return tokens, errors


# --------------------------------------------------------------------------
# AST
# --------------------------------------------------------------------------

def _expr(t: str, **kwargs) -> dict[str, Any]:
    d: dict[str, Any] = {"t": t}
    d.update(kwargs)
    return d


@dataclass(slots=True)
class Block:
    event: str = ""
    args: list[str] = field(default_factory=list)
    body: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class Script:
    name: str = ""
    variables: list[tuple[str, str]] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "variables": [{"name": n, "type": t} for n, t in self.variables],
            "blocks": [
                {"event": b.event, "args": b.args, "body": b.body}
                for b in self.blocks
            ],
            "diagnostics": self.diagnostics,
        }


class _Parser:
    def __init__(self, text: str):
        self.tokens, self.errors = tokenize(text)
        self.pos = 0
        # Inside a command's argument list a bare identifier is a value, not a
        # call that swallows what follows.  The compiler knows each command's
        # arity; without that table, this flag is what makes
        # ``SetObjectiveDisplayed VMS16b 10 1`` three arguments and not one call
        # ``VMS16b(10, 1)``.
        self.in_argument = False

    # -- token helpers ---------------------------------------------------

    @property
    def tok(self) -> Token:
        return self.tokens[self.pos]

    def peek(self, k: int = 1) -> Token:
        p = min(self.pos + k, len(self.tokens) - 1)
        return self.tokens[p]

    def next(self) -> Token:
        t = self.tokens[self.pos]
        if t.kind != "eof":
            self.pos += 1
        return t

    def skip_newlines(self) -> None:
        while self.tok.kind == "newline":
            self.pos += 1

    def at_ident(self, *names: str) -> bool:
        return (self.tok.kind == "ident"
                and self.tok.value.lower() in names)

    def eat_ident(self, *names: str) -> bool:
        if self.at_ident(*names):
            self.next()
            return True
        return False

    def is_op(self, op: str) -> bool:
        return self.tok.kind == "op" and self.tok.value == op

    def eat_op(self, op: str) -> bool:
        if self.is_op(op):
            self.next()
            return True
        return False

    def error(self, message: str) -> None:
        # A malformed script can produce the same complaint on every token;
        # cap the list so a whole-file audit reports the first problems, not a
        # million copies of one.
        if len(self.errors) < 200:
            self.errors.append(f"line {self.tok.line}: {message}")

    def end_statement(self) -> None:
        """Consume to the end of the logical line, reporting leftovers."""
        if self.tok.kind in ("newline", "eof"):
            self.skip_newlines()
            return
        self.error(f"unexpected {self.tok.value!r} after statement")
        while self.tok.kind not in ("newline", "eof"):
            self.next()
        self.skip_newlines()

    # -- top level -------------------------------------------------------

    def parse(self) -> Script:
        script = Script()
        self.skip_newlines()
        if self.eat_ident("scriptname", "scn"):
            # Script names may start with a digit (``scn 12GaCoinShotScript``),
            # which the identifier rule rejects; take the rest of the line.
            parts = []
            while self.tok.kind not in ("newline", "eof"):
                parts.append(self.next().value)
            script.name = "".join(parts)
            if not script.name:
                self.error("script name expected")
        self.end_statement()

        while True:
            self.skip_newlines()
            if self.tok.kind == "eof":
                break
            if self.at_ident("short", "int", "long", "float", "ref"):
                vtype = self.next().value.lower()
                if self.tok.kind == "ident":
                    script.variables.append((self.next().value, vtype))
                else:
                    self.error("variable name expected")
                self.end_statement()
                continue
            if self.at_ident("begin"):
                script.blocks.append(self.parse_block())
                continue
            if self.at_ident("end"):
                # A stray `end` is harmless at top level; the compiler allows
                # trailing comments but not this, so record it.
                self.error("unexpected 'end'")
                self.next()
                self.end_statement()
                continue
            self.error(f"unexpected {self.tok.value!r} at top level")
            self.end_statement()
        script.diagnostics.extend(self.errors)
        return script

    def parse_block(self) -> Block:
        self.next()  # begin
        block = Block()
        if self.tok.kind == "ident":
            block.event = self.next().value
        else:
            self.error("event name expected")
        while self.tok.kind == "ident" or self.tok.kind == "number":
            block.args.append(self.next().value)
        self.end_statement()
        block.body = self.parse_statements({"end"})
        self.eat_ident("end")
        self.end_statement()
        return block

    # -- statements ------------------------------------------------------

    def parse_statements(self, terminators: set[str]) -> list[dict[str, Any]]:
        body: list[dict[str, Any]] = []
        while True:
            self.skip_newlines()
            if self.tok.kind == "eof":
                self.error(f"unexpected end of script, expected {terminators}")
                return body
            if self.at_ident(*terminators):
                return body
            stmt = self.parse_statement()
            if stmt is not None:
                body.append(stmt)
        return body

    def parse_statement(self) -> dict[str, Any] | None:
        if self.at_ident("set"):
            self.next()
            target = self.parse_lvalue()
            if not self.eat_ident("to"):
                self.error("'to' expected after set target")
            value = self.parse_expression()
            self.end_statement()
            return {"op": "set", "target": target, "value": value}
        if self.at_ident("if"):
            return self.parse_if()
        if self.at_ident("while"):
            self.next()
            cond = self.parse_expression()
            self.end_statement()
            body = self.parse_statements({"endwhile"})
            self.eat_ident("endwhile")
            self.end_statement()
            return {"op": "while", "cond": cond, "body": body}
        if self.at_ident("return"):
            self.next()
            value = None
            if self.tok.kind != "newline" and self.tok.kind != "eof":
                value = self.parse_expression()
            self.end_statement()
            return {"op": "return", "value": value}
        if self.at_ident("elseif", "else", "endif", "end", "endwhile"):
            self.error(f"unexpected {self.tok.value!r}")
            self.next()
            self.end_statement()
            return None
        # Everything else is a command call.  An identifier that is not
        # followed by anything is still a call with no arguments.
        if self.tok.kind == "ident":
            expr = self.parse_primary()
            self.end_statement()
            return {"op": "expr", "value": expr}
        self.error(f"unexpected {self.tok.value!r} at start of statement")
        self.end_statement()
        return None

    def parse_if(self) -> dict[str, Any]:
        self.next()  # if
        cond = self.parse_expression()
        self.eat_ident("then")
        self.end_statement()
        then = self.parse_statements({"elseif", "else", "endif"})
        node = {"op": "if", "cond": cond, "then": then,
                "elseif": [], "else": None}
        while self.at_ident("elseif"):
            self.next()
            e_cond = self.parse_expression()
            self.eat_ident("then")
            self.end_statement()
            e_body = self.parse_statements({"elseif", "else", "endif"})
            node["elseif"].append({"cond": e_cond, "body": e_body})
        if self.at_ident("else"):
            self.next()
            # Some shipped scripts write ``Else if <condition>`` on one line.
            # The compiler treats it as ``elseif``; so do we, but only when no
            # newline separates the two words.
            if self.at_ident("if"):
                self.next()
                cond = self.parse_expression()
                self.eat_ident("then")
                self.end_statement()
                body = self.parse_statements({"elseif", "else", "endif"})
                node["elseif"].append({"cond": cond, "body": body})
            else:
                self.end_statement()
                node["else"] = self.parse_statements({"endif"})
        if not self.eat_ident("endif"):
            self.error("'endif' expected")
        self.end_statement()
        return node

    # -- lvalues and expressions ----------------------------------------

    def parse_lvalue(self) -> dict[str, Any]:
        if self.tok.kind != "ident":
            self.error("variable name expected")
            return _expr("ident", name="?")
        name = self.next().value
        if self.eat_op("."):
            if self.tok.kind == "ident":
                return _expr("member", base=name, name=self.next().value)
            self.error("member name expected after '.'")
        return _expr("ident", name=name)

    def parse_expression(self) -> dict[str, Any]:
        return self.parse_binary(0)

    def parse_binary(self, level: int) -> dict[str, Any]:
        # Levels, loosest first: ||, &&, comparisons, + -, * / %.
        levels = [{"||"}, {"&&"}, {"==", "!=", ">", ">=", "<", "<="},
                  {"+", "-"}, {"*", "/", "%"}]
        if level >= len(levels):
            return self.parse_unary()
        left = self.parse_binary(level + 1)
        while self.tok.kind == "op" and self.tok.value in levels[level]:
            # An operator with nothing after it is not an operator: the shipped
            # corpus has a lone ``*`` argument (``ApplyImageSpaceModifier X *``)
            # and truncated lines.  Stop and let the caller report the leftover.
            nxt = self.peek()
            if nxt.kind in ("newline", "eof") or (
                    nxt.kind == "op" and nxt.value in (")", "]", ",")):
                break
            op = self.next().value
            right = self.parse_binary(level + 1)
            left = _expr("binary", op=op, left=left, right=right)
        return left

    def parse_unary(self) -> dict[str, Any]:
        if self.is_op("-"):
            self.next()
            return _expr("unary", op="-", value=self.parse_unary())
        return self.parse_primary()

    def parse_primary(self) -> dict[str, Any]:
        if self.is_op("("):
            self.next()
            value = self.parse_expression()
            if not self.eat_op(")"):
                self.error("')' expected")
            return value
        if self.tok.kind == "number":
            text = self.next().value
            if "." in text:
                return _expr("float", value=float(text), text=text)
            return _expr("int", value=int(text), text=text)
        if self.tok.kind == "string":
            return _expr("string", value=self.next().value)
        if self.tok.kind != "ident":
            self.error(f"expression expected, got {self.tok.value!r}")
            return _expr("int", value=0, text="0")
        name = self.next().value
        if self.eat_op("."):
            if self.tok.kind != "ident":
                self.error("member name expected")
                return _expr("ident", name=name)
            member = self.next().value
            recv = _expr("ident", name=name)
            if self.in_argument:
                return _expr("member", base=name, name=member)
            n = commands.arity(member)
            if n is not None:
                return _expr("call", name=member, recv=recv,
                             args=self.parse_arity_args(n))
            if self._next_starts_term():
                args = self.parse_call_args()
                if args:
                    return _expr("call", name=member, recv=recv, args=args)
            return _expr("member", base=name, name=member)
        if not self.in_argument:
            n = commands.arity(name)
            if n is not None:
                return _expr("call", name=name, recv=None,
                             args=self.parse_arity_args(n))
            if self._next_starts_term():
                args = self.parse_call_args()
                if args:
                    return _expr("call", name=name, recv=None, args=args)
        return _expr("ident", name=name)

    def _next_starts_term(self) -> bool:
        """True when the next token can begin a function argument.

        ``-`` does not count: ``a - b`` in an expression is subtraction, not a
        call to ``a`` with a negative argument.  A known command handles its
        negative arguments through its declared arity instead.
        """
        if self.tok.kind in ("ident", "number", "string"):
            return True
        return self.tok.kind == "op" and self.tok.value == "("

    def parse_arity_args(self, maximum: int) -> list[dict[str, Any]]:
        """Parse up to ``maximum`` argument terms for a known command.

        Arguments in the shipped scripts are terms: a literal, a reference, a
        member access, or a parenthesised expression.  Reading the declared
        number is what makes ``SetPos X -100`` two arguments and
        ``GetObjectiveCompleted Q 30 == 0`` a call followed by a comparison.
        Many commands have optional trailing arguments (``SetEnemy A B`` and
        ``SetEnemy A B 1 0`` both occur), so the list simply ends when the next
        token cannot begin a term.
        """
        args: list[dict[str, Any]] = []
        for _ in range(maximum):
            if self.tok.kind == "op" and self.tok.value == ",":
                self.next()
            if not self._can_start_term():
                break
            saved = self.in_argument
            self.in_argument = True
            try:
                if (self.tok.kind == "op" and self.tok.value == "*"
                        and self.peek().kind in ("newline", "eof")):
                    self.next()
                    args.append(_expr("ident", name="*"))
                elif self.is_op("("):
                    args.append(self.parse_expression())
                else:
                    args.append(self.parse_unary())
            finally:
                self.in_argument = saved
        return args

    def _can_start_term(self) -> bool:
        if self.tok.kind in ("ident", "number", "string"):
            return True
        if self.tok.kind != "op":
            return False
        return self.tok.value in ("(", "-", "*")

    def _arg_expr(self) -> dict[str, Any]:
        saved = self.in_argument
        self.in_argument = True
        try:
            return self.parse_expression()
        finally:
            self.in_argument = saved

    def parse_call_args(self) -> list[dict[str, Any]]:
        """Parse space-separated argument primaries.

        A new argument starts only at a token that can begin a primary; an
        operator always continues the previous argument, and a terminator
        (newline, ')', or a block keyword) ends the list.  That is the rule the
        shipped scripts need: ``AddItem Stimpak 3`` has two arguments, while
        ``Set x to a + b`` is arithmetic.

        ``-`` is always binary when it follows an argument: subtraction is far
        more common in the corpus than a negative literal argument.  A negative
        literal is still parsed when it starts the argument list.
        """
        args: list[dict[str, Any]] = []
        while True:
            if self.tok.kind in ("newline", "eof"):
                break
            if self.tok.kind == "op" and self.tok.value in (")", "]"):
                break
            if self.tok.kind == "op" and self.tok.value == ",":
                # Commas are optional separators; the compiler accepts them and
                # some shipped scripts write ``StartConversation Player, Greeting``.
                self.next()
                continue
            if self.tok.kind == "ident" and self.tok.value.lower() in (
                    "to", "then", "elseif", "else", "endif", "endwhile",
                    "end", "begin"):
                break
            # ``ApplyImageSpaceModifier ... *`` passes a lone ``*`` meaning
            # "all modifiers"; it is not multiplication because nothing
            # follows it on the line.
            if (self.tok.kind == "op" and self.tok.value == "*"
                    and self.peek().kind in ("newline", "eof", "op")):
                if self.peek().kind != "op" or self.peek().value in (")", "]"):
                    self.next()
                    args.append(_expr("ident", name="*"))
                    continue
            if args and self.tok.kind == "op" and self.tok.value in (
                    "+", "-", "*", "/", "%", "==", "!=", ">", ">=", "<",
                    "<=", "&&", "||"):
                # ``SetPos X -100`` is a negative literal argument, while
                # ``a - b`` is subtraction.  In an argument list a ``-``
                # followed directly by a number is the former: commands take
                # negative constants far more often than they do arithmetic
                # across argument boundaries.
                if (self.tok.value == "-" and self.peek().kind == "number"
                        and self.peek().value[0].isdigit()):
                    self.next()
                    args.append(_expr("unary", op="-",
                                      value=self.parse_unary()))
                    continue
                op = self.next().value
                right = self._arg_expr()
                args[-1] = _expr("binary", op=op, left=args[-1], right=right)
                continue
            if self.tok.kind == "op" and self.tok.value in ("(", "-"):
                args.append(self._arg_expr())
                continue
            if self.tok.kind in ("ident", "number", "string"):
                args.append(self._arg_expr())
                continue
            break
        return args


def parse_source(text: str) -> Script:
    return _Parser(text).parse()


def parse_fragment(text: str) -> Script:
    """Parse a quest stage or dialogue result script.

    These sources are bare statement lists: they have no ``scn`` header and no
    ``begin`` block, because the compiler folds them into the owning quest's
    script with a dispatcher.  A fragment is wrapped in one synthetic block so
    the interpreter sees the same shape as a real script.
    """
    p = _Parser(text)
    body: list[dict[str, Any]] = []
    while True:
        p.skip_newlines()
        if p.tok.kind == "eof":
            break
        stmt = p.parse_statement()
        if stmt is not None:
            body.append(stmt)
    script = Script(name="", blocks=[Block(event="fragment", body=body)])
    script.diagnostics.extend(p.errors)
    return script


# --------------------------------------------------------------------------
# Pretty printer, used by the tests and by the audit report
# --------------------------------------------------------------------------

def print_expression(expr: dict[str, Any]) -> str:
    t = expr["t"]
    if t in ("int", "float"):
        return expr.get("text") or str(expr["value"])
    if t == "string":
        return '"' + expr["value"] + '"'
    if t == "ident":
        return expr["name"]
    if t == "member":
        return f"{expr['base']}.{expr['name']}"
    if t == "unary":
        return f"(-{print_expression(expr['value'])})"
    if t == "binary":
        return (f"({print_expression(expr['left'])} {expr['op']} "
                f"{print_expression(expr['right'])})")
    if t == "call":
        recv = print_expression(expr["recv"]) + "." if expr["recv"] else ""
        args = " ".join(print_expression(a) for a in expr["args"])
        return f"{recv}{expr['name']} {args}".strip()
    return f"<{t}>"


def print_statements(body: list[dict[str, Any]], indent: int = 0) -> str:
    pad = "  " * indent
    out = []
    for stmt in body:
        op = stmt["op"]
        if op == "set":
            out.append(f"{pad}set {print_expression(stmt['target'])} to "
                       f"{print_expression(stmt['value'])}")
        elif op == "expr":
            out.append(f"{pad}{print_expression(stmt['value'])}")
        elif op == "return":
            v = stmt.get("value")
            out.append(f"{pad}return" + (f" {print_expression(v)}" if v else ""))
        elif op == "while":
            out.append(f"{pad}while {print_expression(stmt['cond'])}")
            out.append(print_statements(stmt["body"], indent + 1))
            out.append(f"{pad}endwhile")
        elif op == "if":
            out.append(f"{pad}if {print_expression(stmt['cond'])}")
            out.append(print_statements(stmt["then"], indent + 1))
            for branch in stmt["elseif"]:
                out.append(f"{pad}elseif {print_expression(branch['cond'])}")
                out.append(print_statements(branch["body"], indent + 1))
            if stmt["else"] is not None:
                out.append(f"{pad}else")
                out.append(print_statements(stmt["else"], indent + 1))
            out.append(f"{pad}endif")
    return "\n".join(x for x in out if x)


def count_nodes(body: list[dict[str, Any]]) -> dict[str, int]:
    """Count statement kinds, recursively.  Used to check the tree against SCDA."""
    counts = {"set": 0, "if": 0, "elseif": 0, "else": 0, "while": 0,
              "call": 0, "return": 0}

    def walk_expr(e):
        if e["t"] == "call":
            counts["call"] += 1
            for a in e["args"]:
                walk_expr(a)
        elif e["t"] == "binary":
            walk_expr(e["left"])
            walk_expr(e["right"])
        elif e["t"] == "unary":
            walk_expr(e["value"])

    for stmt in body:
        op = stmt["op"]
        if op == "expr":
            walk_expr(stmt["value"])
        elif op == "set":
            counts["set"] += 1
            walk_expr(stmt["value"])
        elif op == "if":
            counts["if"] += 1
            counts["elseif"] += len(stmt["elseif"])
            counts["else"] += 1 if stmt["else"] is not None else 0
            walk_expr(stmt["cond"])
            for b in stmt["elseif"]:
                walk_expr(b["cond"])
            for sub in [stmt["then"]] + [b["body"] for b in stmt["elseif"]] \
                    + ([stmt["else"]] if stmt["else"] is not None else []):
                for k, v in count_nodes(sub).items():
                    counts[k] += v
        elif op == "while":
            counts["while"] += 1
            walk_expr(stmt["cond"])
            for k, v in count_nodes(stmt["body"]).items():
                counts[k] += v
        elif op == "return":
            counts["return"] += 1
            if stmt.get("value"):
                walk_expr(stmt["value"])
    return counts


if __name__ == "__main__":
    import sys

    source = sys.stdin.read() if len(sys.argv) < 2 else open(
        sys.argv[1], encoding="latin-1").read()
    script = parse_source(source)
    print(script.to_dict()["name"], "->", len(script.blocks), "blocks")
    for d in script.diagnostics:
        print("  ", d)
    for block in script.blocks:
        print(f"begin {block.event} {' '.join(block.args)}")
        print(print_statements(block.body, 1))
        print("end")
