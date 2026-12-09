"""Minimal S-expression reader/writer for KiCad files.

KiCad files are S-expressions. Atoms are kept as Python str; quoted strings are
wrapped in QStr so they round-trip with quotes. Lists are Python lists.
"""
from __future__ import annotations


class QStr(str):
    """A string that was quoted in the source (or must be quoted on output)."""


def parse(text: str):
    pos = 0
    n = len(text)
    stack: list[list] = [[]]
    while pos < n:
        c = text[pos]
        if c in " \t\r\n":
            pos += 1
        elif c == "(":
            stack.append([])
            pos += 1
        elif c == ")":
            lst = stack.pop()
            stack[-1].append(lst)
            pos += 1
        elif c == '"':
            pos += 1
            buf = []
            while True:
                ch = text[pos]
                if ch == "\\":
                    nxt = text[pos + 1]
                    buf.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, "\\" + nxt))
                    pos += 2
                elif ch == '"':
                    pos += 1
                    break
                else:
                    buf.append(ch)
                    pos += 1
            stack[-1].append(QStr("".join(buf)))
        else:
            start = pos
            while pos < n and text[pos] not in ' \t\r\n()"':
                pos += 1
            stack[-1].append(text[start:pos])
    assert len(stack) == 1, "unbalanced parentheses"
    return stack[0][0] if len(stack[0]) == 1 else stack[0]


def _atom(a) -> str:
    if isinstance(a, QStr):
        return '"' + a.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if isinstance(a, float):
        s = f"{a:.6f}".rstrip("0").rstrip(".")
        return s if s not in ("-0", "") else "0"
    if isinstance(a, bool):
        return "yes" if a else "no"
    return str(a)


def dump(node, indent: int = 0) -> str:
    """Serialise with KiCad-like formatting (one sub-list per line when nested)."""
    if not isinstance(node, list):
        return _atom(node)
    if not node:
        return "()"
    simple = all(not isinstance(x, list) for x in node)
    if simple or (len(node) <= 4 and all(not isinstance(x, list) or all(not isinstance(y, list) for y in x) for x in node) and sum(len(x) if isinstance(x, list) else 1 for x in node) < 12):
        return "(" + " ".join(dump(x) if isinstance(x, list) else _atom(x) for x in node) + ")"
    pad = "  " * (indent + 1)
    head = []
    rest = []
    for x in node:
        if not isinstance(x, list) and not rest:
            head.append(_atom(x))
        else:
            rest.append(x)
    out = "(" + " ".join(head)
    for x in rest:
        out += "\n" + pad + (dump(x, indent + 1) if isinstance(x, list) else _atom(x))
    out += "\n" + "  " * indent + ")"
    return out


def find(node, key):
    """First direct child list whose head is key."""
    for x in node:
        if isinstance(x, list) and x and x[0] == key:
            return x
    return None


def find_all(node, key):
    return [x for x in node if isinstance(x, list) and x and x[0] == key]
