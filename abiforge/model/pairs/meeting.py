"""Whether two edits of the stage meet: one touches what the other depends on.

``abiforge.model.edit_pairs`` says which *classes* can interact. A cell of two
edits stands for such a pair only when its own two edits do: both change
something one client expression reads, or one changes a declaration that is
written with what the other changes, or one takes a declaration away and the
other brings one of the same kind that may stand for it. This is read from the
declarations of the releases, not stated per edit.
"""

from __future__ import annotations

import re
from functools import cache

from abiforge.model.pairs.base import BASE, USES
from abiforge.model.pairs.changes import Edit
from abiforge.model.pairs.edits import EDITS
from abiforge.model.pairs.release import CLASSES, Release, declaration, record_text

_WORD = re.compile(r"[A-Za-z_]\w*")
#: Words of the language and of every declaration, and the names of parameters.
_COMMON = frozenset(
    "int long short char float double void unsigned const static struct union enum"
    " class template typedef extern inline constexpr virtual return public private"
    " friend using namespace operator noexcept override final explicit x v r a k p b"
    " c s o h t l g e i j m q u w d n T N U sizeof".split()
)


def _declarations(r: Release) -> dict[str, tuple[str, str]]:
    """Name -> (kind, text). A name's overloads are one entry; a class is its own
    fields and members beside its functions, which have entries themselves."""
    out: dict[str, tuple[str, str]] = {}

    def add(name: str, kind: str, text: str) -> None:
        old = out.get(name)
        out[name] = (kind, f"{old[1]}\n{text}" if old else text)

    for table, kind in ((r.macros, "macro"), (r.late, "macro")):
        for name, body in table.items():
            add(name, kind, str(body))
    for e in r.enums.values():
        text = f"{e.key} {e.under} {e.items}"
        add(e.name, "type", text)
        for item, _ in e.items:
            add(item, "enumerator", f"{e.name} {text}")
    for name, text in r.typedefs.items():
        add(name, "type", text)
    for name in r.forwards:
        add(name, "type", "")
    for name, rec in r.records.items():
        add(name, "type", f"{record_text(rec)} {rec.visible}")
    for f in r.functions:
        name = f.name if f.name not in CLASSES and f.name[0] != "~" else f.scope
        inner = f"{f.scope} {declaration(f)} {f.where} {f.scope in r.inline_namespaces}"
        add(name, "function", inner)
        if f.scope in CLASSES and f.virtual:
            add(f.scope, "type", f"virtual {f.name}")
    for name, o in r.objects.items():
        add(name, "object", str(o))
    for name, both in r.statics.items():
        add(name, "object", f"PcObj {both}")
    for name, text in r.members.items():
        add(name, "function", f"PcObj {text}")
    for name, bases in r.class_bases.items():
        add(name, "type", f"{bases} {name in r.final}")
    for name in r.final:
        add(name, "type", "final")
    for key, text in r.texts.items():
        for name in sorted(_words(text)):
            if text.count(name) and re.search(
                rf"(struct|using|namespace|enum {{|T|int) {name}\b", text
            ):
                add(name, "type", f"{key} {text}")
    return out


def _words(text: str) -> frozenset[str]:
    return frozenset(_WORD.findall(text)) - _COMMON


def _closure(names: frozenset[str], texts: dict[str, frozenset[str]]) -> frozenset[str]:
    out, todo = set(), set(names)
    while todo:
        name = todo.pop()
        if name in texts and name not in out:
            out.add(name)
            todo |= texts[name] - out
    return frozenset(out)


@cache
def _base() -> dict[str, tuple[str, str]]:
    return _declarations(BASE)


@cache
def _changed(edit: Edit) -> tuple[frozenset[str], dict[str, str], dict[str, str]]:
    """The names whose declaration *edit* changes; those it takes; those it brings."""
    before, start = _base(), BASE
    if edit.after:
        start = next(e for e in EDITS if e.name == edit.after).apply(BASE)
        before = _declarations(start)
    after = _declarations(edit.apply(start))
    names = {n for n in before.keys() | after.keys() if before.get(n) != after.get(n)}
    return (
        frozenset(names),
        {n: before[n][0] for n in names if n not in after},
        {n: after[n][0] for n in names if n not in before},
    )


@cache
def _written_with(edit: Edit) -> frozenset[str]:
    """What the declarations *edit* changes are written with, on either side."""
    after = _declarations(edit.apply(BASE)) if not edit.after else _base()
    texts = {n: _words(t) for n, (_, t) in {**after, **_base()}.items()}
    for name, (_, text) in after.items():
        texts[name] = texts[name] | _words(text)
    return _closure(_changed(edit)[0], texts)


@cache
def _read_together() -> tuple[frozenset[str], ...]:
    texts = {n: _words(t) for n, (_, t) in _base().items()}
    return tuple(_closure(_words(body), texts) for _, body in USES)


@cache
def meets(first: Edit, second: Edit) -> bool:
    a, gone_a, new_a = _changed(first)
    b, gone_b, new_b = _changed(second)
    if first.after == second.name or second.after == first.name:
        return True
    if any(uses & a and uses & b for uses in _read_together()):
        return True
    if _written_with(first) & b or _written_with(second) & a:
        return True
    return bool(
        set(gone_a.values()) & set(new_b.values())
        or set(gone_b.values()) & set(new_a.values())
    )
