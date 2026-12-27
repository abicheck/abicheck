"""Common library edits as forms of one declaration and steps between them.

A :class:`Form` is one way to write a declaration group: its public header text,
the library's definition and the client code that uses it. A :class:`Step` is an
edit from one form to another. A step states what the edit does to a client
(``breaks``), taken from the language and ABI rules, and names its nearest
*sibling*: a step that looks alike and has the opposite outcome.

The edits are not one-off cases. ``common_records`` crosses each edit of a
record body with each way a client can reach the record; ``common_c`` and
``common_cxx`` cross respellings with the slots a type can fill. A checker that
handles an edit in one context and misses it in another fails a cell here.

``$`` in every text stands for the fixture's own prefix, so any two forms live
side by side in one seed and an edit and its reverse are two fixtures.

Nothing here reads a checker. ``abiforge.run.common_oracle`` compiles and runs
each step on its own and compares the outcome with ``breaks``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace

RoleText = tuple[str, str]

#: What an edit does to a client, weakest first. ``none``: old programs run and
#: old sources compile. ``source``: old programs run, some old source does not
#: compile (or compiles to another meaning). ``binary``: an old program breaks.
OUTCOMES: tuple[str, ...] = ("none", "source", "binary")


@dataclass(frozen=True)
class Form:
    """One spelling of a declaration group and the client that uses it."""

    header: str
    source: str = ""
    #: Statements of the client's ``main``; they fold their result into ``r``.
    client: str = ""
    #: Client text at namespace scope.
    client_decl: str = ""

    def at(self, prefix: str) -> Form:
        return Form(
            *(
                t.replace("$", prefix)
                for t in (self.header, self.source, self.client, self.client_decl)
            )
        )


@dataclass(frozen=True)
class Step:
    """An edit from ``old`` to ``new`` and what it does to a client."""

    name: str
    pattern: str
    old: Form
    new: Form
    breaks: str
    why: str
    #: Kinds of which each group must report one, space-separated.
    kinds: tuple[str, ...] = ()
    #: The step with the opposite outcome that looks most like this one.
    sibling: str = ""
    #: Verdict bounds other than the ones ``breaks`` gives.
    verdict: tuple[str, str | None] | None = None
    #: Why no client of the oracle shows a break the rules establish. Such a step
    #: needs a ``probe``, or nothing would tell it from an edit that never happened.
    silent: str = ""
    #: An integer expression of the public header whose value the edit changes,
    #: or that only one side accepts. The oracle alone compiles it.
    probe: str = ""
    #: Kinds that no finding of the report may have: a true verdict with a false
    #: cause is an error too.
    forbids: tuple[str, ...] = ()
    #: The first C++ standard the step exists in.
    since: int = 201103
    constructs: tuple[str, ...] = ()
    edit_classes: tuple[str, ...] = ()
    #: A function the report must name as affected by the edited type.
    affects: str = ""
    #: ``platform.machine()`` names the edit needs.
    host_arch: frozenset[str] = frozenset()
    #: The fixture (role) the step edits; steps with one old form share it.
    fixture: str = ""
    #: The composition this step is a point of, as ``axis=value`` pairs.
    point: Mapping[str, str] = field(default_factory=dict, hash=False)
    #: Conditions of ``config.NEEDS`` the outcome rests on.
    needs: tuple[str, ...] = ()

    @property
    def prefix(self) -> str:
        return f"cm_{self.fixture or self.name}"

    @property
    def role(self) -> str:
        return f"cm.{self.fixture or self.name}"

    @property
    def bounds(self) -> tuple[str, str | None]:
        """The lowest and highest verdict that is right for this edit."""
        if self.verdict is not None:
            return self.verdict
        return {
            "none": ("NO_CHANGE", "COMPATIBLE"),
            "source": ("API_BREAK", "API_BREAK"),
            "binary": ("BREAKING", None),
        }[self.breaks]

    @property
    def compatible(self) -> bool:
        return self.breaks == "none"


#: An enumerator that changes its value. The oracle's library never reads the
#: enum, so its old programs run; a header cannot show that, and an old program
#: that hands a library its old number breaks. The catalog grades that BREAKING.
ENUMERATOR_VALUE_VERDICT = ("API_BREAK", "BREAKING")


#: The class of an edit that changes only the text of a declaration whose
#: construct has no class for that: a union, an enum, a data object.
RESPELLED = ("typedef/respelled",)


def pair(
    forward: Step, reverse_name: str, *, breaks: str, why: str, **changes: object
) -> tuple[Step, Step]:
    """*forward* and the edit back, which has its own outcome."""
    back = replace(
        forward,
        name=reverse_name,
        old=forward.new,
        new=forward.old,
        breaks=breaks,
        why=why,
        kinds=(),
        sibling=forward.name,
        fixture="",
        verdict=None,
        silent="",
        probe="",
        affects="",
        forbids=(),
    )
    return forward, replace(back, **changes)  # type: ignore[arg-type]


def guarded(text: str, since: int) -> str:
    if since <= 201103 or not text:
        return text
    return f"#if __cplusplus >= {since}\n{text}\n#endif"


@dataclass(frozen=True)
class Seed:
    """The roles, templates and clients of one seed built from steps."""

    name: str
    lang: str
    steps: tuple[Step, ...]
    prologue: tuple[str, ...] = ()
    source_prologue: tuple[str, ...] = ()
    #: Fixtures whose declaration sits in a header the public one includes, each
    #: with the fixed declarations the public header itself adds about it.
    included: Mapping[str, str] = field(default_factory=dict)
    #: A linker version script for every library of the seed.
    version_script: str = ""

    @property
    def gate(self) -> str:
        return f"{self.name}.gate"

    def fixtures(self) -> dict[str, Step]:
        """role -> one step whose old form is the role's baseline."""
        out: dict[str, Step] = {}
        for step in self.steps:
            first = out.setdefault(step.role, step)
            if (first.old, first.since) != (step.old, step.since):
                raise ValueError(f"{step.name}: {step.role} has two baselines")
        return out

    def roles(self) -> dict[str, RoleText]:
        roles: dict[str, RoleText] = {self.gate: ("", "")}
        if self.version_script:
            roles["build.vscript"] = (self.version_script, "")
        for role, step in self.fixtures().items():
            roles[role] = role_text(step, step.old)
        return roles

    def _is_included(self, role: str) -> bool:
        return role.removeprefix("cm.") in self.included

    def header(self) -> tuple[str, ...]:
        guard = f"EDIT_SEED_{self.name.upper()}"
        include = ('#include "cm_sub.h"',) if self.included else ()
        return (
            f"#ifndef {guard}",
            f"#define {guard}",
            *self.prologue,
            "#pragma GCC visibility push(default)",
            *include,
            *(f"@@{r}@@" for r in self.fixtures() if not self._is_included(r)),
            *self.included.values(),
            "#pragma GCC visibility pop",
            "#endif",
        )

    def source(self) -> tuple[str, ...]:
        return (
            '#include "edit_seed.h"',
            *self.source_prologue,
            *(f"@@{role}@@" for role in self.fixtures()),
        )

    def extra_files(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        if not self.included:
            return ()
        body = tuple(f"@@{r}@@" for r in self.fixtures() if self._is_included(r))
        return (
            ("cm_sub.h", ("#ifndef CM_SUB_H", "#define CM_SUB_H", *body, "#endif")),
        )

    def clients(self) -> dict[str, str]:
        """One program with one function per fixture.

        An edit touches one fixture, so nothing but its own function can stop
        compiling or print another line, and a cell runs two programs, not two
        per fixture.
        """
        steps = tuple(self.fixtures().values())
        std = "#include <cstdio>" if self.lang == "c++" else "#include <stdio.h>"
        parts = [f'#include "edit_seed.h"\n{std}']
        parts += [_client_function(step, self.lang) for step in steps]
        empty = "()" if self.lang == "c++" else "(void)"
        calls = "\n".join(f"  use_{s.prefix}();" for s in steps)
        parts.append(f"int main{empty} {{\n{calls}\n  return 0;\n}}\n")
        return {self.name: "\n".join(parts)}


def role_text(step: Step, form: Form) -> RoleText:
    text = form.at(step.prefix)
    return guarded(text.header, step.since), guarded(text.source, step.since)


def _client_function(step: Step, lang: str) -> str:
    form = step.old.at(step.prefix)
    empty = "()" if lang == "c++" else "(void)"
    return (
        guarded(form.client_decl, step.since)
        + f"\nstatic void use_{step.prefix}{empty} {{\n  int r = 0;\n"
        + guarded(form.client, step.since)
        + f'\n  printf("{step.prefix}=%d\\n", r);\n}}'
    )


def client_text(step: Step, lang: str) -> str:
    """A program that uses one fixture."""
    std = "#include <cstdio>" if lang == "c++" else "#include <stdio.h>"
    empty = "()" if lang == "c++" else "(void)"
    return (
        f'#include "edit_seed.h"\n{std}\n{_client_function(step, lang)}\n'
        f"int main{empty} {{\n  use_{step.prefix}();\n  return 0;\n}}\n"
    )


def covering(steps: Iterable[Step]) -> tuple[Step, ...]:
    """The steps that together show every value of every axis of their family, and
    every outcome the family has.

    A step without a ``point`` is its own family and always kept. The corpus
    crosses its operators with every configuration axis, so it takes this
    subset; ``tests/test_abi_edit_corpus_common.py`` runs the whole product.
    """
    seen: set[tuple[str, str, str]] = set()
    kept = []
    by_family: dict[str, list[Step]] = {}
    for step in steps:
        by_family.setdefault(step.pattern, []).append(step)
    for family in by_family.values():
        # Walk the product diagonally, so consecutive picks differ on each axis.
        stride = max(1, len({s.point.get(a) for s in family for a in s.point}))
        order = sorted(
            range(len(family)), key=lambda i: ((i * (stride + 1)) % len(family), i)
        )
        for i in order:
            step = family[i]
            marks = {(step.pattern, axis, v) for axis, v in step.point.items()}
            marks.add((step.pattern, "outcome", step.breaks))
            if not step.point or marks - seen:
                seen |= marks
                kept.append(step)
    return tuple(sorted(kept, key=lambda s: s.name))


def check_siblings(steps: Iterable[Step]) -> list[str]:
    """Steps without a neighbour of the opposite outcome."""
    by_name = {s.name: s for s in steps}
    problems = []
    for step in by_name.values():
        other = by_name.get(step.sibling)
        if other is None:
            problems.append(f"{step.name}: sibling {step.sibling!r} is not a step")
        elif other.compatible == step.compatible:
            problems.append(f"{step.name}: sibling {other.name} has the same outcome")
    return problems
