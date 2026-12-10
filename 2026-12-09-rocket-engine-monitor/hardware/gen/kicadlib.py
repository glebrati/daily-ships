"""Read symbols (pins, alternates, default footprint) from KiCad libraries."""
from __future__ import annotations

import copy
import functools
import os

from sexpr import QStr, find, find_all, parse

SYM_DIR = os.environ.get("KICAD7_SYMBOL_DIR", "/usr/share/kicad/symbols")
FP_DIR = os.environ.get("KICAD7_FOOTPRINT_DIR", "/usr/share/kicad/footprints")


@functools.lru_cache(maxsize=None)
def load_lib(lib: str):
    with open(os.path.join(SYM_DIR, lib + ".kicad_sym"), encoding="utf-8") as f:
        return parse(f.read())


def raw_symbol(lib: str, name: str):
    root = load_lib(lib)
    for s in find_all(root, "symbol"):
        if s[1] == name:
            return s
    raise KeyError(f"{lib}:{name} not found")


def resolved_symbol(lib: str, name: str):
    """Return symbol s-expr with 'extends' flattened (graphics/pins from parent)."""
    s = copy.deepcopy(raw_symbol(lib, name))
    ext = find(s, "extends")
    if not ext:
        return s
    parent = resolved_symbol(lib, ext[1])
    out = [x for x in s if not (isinstance(x, list) and x and x[0] == "extends")]
    child_props = {p[1]: p for p in find_all(out, "property")}
    merged = ["symbol", QStr(name)]
    for x in parent[2:]:
        if isinstance(x, list) and x and x[0] == "property":
            merged.append(child_props.pop(x[1], x))
        elif isinstance(x, list) and x and x[0] == "symbol":
            sub = copy.deepcopy(x)
            sub[1] = QStr(sub[1].replace(parent[1], name, 1))
            merged.append(sub)
        else:
            merged.append(x)
    for p in child_props.values():
        merged.append(p)
    return merged


def pins(lib: str, name: str):
    """List of dicts: number, name, type, x, y, angle, length, unit, alternates."""
    s = resolved_symbol(lib, name)
    out = []
    for sub in find_all(s, "symbol"):
        unit = int(str(sub[1]).rsplit("_", 2)[-2])
        for p in find_all(sub, "pin"):
            at = find(p, "at")
            nm = find(p, "name")
            num = find(p, "number")
            alts = [a[1] for a in find_all(p, "alternate")]
            out.append(dict(number=str(num[1]), name=str(nm[1]), type=p[1], style=p[2],
                            x=float(at[1]), y=float(at[2]), angle=float(at[3]) if len(at) > 3 else 0.0,
                            length=float(find(p, "length")[1]), unit=unit, alternates=alts,
                            hidden="hide" in p))
    return out


def prop(lib: str, name: str, key: str):
    s = resolved_symbol(lib, name)
    for p in find_all(s, "property"):
        if p[1] == key:
            return str(p[2])
    return None


if __name__ == "__main__":
    import sys
    lib, name = sys.argv[1].split(":")
    print("Footprint:", prop(lib, name, "Footprint"))
    print("Datasheet:", prop(lib, name, "Datasheet"))
    for p in sorted(pins(lib, name), key=lambda d: (d["unit"], d["number"].zfill(4))):
        alts = ",".join(p["alternates"])
        print(f'u{p["unit"]} {p["number"]:>4} {p["name"]:<16} {p["type"]:<14} {alts}')
