# SPDX-License-Identifier: Apache-2.0
"""Random C and C++ libraries, and edits of them, as plain data.

The generator knows declarations, not types. It draws names that may be
undeclared, incomplete or abstract, and leaves the judgement to the compiler:
``run.generated_edits`` drops each declaration the compilers refuse. Nothing
here predicts an ABI effect. An edit states only its *intent*, which the run
compares with what independent tools measure.

A library and an edit are JSON values and applying an edit draws no random
number, so a case replays and reduces without the generator.
"""

from __future__ import annotations

import random
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from abiforge.model.claim_fixtures import Side

Json = dict[str, Any]

SCHEMA = 1
#: How the edits of one case combine. ``generate_case`` cycles through them.
SCENARIOS = (
    "single",
    "ordered_pair",
    "reversed_pair",
    "multiple",
    "cancellation",
    "inverse",
    "twin",
    "control",
    "unknown",
)
#: Edits that must leave every measured fact alone.
NEUTRAL = frozenset({"reorder", "respell", "body", "move_unit"})
OPERATIONS = (
    "insert",
    "append",
    "remove",
    "retype",
    "swap",
    "type",
    "attribute",
    "drop",
    "add",
    "base",
    "version",
    *sorted(NEUTRAL),
)

_SCALARS = (
    "char",
    "signed char",
    "short",
    "int",
    "unsigned",
    "long",
    "long long",
    "float",
    "double",
    "long double",
    "_Bool",
)
#: Spellings of one type. Swapping them must change nothing.
_SPELLINGS = {
    "short": "short int",
    "unsigned": "unsigned int",
    "long": "long int",
    "long long": "long long int",
}
_FLAGS = ((), ("-O2",), ("-fno-plt",), ("-O1", "-ffunction-sections"))
_RECORDS = ("struct", "union", "class", "template")


def _type(rng: random.Random, lang: str, *, depth: int = 0) -> str:
    """Any type spelling. It may name a type that does not exist."""
    roll = rng.random()
    if roll < 0.45:
        return _scalar(rng, lang)
    index = rng.randrange(5)
    tag = rng.choice(("struct", "union", "enum")) if lang == "c" else ""
    names = {"struct": "S", "union": "U", "enum": "E", "": rng.choice("SUECA")}
    name = f"{tag} {names[tag]}{index}".strip()
    if lang == "c" and rng.random() < 0.2:
        name = f"A{index}"
    if roll < 0.62:
        return name
    if roll < 0.9 or depth:
        return f"{rng.choice(('', 'const '))}{name} *"
    return f"int (*)({_type(rng, lang, depth=1)}, void *)"


def _scalar(rng: random.Random, lang: str) -> str:
    text = rng.choice(_SCALARS)
    return "bool" if text == "_Bool" and lang == "c++" else text


def _field(rng: random.Random, lang: str, name: str) -> str:
    kind = _type(rng, lang)
    if "(*)" in kind:
        return kind.replace("(*)", f"(*{name})")
    roll = rng.random()
    if roll < 0.12:
        return f"{rng.choice(('int', 'unsigned'))} {name} : {rng.randint(1, 31)}"
    if roll < 0.25:
        return f"{kind} {name}[{rng.randint(1, 5)}]"
    if roll < 0.32:
        aligned = "_Alignas" if lang == "c" else "alignas"
        return f"{aligned}({rng.choice((8, 16, 32))}) {kind} {name}"
    return f"{kind} {name}"


def _part(rng: random.Random, lang: str, kind: str, pid: str) -> str:
    if kind in _RECORDS:
        if kind == "template" and rng.random() < 0.4:
            return f"T {pid}"
        if kind == "class" and rng.random() < 0.4:
            return f"virtual int v{pid}({_scalar(rng, lang)})"
        return _field(rng, lang, pid)
    if kind == "enum":
        return f"{{}}_{pid} = {rng.randint(0, 9)}"
    return _type(rng, lang)


def _declaration(rng: random.Random, lang: str, number: int) -> Json:
    kinds = ["struct", "struct", "union", "enum", "alias", "function", "function"]
    kinds += ["object"]
    if lang == "c++":
        kinds += ["class", "class", "template", "function"]
    kind = rng.choice(kinds)
    letter = {
        "struct": "S",
        "union": "U",
        "enum": "E",
        "alias": "A",
        "class": "C",
        "template": "T",
        "function": "f",
        "object": "o",
    }[kind]
    # Few names, so C++ functions overload and a type name can be taken twice.
    name = f"{letter}{rng.randrange(5)}"
    count = rng.randint(1, 4)
    parts = [
        [f"m{number}{i}", _part(rng, lang, kind, f"m{number}{i}")] for i in range(count)
    ]
    out: Json = {"id": f"d{number}", "kind": kind, "name": name, "parts": parts}
    if kind == "function":
        out["type"] = "void" if rng.random() < 0.3 else _type(rng, lang)
        if rng.random() < 0.15:
            parts.append([f"m{number}v", "..."])
        if rng.random() < 0.1:
            out["attribute"] = '__attribute__((visibility("hidden")))'
        if lang == "c" and rng.random() < 0.3:
            out["version"] = rng.choice(("V1", "V2"))
    elif kind in ("object", "alias"):
        out["type"] = _type(rng, lang)
        out["parts"] = []
    elif kind == "class" and rng.random() < 0.6:
        virtual = "virtual " if rng.random() < 0.3 else ""
        out["bases"] = [f"{virtual}C{rng.randrange(5)}"]
    elif kind in ("struct", "union") and rng.random() < 0.15:
        out["attribute"] = "__attribute__((packed))"
    if lang == "c++" and kind != "template" and rng.random() < 0.3:
        out["scope"] = f"n{rng.randrange(2)}"
    if kind in ("function", "object") and rng.random() < 0.3:
        out["unit"] = 1
    return out


def generate_library(rng: random.Random, lang: str, size: int) -> Json:
    """A candidate. Many of its declarations will not compile."""
    return {
        "lang": lang,
        "flags": list(rng.choice(_FLAGS)),
        "decls": [_declaration(rng, lang, i) for i in range(size)],
    }


def _qualified(decl: Json) -> str:
    scope = decl.get("scope")
    return f"{scope}::{decl['name']}" if scope else str(decl["name"])


def _declarator(kind: str, name: str) -> str:
    if "(*)" in kind:
        return kind.replace("(*)", f"(*{name})")
    return f"{kind} {name}"


def _header_line(decl: Json, lang: str) -> str:
    kind, name = decl["kind"], decl["name"]
    texts = [text for _, text in decl["parts"]]
    attribute = decl.get("attribute", "")
    if kind in ("struct", "union", "class"):
        body = " ".join(f"{text};" for text in texts)
        tag = "struct" if kind == "class" else kind
        bases = " : " + ", ".join(decl["bases"]) if decl.get("bases") else ""
        spelled = f"{tag} {name}" if lang == "c" else name
        line = (
            f"{tag} {attribute} {name}{bases} {{ {body} }};"
            f" int use_{decl['id']}({spelled} *);"
        )
    elif kind == "template":
        body = " ".join(f"{text};" for text in texts)
        line = (
            f"template <class T> struct {name} {{ {body} }};"
            f" typedef {name}<int> {name}i; int use_{decl['id']}({name}i *);"
        )
    elif kind == "enum":
        members = ", ".join(text.format(name) for text in texts)
        spelled = f"enum {name}" if lang == "c" else name
        line = f"enum {name} {{ {members} }}; int use_{decl['id']}({spelled} *);"
    elif kind == "alias":
        line = f"typedef {_declarator(decl['type'], name)};"
    elif kind == "object":
        line = f"extern {attribute} {_declarator(decl['type'], name)};"
    else:
        params = ", ".join(texts) or "void"
        line = f"{attribute} {_returning(decl, params)};"
    scope = decl.get("scope")
    return f"namespace {scope} {{ {line} }}" if scope else line


def _returning(decl: Json, params: str) -> str:
    call = f"{decl['name']}({params})"
    if "(*)" in decl["type"]:
        return str(decl["type"]).replace("(*)", f"(*{call})")
    return f"{decl['type']} {call}"


def _source_line(decl: Json, lang: str) -> str:
    kind, name = decl["kind"], decl["name"]
    nop = " volatile int body = 1; (void)body;" if decl.get("body") else ""
    if kind == "alias":
        return ""
    if kind == "object":
        line = f"{_declarator(decl['type'], name)};"
    elif kind == "function":
        params = ", ".join(text for _, text in decl["parts"]) or "void"
        result = (
            ""
            if decl["type"] == "void"
            else f" static {_declarator(decl['type'], 'result')}; return result;"
        )
        line = f"{_returning(decl, params)} {{{nop}{result} }}"
    else:
        tag = {"struct": "struct ", "union": "union ", "enum": "enum "}.get(kind, "")
        spelled = f"{tag if lang == 'c' else ''}{name}"
        if kind == "template":
            spelled += "i"
        line = f"int use_{decl['id']}({spelled} *p) {{{nop} return p != 0; }}"
        for _, text in decl["parts"]:
            if text.startswith("virtual "):
                method = text.removeprefix("virtual int ")
                line += f" int {name}::{method} {{ return 0; }}"
    scope = decl.get("scope")
    return f"namespace {scope} {{ {line} }}" if scope else line


@dataclass(frozen=True)
class Rendered:
    """One side, with the declaration behind each line of each file."""

    side: Side
    header_ids: tuple[str, ...]
    unit_ids: tuple[tuple[str, ...], ...]
    client: str


def render(library: Json) -> Rendered:
    lang, decls = library["lang"], library["decls"]
    units: list[list[Json]] = [[], []]
    for decl in decls:
        units[decl.get("unit", 0)].append(decl)
    # A record's own probe function stays in the first unit.
    texts = [
        "\n".join(_source_line(d, lang) for d in unit) + "\n" for unit in units if unit
    ]
    used = [unit for unit in units if unit]
    return Rendered(
        Side(
            "\n".join(_header_line(d, lang) for d in decls) + "\n",
            texts[0] if texts else "",
            _version_script(decls),
            tuple(texts[1:]),
            tuple(library["flags"]),
        ),
        tuple(d["id"] for d in decls),
        tuple(tuple(d["id"] for d in unit) for unit in used),
        _client(library),
    )


def _version_script(decls: Iterable[Json]) -> str:
    nodes: dict[str, list[str]] = {"V1": [], "V2": []}
    for decl in decls:
        if version := decl.get("version"):
            nodes[version].append(decl["name"])
    if not any(nodes.values()):
        return ""
    listed = {
        node: "".join(f" {name};" for name in names) for node, names in nodes.items()
    }
    return (
        f"V1 {{ global:{listed['V1'] or ' none;'} }};\n"
        f"V2 {{ global:{listed['V2'] or ' none;'} }} V1;\n"
    )


def _client(library: Json) -> str:
    """A user of every public name. It takes addresses and sizes only.

    The program neither calls nor reads anything through a changed type, so
    running it against another version has defined behavior: it loads or not.
    """
    lang = library["lang"]
    lines = []
    for decl in library["decls"]:
        name = _qualified(decl)
        kind = decl["kind"]
        if kind == "object":
            lines.append(f"seen = (const volatile void *)&{name};")
        elif kind == "function" and "hidden" not in decl.get("attribute", ""):
            params = ", ".join(text for _, text in decl["parts"]) or "void"
            # The full type selects one overload and fails on a changed one.
            pointer = _returning({**decl, "name": f"(*p_{decl['id']})"}, params)
            lines.append(
                f"{{ {pointer} = {name}; seen = (const volatile void *)p_{decl['id']}; }}"
            )
        elif kind in ("struct", "union", "class"):
            tag = f"{kind} " if lang == "c" else ""
            for pid, text in decl["parts"]:
                if " : " not in text and "virtual" not in text:
                    lines.append(f"size += sizeof((({tag}{name} *)0)->{pid});")
        elif kind == "enum":
            scope = f"{decl['scope']}::" if decl.get("scope") else ""
            lines += [f"size += {scope}{decl['name']}_{p};" for p, _ in decl["parts"]]
    body = "\n".join(lines)
    return (
        "static const volatile void *volatile seen;\nstatic volatile unsigned long size;\n"
        f"int main(void) {{\n{body}\nreturn 0;\n}}\n"
    )


class Inapplicable(ValueError):
    """The edit's target is not in this library."""


def _find(library: Json, ident: str) -> Json:
    decls: list[Json] = library["decls"]
    for decl in decls:
        if decl["id"] == ident:
            return decl
    raise Inapplicable(ident)


def restoring_edit(library: Json, edit: Json) -> Json:
    """The edit that undoes *edit* on ``apply(library, edit)``."""
    if edit["op"] == "reorder":
        return {"op": "reorder", "order": [d["id"] for d in library["decls"]]}
    if edit["op"] == "add":
        return {"op": "drop", "target": edit["decl"]["id"]}
    at = next(i for i, d in enumerate(library["decls"]) if d["id"] == edit["target"])
    original = deepcopy(library["decls"][at])
    return {"op": "restore", "target": edit["target"], "at": at, "decl": original}


def _position(decl: Json, pid: str) -> int:
    for i, (known, _) in enumerate(decl["parts"]):
        if known == pid:
            return i
    raise Inapplicable(pid)


def apply(library: Json, edit: Json) -> Json:
    """The edited library. The input stays as it was."""
    out = deepcopy(library)
    op = edit["op"]
    if op == "add":
        if any(d["id"] == edit["decl"]["id"] for d in out["decls"]):
            raise Inapplicable("already present")
        out["decls"].append(deepcopy(edit["decl"]))
        return out
    if op == "reorder":
        order = {ident: i for i, ident in enumerate(edit["order"])}
        out["decls"].sort(key=lambda d: order.get(d["id"], len(order)))
        return out
    if op == "restore":
        out["decls"] = [d for d in out["decls"] if d["id"] != edit["target"]]
        out["decls"].insert(edit["at"], deepcopy(edit["decl"]))
        return out
    decl = _find(out, edit["target"])
    if op == "drop":
        out["decls"].remove(decl)
    elif op in ("insert", "append"):
        at = _position(decl, edit["before"]) if op == "insert" else len(decl["parts"])
        decl["parts"].insert(at, list(edit["part"]))
    elif op == "remove":
        del decl["parts"][_position(decl, edit["part"])]
    elif op in ("retype", "respell"):
        decl["parts"][_position(decl, edit["part"])][1] = edit["text"]
    elif op == "swap":
        a, b = (_position(decl, pid) for pid in edit["parts"])
        parts = decl["parts"]
        parts[a], parts[b] = parts[b], parts[a]
    elif op in ("type", "attribute", "version", "body"):
        decl[op] = edit["value"]
    elif op == "move_unit":
        decl["unit"] = 1 - decl.get("unit", 0)
    elif op == "base":
        decl["bases"] = list(edit["value"])
    else:
        raise ValueError(f"unknown edit: {op}")
    return out


def propose_edit(rng: random.Random, library: Json, op: str, number: int) -> Json:
    """One edit of kind *op*. ``Inapplicable`` when the library offers no target."""
    lang, decls = library["lang"], library["decls"]
    fresh = f"x{number}"

    def pick(*kinds: str, parts: int = 0) -> Json:
        found = [
            d
            for d in decls
            if (not kinds or d["kind"] in kinds) and len(d["parts"]) >= parts
        ]
        if not found:
            raise Inapplicable(op)
        found_one: Json = rng.choice(found)
        return found_one

    if op == "add":
        decl = _declaration(rng, lang, 90 + number)
        return {"op": op, "decl": decl}
    if op == "reorder":
        scopes: dict[str, set[str]] = {}
        for d in decls:
            scopes.setdefault(d["name"], set()).add(d.get("scope", ""))
        if any(len(found) > 1 for found in scopes.values()):
            # A use between two such declarations would name the other one.
            raise Inapplicable(op)
        order = [d["id"] for d in decls]
        rng.shuffle(order)
        return {"op": op, "order": order}
    if op in ("insert", "append", "remove", "retype", "swap"):
        decl = pick("struct", "union", "class", "template", "enum", "function",
                    parts=2 if op == "swap" else 1)  # fmt: skip
        edit: Json = {"op": op, "target": decl["id"]}
        pids = [pid for pid, _ in decl["parts"]]
        if op == "swap":
            return {**edit, "parts": rng.sample(pids, 2)}
        if op == "remove":
            return {**edit, "part": rng.choice(pids)}
        if op == "retype":
            pid = rng.choice(pids)
            return {**edit, "part": pid, "text": _part(rng, lang, decl["kind"], pid)}
        part = [fresh, _part(rng, lang, decl["kind"], fresh)]
        if op == "append":
            return {**edit, "part": part}
        return {**edit, "before": rng.choice(pids), "part": part}
    if op == "respell":
        found = [
            (d["id"], pid, text, plain)
            for d in decls
            for pid, text in d["parts"]
            for plain in _SPELLINGS
            if text == plain or text.startswith((f"{plain} m", f"{plain} x"))
        ]
        if not found:
            raise Inapplicable(op)
        target, pid, text, plain = rng.choice(found)
        spelled = _SPELLINGS[plain] + text[len(plain) :]
        return {"op": op, "target": target, "part": pid, "text": spelled}
    if op == "type":
        decl = pick("function", "object", "alias")
        return {"op": op, "target": decl["id"], "value": _type(rng, lang)}
    if op == "attribute":
        decl = pick("struct", "union", "function")
        text = (
            '__attribute__((visibility("hidden")))'
            if decl["kind"] == "function"
            else "__attribute__((packed))"
        )
        value = "" if decl.get("attribute") else text
        return {"op": op, "target": decl["id"], "value": value}
    if op == "drop":
        return {"op": op, "target": pick()["id"]}
    if op == "base":
        decl = pick("class")
        choices = [[], [f"C{rng.randrange(5)}"], [f"virtual C{rng.randrange(5)}"]]
        return {"op": op, "target": decl["id"], "value": rng.choice(choices)}
    if op == "version":
        if not any(d.get("version") for d in decls):
            raise Inapplicable(op)
        decl = pick("function")
        value = {"V1": "V2", "V2": "V1"}.get(decl.get("version", ""), "V1")
        return {"op": op, "target": decl["id"], "value": value}
    if op == "body":
        decl = pick("function", "struct", "union", "enum")
        return {"op": op, "target": decl["id"], "value": True}
    if op == "move_unit":
        return {"op": op, "target": pick("function", "object")["id"]}
    raise ValueError(f"unknown edit: {op}")
