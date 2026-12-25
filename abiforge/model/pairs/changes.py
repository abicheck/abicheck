"""What an edit of a release is, and the changes edits are written from."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from abiforge.model.pairs.release import (
    Field,
    Function,
    Gone,
    Param,
    Release,
)

Change = Callable[[Release], None]


@dataclass(frozen=True)
class Edit:
    name: str
    classes: tuple[str, ...]
    change: Change
    #: The edit it repairs, without which the release does not compile.
    after: str = ""

    def apply(self, release: Release) -> Release:
        out = release.copy()
        try:
            self.change(out)
        except ValueError as error:
            raise Gone(self.name) from error
        return out


def set_member(record: str, member: str, /, **to: object) -> Change:
    def change(r: Release) -> None:
        f = r.record(record).field(member)
        for key, value in to.items():
            setattr(f, key, value)

    return change


def insert(record: str, before: str | None, new: Field) -> Change:
    def change(r: Release) -> None:
        rec = r.record(record)
        at = len(rec.fields) if before is None else rec.at(before)
        rec.fields.insert(at, Field(**vars(new)))

    return change


def drop(record: str, name: str) -> Change:
    return lambda r: r.record(record).fields.remove(r.record(record).field(name))


def swap(record: str, a: str, b: str) -> Change:
    def change(r: Release) -> None:
        rec = r.record(record)
        i, j = rec.at(a), rec.at(b)
        rec.fields[i], rec.fields[j] = rec.fields[j], rec.fields[i]

    return change


def set_record(record: str, /, **to: object) -> Change:
    def change(r: Release) -> None:
        for key, value in to.items():
            setattr(r.record(record), key, value)

    return change


def pop(table: str, name: str) -> Change:
    def change(r: Release) -> None:
        if name not in getattr(r, table):
            raise Gone(name)
        del getattr(r, table)[name]

    return change


def put(table: str, name: str, value: object) -> Change:
    def change(r: Release) -> None:
        getattr(r, table)[name] = value

    return change


def replace_entry(table: str, name: str, value: object) -> Change:
    def change(r: Release) -> None:
        if name not in getattr(r, table):
            raise Gone(name)
        getattr(r, table)[name] = value

    return change


def without(table: str, name: str) -> Change:
    """Nothing, in a release that has no *name*."""

    def change(r: Release) -> None:
        if name in getattr(r, table):
            raise Gone(f"a free name {name}")

    return change


def all_of(*changes: Change) -> Change:
    def change(r: Release) -> None:
        for c in changes:
            c(r)

    return change


# --- functions ---------------------------------------------------------------


def set_function(ident: str, /, **to: object) -> Change:
    def change(r: Release) -> None:
        f = r.function(ident)
        for key, value in to.items():
            setattr(f, key, value)

    return change


def set_param(ident: str, param: str, /, **to: object) -> Change:
    def change(r: Release) -> None:
        p = r.function(ident).param(param)
        for key, value in to.items():
            setattr(p, key, value)

    return change


def add_function(f: Function) -> Change:
    return lambda r: r.functions.append(
        Function(**{**vars(f), "params": [Param(**vars(p)) for p in f.params]})
    )


def insert_function(ident: str, f: Function) -> Change:
    return lambda r: r.functions.insert(
        r.functions.index(r.function(ident)), Function(**vars(f))
    )


def drop_function(ident: str) -> Change:
    return lambda r: r.functions.remove(r.function(ident))


def param_added(ident: str) -> Change:
    """Before the first parameter with a default: every old call lacks it."""

    def change(r: Release) -> None:
        ps = r.function(ident).params
        at = next((i for i, p in enumerate(ps) if p.default), len(ps))
        ps.insert(at, Param("extra", "int"))

    return change


def param_dropped(ident: str, name: str) -> Change:
    return lambda r: r.function(ident).params.remove(r.function(ident).param(name))


def params_swapped(ident: str) -> Change:
    def change(r: Release) -> None:
        ps = r.function(ident).params
        i, j = (ps.index(r.function(ident).param(n)) for n in ("k", "p"))
        ps[i], ps[j] = ps[j], ps[i]

    return change


def default_added(ident: str) -> Change:
    """To the last parameter of the old list without one: only it can go first."""

    def change(r: Release) -> None:
        ps = [p for p in r.function(ident).params if not p.default]
        if not ps or ps[-1].name != "b" or ps[-1].type != "int":
            raise Gone("a last number without a default")
        ps[-1].default = "5"

    return change


def default_dropped(ident: str) -> Change:
    """From the first parameter that has one."""

    def change(r: Release) -> None:
        ps = [p for p in r.function(ident).params if p.default]
        if not ps:
            raise Gone("a default argument")
        ps[0].default = ""

    return change


def default_changed(ident: str) -> Change:
    def change(r: Release) -> None:
        p = r.function(ident).param("c")
        if not p.default:
            raise Gone("a default argument")
        p.default = "9"

    return change


def reslot(first: str, second: str) -> Change:
    def change(r: Release) -> None:
        a, b = r.function(first), r.function(second)
        i, j = r.functions.index(a), r.functions.index(b)
        r.functions[i], r.functions[j] = b, a

    return change


def set_text(key: str, old: str, new: str) -> Change:
    """Rewrite a template, using-declaration or alias."""

    def change(r: Release) -> None:
        if key not in r.texts or old not in r.texts[key]:
            raise Gone(key)
        r.texts[key] = r.texts[key].replace(old, new)

    return change
