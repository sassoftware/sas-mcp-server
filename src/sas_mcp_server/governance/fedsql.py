# Copyright © 2026, SAS Institute Inc., Cary, NC, USA.  All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""The tables a FedSQL ``SELECT`` reads, for the privacy gate.

It reads every ``FROM`` and ``JOIN``, including those in subqueries, comma
lists, parenthesised joins and ``{options ...}`` blocks, and leaves out the
names a ``WITH`` clause defines. Quoted names keep their case and may contain
anything but a double quote.

It answers only what it is sure of. A query it can't read in full raises
:class:`Unreadable`, which the gate treats as unknown data, never as a query
that reads nothing.
"""

from __future__ import annotations

import re

__all__ = ["Unreadable", "tables_read"]


class Unreadable(ValueError):
    """The query uses a construct the reader does not follow."""


_TOKEN = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<comment>--[^\n]*|/\*.*?\*/)
  | (?P<string>'(?:[^']|'')*')
  | (?P<quoted>"(?:[^"]|"")+")
  | (?P<word>[A-Za-z_][A-Za-z0-9_$#@]*)
  | (?P<number>\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)
  | (?P<brace>\{[^{}]*\})
  | (?P<punct>[(),.;*])
  | (?P<op><>|<=|>=|!=|\|\||[-+/=<>%^~!&|:?])
    """,
    re.VERBOSE | re.DOTALL,
)

# Where a table list ends.
_STOP = {
    "where", "group", "order", "having", "limit", "union", "except", "intersect", "on", "using",
    "join", "inner", "left", "right", "full", "cross", "natural", "outer", "offset", "fetch",
    "window", "qualify",
}


# Functions whose arguments use FROM as a keyword, not for a table.
_FROM_FUNCTIONS = ("extract", "trim", "substring", "substr", "position", "overlay")


def _tokens(query: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    pos = 0
    while pos < len(query):
        m = _TOKEN.match(query, pos)
        if not m:
            raise Unreadable(f"unexpected character {query[pos]!r}")
        pos = m.end()
        kind = m.lastgroup or ""
        if kind in ("ws", "comment"):
            continue
        out.append((kind, m.group()))
    return out


def _name(tok: tuple[str, str]) -> str:
    kind, text = tok
    return text[1:-1].replace('""', '"') if kind == "quoted" else text


def _is_ident(tok: tuple[str, str] | None) -> bool:
    return tok is not None and tok[0] in ("word", "quoted")


def _kw(tok: tuple[str, str] | None, *words: str) -> bool:
    return tok is not None and tok[0] == "word" and tok[1].lower() in words


def tables_read(query: str) -> list[tuple[str | None, str]]:
    """``(library, table)`` for every table *query* reads, in order, without repeats.

    ``library`` is ``None`` for an unqualified name. Raises :class:`Unreadable`
    for anything the reader can't follow, such as a three-part name.
    """
    toks = _tokens(query)
    ctes: set[str] = set()
    found: list[tuple[str | None, str]] = []

    # Names a WITH clause defines: WITH name [(cols)] AS ( ... ), ...
    for i, tok in enumerate(toks):
        if _kw(tok, "with") or (tok == ("punct", ",") and ctes):
            j = i + 1
            if j < len(toks) and _kw(toks[j], "recursive"):
                j += 1
            if j < len(toks) and _is_ident(toks[j]):
                k = j + 1
                if k < len(toks) and toks[k] == ("punct", "("):
                    depth = 0
                    while k < len(toks):
                        depth += {"(": 1, ")": -1}.get(toks[k][1], 0) if toks[k][0] == "punct" else 0
                        k += 1
                        if depth == 0:
                            break
                if k < len(toks) and _kw(toks[k], "as"):
                    ctes.add(_name(toks[j]).lower())

    # The parenthesis each token sits in, and where each one closes.
    enclosing: list[int | None] = []
    closes: dict[int, int] = {}
    stack: list[int] = []
    for k, t in enumerate(toks):
        enclosing.append(stack[-1] if stack else None)
        if t == ("punct", "("):
            stack.append(k)
        elif t == ("punct", ")"):
            if not stack:
                raise Unreadable("unbalanced parentheses")
            closes[stack.pop()] = k
    if stack:
        raise Unreadable("unbalanced parentheses")

    def after_alias(j: int) -> int:
        while j < len(toks) and toks[j][0] == "brace":
            j += 1
        if j < len(toks) and _kw(toks[j], "as"):
            j += 1
        if j < len(toks) and _is_ident(toks[j]) and not _kw(toks[j], *_STOP):
            j += 1
        return j

    def table_at(j: int) -> int:
        """Read one item of a FROM list at *j*; return the index after it and its alias.

        A subquery or a parenthesised join is skipped to its closing
        parenthesis: the FROM and JOIN keywords inside it are read where they
        stand, and the first table of a join is read here.
        """
        if j < len(toks) and toks[j] == ("punct", "("):
            if not _kw(toks[j + 1] if j + 1 < len(toks) else None, "select", "with", "values"):
                table_at(j + 1)
            return after_alias(closes[j] + 1)
        if j >= len(toks) or not _is_ident(toks[j]):
            raise Unreadable("a FROM or JOIN without a table name")
        parts = [_name(toks[j])]
        j += 1
        while j + 1 < len(toks) and toks[j] == ("punct", ".") and _is_ident(toks[j + 1]):
            parts.append(_name(toks[j + 1]))
            j += 2
        if j < len(toks) and toks[j] == ("punct", "("):
            raise Unreadable(f"a table function ({'.'.join(parts)})")
        if len(parts) > 2:
            raise Unreadable(f"a three-part name ({'.'.join(parts)})")
        ref = (parts[0], parts[1]) if len(parts) == 2 else (None, parts[0])
        if not (ref[0] is None and ref[1].lower() in ctes) and ref not in found:
            found.append(ref)
        return after_alias(j)

    def in_query(k: int) -> bool:
        """Whether a FROM/JOIN at *k* belongs to a query (True) or a function (False)."""
        p = enclosing[k]
        while p is not None:
            after = toks[p + 1] if p + 1 < len(toks) else None
            before = toks[p - 1] if p > 0 else None
            if _kw(after, "select", "with", "values"):
                return True
            if _kw(before, *_FROM_FUNCTIONS) and _kw(toks[k], "from"):
                return False
            if _kw(before, "from", "join") or before in (("punct", ","), ("punct", "(")):
                p = enclosing[p]  # a parenthesised join: look one level out
                continue
            raise Unreadable(f"{toks[k][1].upper()} inside {before[1] if before else 'parentheses'}(...)")
        return True

    # Every FROM and JOIN is read where it stands, so a table list never
    # depends on what came before it.
    for i, tok in enumerate(toks):
        if _kw(tok, "from", "join") and in_query(i):
            j = table_at(i + 1)
            if _kw(tok, "from"):
                while j < len(toks) and toks[j] == ("punct", ","):
                    j = table_at(j + 1)
    return found
