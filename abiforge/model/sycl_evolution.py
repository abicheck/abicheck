# SPDX-License-Identifier: Apache-2.0
"""Every edit of a queue-based function declaration, for every kind of function.

``model.sycl_space`` changes a type in a slot. This space changes the declaration
around it: a parameter is appended, dropped, moved or swapped, an overload comes
or goes, a default, a qualifier, the namespace or the linkage changes. One cell is
one edit of one shape of function; one client is one call form of a cell.

Both sides of a cell are written out here as declarations. The Lean model
``formal/lean/AbiLean/SyclEvolution.lean`` states the same edits on its own, and
``predictions`` reads what it proves about them. ``run/sycl_evolution.py`` builds
and runs every client.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path

EXPORT = Path(__file__).resolve().parents[2] / "formal/fixtures/sycl_evolution.csv"

#: A role's number in ``fixtures/sycl_decls/evolution_runtime.cpp``.
ROLES = {
    name: number
    for number, name in enumerate(
        (
            "queue handler context device count alpha beta usm usm_double buffer "
            "deps props batch self result overriding"
        ).split()
    )
}
_TYPES = {
    "queue": "sycl::queue &",
    "handler": "sycl::handler &",
    "context": "const sycl::context &",
    "device": "const sycl::device &",
    "count": "std::int64_t ",
    "alpha": "float ",
    "beta": "float ",
    "usm": "float *",
    "usm_double": "double *",
    "buffer": "sycl::buffer<float, 1> &",
    "deps": "const std::vector<sycl::event> &",
    "props": "const sycl::property_list &",
    "batch": "std::int64_t ",
}
#: A C wrapper passes every SYCL object as an address.
_C_TYPES = _TYPES | {
    "queue": "void *",
    "context": "void *",
    "device": "void *",
    "deps": "const void *",
    "props": "const void *",
}
#: ``evolution_runtime.cpp`` expects these values.
_VALUES = {
    "count": f"std::int64_t{{{1000 + ROLES['count']}}}",
    "batch": f"std::int64_t{{{1000 + ROLES['batch']}}}",
    "alpha": f"{ROLES['alpha']}.5f",
    "beta": f"{ROLES['beta']}.5f",
}
_DATA = ("usm", "usm_double", "buffer")

SHAPES = (
    "free",
    "method",
    "static",
    "constructor",
    "virtual",
    "template",
    "header_only",
    "c_linkage",
)
_MEMBERS = frozenset({"method", "static", "constructor", "virtual"})


@dataclass(frozen=True)
class Decl:
    roles: tuple[str, ...]
    #: ``(role, default argument)``; an empty default is a value-initialized one.
    default: tuple[str, str] | None = None
    returns: bool = True
    attributes: frozenset[str] = frozenset()

    def parameters(self, shape: str, *, defaults: bool) -> str:
        types = _C_TYPES if shape == "c_linkage" else _TYPES
        parts = []
        for role in self.roles:
            text = f"{types[role]}{role}"
            if shape == "template":
                text = text.replace("float *", "T *").replace("<float,", "<T,")
            if defaults and self.default and self.default[0] == role:
                value = self.default[1] or ("nullptr" if shape == "c_linkage" else "{}")
                text += f" = {value}"
            parts.append(text)
        return ", ".join(parts)

    @property
    def required(self) -> tuple[str, ...]:
        """The arguments of a call that relies on the default."""
        return tuple(r for r in self.roles if not self.default or r != self.default[0])


@dataclass(frozen=True)
class Side:
    decls: tuple[Decl, ...]
    #: The inline namespace, and the others that hold the same declarations.
    version: str = ""
    kept: str = ""
    alias: str = ""


@dataclass(frozen=True)
class Edit:
    name: str
    old: Side
    new: Side
    #: The shapes that have no such edit.
    without: frozenset[str] = frozenset()


_BASE = Decl(("queue", "count", "alpha", "beta", "usm"))


def _more(role: str, default: str | None = None) -> Decl:
    return Decl((*_BASE.roles, role), None if default is None else (role, default))


def _data(role: str) -> Decl:
    return Decl((*_BASE.roles[:-1], role))


def _marked(*attributes: str) -> Decl:
    return replace(_BASE, attributes=frozenset(attributes))


def _pair(name: str, old: Decl, new: Decl, *without: str) -> Edit:
    return Edit(name, Side((old,)), Side((new,)), frozenset(without))


def _overloads(name: str, old: tuple[Decl, ...], new: tuple[Decl, ...]) -> Edit:
    return Edit(name, Side(old), Side(new), frozenset({"c_linkage"}))


_NOT_MEMBER = ("free", "static", "constructor", "template", "header_only", "c_linkage")
_NOT_CONSTRUCTOR = tuple(shape for shape in SHAPES if shape != "constructor")
_BATCH = f"{1000 + ROLES['batch']}"


def _edits() -> Iterator[Edit]:
    c = "c_linkage"
    for role in ("deps", "props"):
        plain, defaulted = _more(role), _more(role, "")
        yield _pair(f"{role}_append", _BASE, plain)
        yield _pair(f"{role}_default", _BASE, defaulted)
        yield _overloads(f"{role}_overload", (_BASE,), (_BASE, plain))
        yield _overloads(f"{role}_ambiguous", (_BASE,), (_BASE, defaulted))
        if role == "deps":
            yield _pair("deps_drop", plain, _BASE)
            yield _pair("deps_drop_default", defaulted, _BASE)
            yield _overloads("deps_overload_drop", (_BASE, plain), (_BASE,))
            yield _pair("deps_default_removed", defaulted, plain)
            yield _pair("deps_default_added", plain, defaulted)
    q, n, a, b, x = _BASE.roles
    yield _pair("queue_last", _BASE, Decl((n, a, b, x, q)))
    yield _pair("swap_same", _BASE, Decl((q, n, b, a, x)))
    yield _pair("swap_registers", _BASE, Decl((q, n, a, x, b)))
    yield _pair("swap_types", _BASE, Decl((q, x, a, b, n)))
    # An opaque queue and an opaque handler are one type.
    yield _pair("queue_to_handler", _BASE, Decl(("handler", n, a, b, x)), c)
    yield _pair("queue_to_context", _BASE, Decl(("context", "device", n, a, b, x)))
    silent = replace(_BASE, returns=False)
    yield _pair("void_to_event", silent, _BASE, "constructor")
    yield _pair("event_to_void", _BASE, silent, "constructor")
    buffer, double = _data("buffer"), _data("usm_double")
    yield _overloads("buffer_added", (_BASE,), (_BASE, buffer))
    yield _overloads("buffer_dropped", (_BASE, buffer), (_BASE,))
    yield _overloads("usm_added", (buffer,), (buffer, _BASE))
    yield _overloads("usm_dropped", (_BASE, buffer), (buffer,))
    yield _pair("usm_to_buffer", _BASE, buffer, c)
    yield _pair("buffer_to_usm", buffer, _BASE, c)
    one, four, none = _more("batch", _BATCH), _more("batch", "4"), _more("batch")
    yield _pair("batch_default_changed", one, four)
    yield _pair("batch_default_removed", one, none)
    yield _pair("batch_default_added", none, one)
    yield _overloads("element_added", (_BASE,), (_BASE, double))
    yield _overloads("element_dropped", (_BASE, double), (_BASE,))
    for name, without in (
        ("noexcept", ()),
        ("const", _NOT_MEMBER),
        ("explicit", _NOT_CONSTRUCTOR),
        ("nodiscard", ("constructor",)),
    ):
        yield _pair(f"{name}_added", _BASE, _marked(name), *without)
        yield _pair(f"{name}_removed", _marked(name), _BASE, *without)
    yield _pair("deleted", _BASE, _marked("deleted"))
    yield _pair("hidden", _BASE, _marked("hidden"), "header_only")
    yield _pair("to_inline", _BASE, _marked("inline"), "header_only")
    yield _pair("from_inline", _marked("inline"), _BASE, "header_only")
    v1 = Side((_BASE,), "v1")
    yield Edit("namespace_renamed", v1, Side((_BASE,), "v2"))
    yield Edit("namespace_aliased", v1, Side((_BASE,), "v2", alias="v1"))
    yield Edit("namespace_kept", v1, Side((_BASE,), "v2", kept="v1"), frozenset({c}))


EDITS = {edit.name: edit for edit in _edits()}


@dataclass(frozen=True)
class Client:
    """One call form of a cell: the call, and the roles its source gives a value."""

    form: str
    decl: Decl
    written: tuple[str, ...]


@dataclass(frozen=True)
class Cell:
    shape: str
    edit: Edit = field(repr=False)

    @property
    def name(self) -> str:
        return f"{self.shape}_{self.edit.name}_cell"

    def side(self, index: int) -> Side:
        return (self.edit.old, self.edit.new)[index]

    # -- the library -------------------------------------------------------

    @property
    def function(self) -> str:
        """C names have no namespace, so each one is the cell's own."""
        return f"axpy_{self.name}" if self.shape == "c_linkage" else "axpy"

    def _instances(self, side: Side) -> tuple[Decl, ...]:
        """A template's overloads: an element type adds an instance, not a pattern."""
        if self.shape != "template":
            return side.decls
        return tuple(d for d in side.decls if "usm_double" not in d.roles)

    def _prototype(self, decl: Decl, *, scope: str, defaults: bool) -> str:
        marks = decl.attributes
        constructor = self.shape == "constructor"
        result = (
            ""
            if constructor
            else "void "
            if not decl.returns
            else "void *"
            if self.shape == "c_linkage"
            else "sycl::event "
        )
        name = "Engine" if constructor else self.function
        tail = " const" if "const" in marks else ""
        tail += " noexcept" if "noexcept" in marks else ""
        return (
            f"{result}{scope}{name}("
            f"{decl.parameters(self.shape, defaults=defaults)}){tail}"
        )

    def _body(self, decl: Decl) -> str:
        """Reports each argument under its role."""
        lines = []
        if self.shape in ("method", "constructor", "virtual"):
            lines.append(f"evolution_address({ROLES['self']}, this);")
        types = _C_TYPES if self.shape == "c_linkage" else _TYPES
        for role in decl.roles:
            kind = types[role]
            value, call = role, "address"
            if kind == "float ":
                call = "float"
            elif kind == "std::int64_t ":
                call = "integer"
            elif kind.endswith("&"):
                value = f"&reinterpret_cast<const char &>({role})"
            number = str(ROLES[role])
            if self.shape == "template" and role == "usm":
                number = f"sizeof(T) == 8 ? {ROLES['usm_double']} : {number}"
            lines.append(f"evolution_{call}({number}, {value});")
        if self.shape != "constructor" and decl.returns:
            result = f"evolution_slot({ROLES['result']})"
            lines.append(
                f"return {result if self.shape == 'c_linkage' else 'sycl::event()'};"
            )
        return " ".join(lines)

    def _inline(self, decl: Decl) -> bool:
        return self.shape == "header_only" or "inline" in decl.attributes

    def _declare(self, decl: Decl) -> str:
        marks = decl.attributes
        words = []
        if self.shape == "template":
            words.append("template <class T>")
        if self.shape == "c_linkage":
            words.append('extern "C"')
        if "nodiscard" in marks:
            words.append("[[nodiscard]]")
        if "hidden" in marks:
            words.append('__attribute__((visibility("hidden")))')
        if self._inline(decl) and self.shape not in _MEMBERS | {"template"}:
            words.append("inline")
        if self.shape in ("static", "virtual"):
            words.append(self.shape)
        if "explicit" in marks:
            words.append("explicit")
        words.append(self._prototype(decl, scope="", defaults=True))
        if "deleted" in marks:
            return " ".join(words) + " = delete;\n"
        body = f" {{ {self._body(decl)} }}" if self._inline(decl) else ";"
        return " ".join(words) + body + "\n"

    def _elements(self, side: Side) -> tuple[str, ...]:
        double = any("usm_double" in decl.roles for decl in side.decls)
        return ("float", "double") if double else ("float",)

    def _instantiate(self, side: Side) -> list[str]:
        """The explicit instantiations of a template cell."""
        found = []
        for decl in self._instances(side):
            if self._inline(decl) or "deleted" in decl.attributes:
                continue
            for element in self._elements(side):
                text = self._prototype(decl, scope="", defaults=False)
                text = text.replace("axpy(", f"axpy<{element}>(")
                text = text.replace("T *", f"{element} *").replace(
                    "<T,", f"<{element},"
                )
                found.append(f"template {text};\n")
        return found

    def _wrap(self, side: Side, version: str, text: str, *, inline: bool) -> str:
        if not version:
            return text
        return f"{'inline ' if inline else ''}namespace {version} {{\n{text}}}\n"

    def _scoped(self, side: Side, text: str) -> str:
        """*text* in the cell's namespace, once for each version it has."""
        whole = self._wrap(side, side.version, text, inline=True)
        if side.kept:
            whole += self._wrap(side, side.kept, text, inline=False)
        if side.alias:
            whole += f"namespace {side.alias} = {side.version};\n"
        return f"namespace {self.name} {{\n{whole}}}\n"

    def declaration(self, index: int) -> str:
        side = self.side(index)
        text = "".join(self._declare(decl) for decl in self._instances(side))
        if self.shape in _MEMBERS:
            head = "virtual ~Engine();\n" if self.shape == "virtual" else ""
            state = "" if self.shape == "virtual" else "void *state[4];\n"
            text = f"class Engine {{\npublic:\n{head}{text}{state}}};\n"
            if self.shape == "virtual":
                text += "Engine &make();\nvoid drive(Engine &engine);\n"
        if self.shape == "template":
            text += "".join(f"extern {line}" for line in self._instantiate(side))
        return self._scoped(side, text)

    def definition(self, index: int) -> str:
        side = self.side(index)
        scope = "Engine::" if self.shape in _MEMBERS else ""
        pattern = "template <class T> " if self.shape == "template" else ""
        lines = []
        for decl in self._instances(side):
            if self._inline(decl) or "deleted" in decl.attributes:
                continue
            head = self._prototype(decl, scope=scope, defaults=False)
            lines.append(f"{pattern}{head} {{ {self._body(decl)} }}\n")
        if self.shape == "template":
            lines += self._instantiate(side)
        if self.shape == "virtual":
            slot = f"evolution_slot({ROLES['self']})"
            calls = " ".join(
                f"{{ {self._pointer(decl).replace(f'{self.name}::', '')} = &Engine::axpy; "
                f"(engine.*call)({arguments(self.shape, decl.roles)}); }}"
                for decl in side.decls
                if "deleted" not in decl.attributes
            )
            lines += [
                "Engine::~Engine() {}\n",
                f"Engine &make() {{ return *new ({slot}) Engine; }}\n",
                f"void drive(Engine &engine) {{ {calls} }}\n",
            ]
        return self._scoped(replace(side, alias=""), "".join(lines))

    # -- the clients -------------------------------------------------------

    def clients(self) -> Iterator[Client]:
        old, new = self.edit.old, self.edit.new
        first, *rest = old.decls
        yield Client("positional", first, first.required)
        for decl in old.decls:
            optional = bool(decl.default) or decl is not first
            if "deps" in decl.roles and optional:
                yield Client("dependencies", decl, decl.roles)
        if self.shape != "constructor":
            if first.returns:
                yield Client("result", first, first.required)
            yield Client("address", first, first.roles)
            if "noexcept" in first.attributes:
                yield Client("guarantee", first, first.roles)
        for decl in rest:
            if decl.roles[-1] in _DATA:
                yield Client("other", decl, decl.required)
        if self.shape == "virtual":
            yield Client("overriding", first, first.roles)
            yield Client("direct", first, first.required)
        if self.shape == "constructor" and "explicit" not in first.attributes:
            yield Client("braced", first, first.required)
        if old.version and old.version != new.version:
            yield Client("qualified", first, first.required)

    def _pointer(self, decl: Decl, *marked: str) -> str:
        """The type of a pointer to the old function, named ``call``."""
        result = "sycl::event" if decl.returns else "void"
        if self.shape == "c_linkage" and decl.returns:
            result = "void *"
        marks = "".join(
            f" {word}" for word in ("const", *marked) if word in decl.attributes
        )
        scope = f"{self.name}::Engine::" if self.shape in ("method", "virtual") else ""
        types = decl.parameters(
            "free" if self.shape == "template" else self.shape, defaults=False
        )
        return f"{result} ({scope}*call)({types}){marks}"

    def client(self, client: Client) -> str:
        """The client's source on one line: an error names the line."""
        decl, form = client.decl, client.form
        space = f"{self.name}::v1" if form == "qualified" else self.name
        engine = f"{space}::Engine"
        args = arguments(self.shape, client.written)
        name = f"{self.name}_{form}"
        before, prepare = "", ""
        function = f"{space}::{self.function}"
        if self.shape == "template":
            function += "<double>" if "usm_double" in decl.roles else "<float>"
        elif self.shape == "static":
            function = f"{engine}::axpy"
        elif self.shape == "method":
            const = "const " if "const" in decl.attributes else ""
            slot = f"evolution_slot({ROLES['self']})"
            prepare = f"{const}{engine} &engine = *static_cast<{engine} *>({slot});"
        elif self.shape == "virtual":
            const = "const " if "const" in decl.attributes else ""
            prepare = f"{const}{engine} &engine = {space}::make();"
        written = [*client.written]
        # A default that the old header fixes is a value that the client left to it.
        trusted = [decl.default[0]] if decl.default and decl.default[1] else []
        if self.shape in ("method", "virtual"):
            written.append("self")
            chosen = f"{engine}::axpy" if form == "direct" else "axpy"
            call = f"engine.{chosen}({args})"
        else:
            call = f"{function}({args})"
        result = "true"
        if self.shape == "constructor":
            slot = f"evolution_slot({ROLES['self']})"
            call = f"new ({slot}) {engine}({args})"
            written.append("self")
            if form == "braced":
                written.remove("self")
                call = f"{engine} engine = {{{args}}}"
        elif form == "result":
            kind = "void *" if self.shape == "c_linkage" else "sycl::event "
            call = f"{kind}done = {call}"
            if self.shape == "c_linkage":
                result = f"done == evolution_slot({ROLES['result']})"
        elif form in ("address", "guarantee"):
            member = self.shape in ("method", "virtual")
            named = f"{engine}::axpy" if member else function
            marks = ("noexcept",) if form == "guarantee" else ()
            prepare += f" {self._pointer(decl, *marks)} = &{named};"
            call = f"(engine.*call)({args})" if member else f"call({args})"
        elif form == "overriding":
            derived = f"Derived_{self.name}"
            head = self._prototype(decl, scope="", defaults=False)
            mark = f"evolution_address({ROLES['overriding']}, evolution_slot({ROLES['overriding']}));"
            before = (
                f"struct {derived} : {engine} {{ {head} override "
                f"{{ {mark} {self._body(decl)} }} }}; "
            )
            prepare = (
                f"{derived} &engine = *new (evolution_slot({ROLES['self']})) {derived};"
            )
            call = f"{space}::drive(engine)"
            written.append("overriding")
        known = {role for d in self.edit.old.decls for role in d.roles}
        if form != "overriding":
            known = set(decl.roles)
        known |= {"self", "overriding"}
        return (
            f'{before}extern "C" int {name}(bool old) {{ {prepare} evolution_poison(); '
            f"{call}; return evolution_verdict({mask(written)}, "
            f"{mask(set(trusted) - set(written))}, "
            f"old ? {mask(known)} : ~0u, {result}); }}\n"
        )


def mask(roles: Iterable[str]) -> str:
    return f"{sum(1 << ROLES[role] for role in set(roles)):#x}u"


def arguments(shape: str, roles: Iterable[str]) -> str:
    types = _C_TYPES if shape == "c_linkage" else _TYPES
    values = []
    for role in roles:
        slot = f"evolution_slot({ROLES[role]})"
        kind = types[role]
        if role in _VALUES:
            values.append(_VALUES[role])
        elif kind.endswith("&"):
            values.append(f"*static_cast<{kind[:-1]}*>({slot})")
        elif kind.endswith("void *"):
            values.append(slot)
        else:
            values.append(f"static_cast<{kind}>({slot})")
    return ", ".join(values)


def cells(shapes: Iterable[str] = SHAPES) -> Iterator[Cell]:
    for shape in shapes:
        for edit in EDITS.values():
            if shape not in edit.without:
                yield Cell(shape, edit)


_HEAD = (
    "#pragma once\n#include <cstdint>\n#include <vector>\n"
    '#include <sycl/sycl.hpp>\n#include "evolution.h"\n'
)


def header(chosen: Iterable[Cell], side: int) -> str:
    return _HEAD + "".join(cell.declaration(side) for cell in chosen)


def source(chosen: Iterable[Cell], side: int) -> str:
    return '#include "api.h"\n#include <new>\n' + "".join(
        cell.definition(side) for cell in chosen
    )


CLIENT_HEAD = (
    '#include "api.h"\n#include <new>\nextern "C" void evolution_poison(); '
    'extern "C" int evolution_verdict(unsigned, unsigned, unsigned, bool);\n'
)


# -- what the Lean model proves ------------------------------------------------


@dataclass(frozen=True)
class Predictions:
    #: ``(shape, edit)`` to the least severe true verdict.
    impacts: dict[tuple[str, str], str]
    #: ``(shape, edit, form)`` to what the old binary and the old source meet.
    clients: dict[tuple[str, str, str], tuple[str, str]]


@cache
def predictions() -> Predictions:
    impacts, clients = {}, {}
    with EXPORT.open(newline="", encoding="utf-8") as handle:
        for kind, shape, edit, *row in csv.reader(handle):
            if kind == "impact":
                (impacts[shape, edit],) = row
            else:
                form, built, rebuilt = row
                clients[shape, edit, form] = built, rebuilt
    return Predictions(impacts, clients)
