# SPDX-License-Identifier: Apache-2.0
"""What the difference between two definitions of one public macro means.

Both evidence tiers that see macros use it: the header inventory
(:mod:`.public_macro_constants`) and the source replay
(``buildsource.source_diff``), so one edit reads the same at either.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.macro_constants import Constant, evaluate, lost_use
from ..model.macro_decorations import (
    calling_conventions,
    client_effects,
    only_decorates,
)
from ..model.macro_definitions import Definition, MacroTable, Meaning
from .explicit_condition import explicit_conditions_kept
from .release_number_macros import release_number_macros

__all__ = [
    "MacroComparison",
    "Signatures",
    "expansion_changed",
    "macro_became_declaration",
    "macro_change",
    "macro_removed",
    "value_changed",
]

#: Declared name -> how many arguments a call of it may pass; empty for a name
#: that is no function.
Signatures = Mapping[str, Collection[int]]


def value_changed(name: str, before: str, after: str, what: str) -> Change:
    return Change(
        kind=ChangeKind.PUBLIC_MACRO_VALUE_CHANGED,
        symbol=name,
        description=what,
        old_value=before,
        new_value=after,
    )


def macro_removed(name: str, before: str) -> Change:
    return Change(
        kind=ChangeKind.PUBLIC_MACRO_REMOVED,
        symbol=name,
        description=(
            f"Public macro {name!r} was removed from the headers. Source that "
            "uses it no longer compiles; there is no binary footprint."
        ),
        old_value=before,
        new_value="",
    )


def expansion_changed(name: str, before: str, after: str, what: str) -> Change:
    return Change(
        kind=ChangeKind.PUBLIC_MACRO_EXPANSION_CHANGED,
        symbol=name,
        description=what,
        old_value=before,
        new_value=after,
    )


class MacroComparison:
    """The macros both of two headers define, compared one at a time."""

    def __init__(
        self,
        before: MacroTable,
        after: MacroTable,
        *,
        cxx: bool,
        old_calls: Signatures | None = None,
        new_calls: Signatures | None = None,
        library: str = "",
    ) -> None:
        self.before = before
        self.after = after
        self.cxx = cxx
        self.old_calls = old_calls or {}
        self.new_calls = new_calls or {}
        self.releases = release_number_macros(before, after, library)
        #: The macros two versions of one system header define differently.
        self.system = frozenset(
            name
            for name in before.system_names() & after.system_names()
            if before.context(name) != after.context(name)
        )

    def constant(self, meaning: Meaning) -> Constant | None:
        """The constant *meaning* is. Both sides are read for the target of the
        old one: another ``long`` is no edit of a header."""
        return evaluate(meaning.tokens, cxx=self.cxx, widths=self.before.widths)

    def names(self) -> list[str]:
        """The macros a client gets on both sides, from the public header of one
        side at least: the other can define it in a header that one includes."""
        old, new = self.before, self.after
        shared = old.every_name() & new.every_name()
        return sorted(shared & (old.public_names() | new.public_names()))

    def needs_declaration(self, name: str) -> bool:
        """Whether a declared function decides what the uses of *name* are: an
        object-like macro stands for one on one side only."""
        sides = (self.before, self.after)
        a, b = (table.context(name) for table in sides)
        assert a is not None and b is not None
        if (a.params is None) == (b.params is None):
            return False
        table, d = (sides[0], a) if a.params is None else (sides[1], b)
        return bool(d.names) and table.context(d.names) is None

    def only_the_release(self, name: str) -> bool:
        """Whether *name* is a release number, or differs only through one."""
        if name in self.releases:
            return True
        return bool(self.releases) and self.before.meaning(
            name, self.releases
        ) == self.after.meaning(name, self.releases)

    def only_the_system(self, name: str) -> bool:
        """Whether *name* differs only through a macro of a system header."""
        return (
            bool(self.system)
            and self.before.meaning(name) != self.after.meaning(name)
            and self.before.meaning(name, self.system)
            == self.after.meaning(name, self.system)
        )

    def same_calls(self, a: Definition, b: Definition) -> bool:
        """Whether every use *a* allows is written the same way for *b*."""
        if a.params is None:
            if b.params is None:
                return True
            # `open` named a function, so a use of it is a call.
            counts = self._accepts(a.names, self.before, self.old_calls)
            return bool(counts) and all(b.takes(n) for n in counts)
        if b.params is None:
            counts = self._accepts(b.names, self.after, self.new_calls)
            return a.fixed in counts and (not a.variadic or a.fixed + 1 in counts)
        if not b.variadic:
            return not a.variadic and a.fixed == b.fixed
        if b.fixed != a.fixed:
            return b.fixed < a.fixed
        # A call without variable arguments leaves `f(x, )` behind.
        return _needs_more(a) or not _needs_more(b)

    @staticmethod
    def _accepts(name: str, table: MacroTable, calls: Signatures) -> Collection[int]:
        """How many arguments a call of *name* may pass, as far as it is known."""
        d = table.context(name)
        if d is None:
            return calls.get(name, ())
        if d.params is None:
            return ()
        return range(d.fixed, d.fixed + 2) if d.variadic else (d.fixed,)


def macro_change(macros: MacroComparison, name: str) -> Change | None:
    """The finding for a macro both headers define, or None for the same one."""
    a, b = macros.before.context(name), macros.after.context(name)
    assert a is not None and b is not None
    if not macros.same_calls(a, b):
        what = (
            f"Public macro {name!r} is used another way: {_form(a)} became "
            f"{_form(b)}. A use written for the old form does not compile."
        )
        return value_changed(name, a.spelling(), b.spelling(), what)
    old, new = macros.before.meaning(name), macros.after.meaning(name)
    if old == new and (a.params is None) == (b.params is None):
        return None
    if macros.only_the_system(name):
        return None
    shown = a.spelling(), b.spelling()
    if shown[0] == shown[1]:
        shown = " ".join(old.tokens), " ".join(new.tokens)
    change = _by_meaning(macros, name, a, b, old, new, shown)
    if change is not None and macros.only_the_release(name):
        return _version_changed(change)
    return change


def _version_changed(change: Change) -> Change:
    return Change(
        kind=ChangeKind.PUBLIC_MACRO_VERSION_CHANGED,
        symbol=change.symbol,
        description=(
            f"Public macro {change.symbol!r} follows the release number of the "
            "library. Rebuilt code reads the new one."
        ),
        old_value=change.old_value,
        new_value=change.new_value,
    )


def _needs_more(d: Definition) -> bool:
    """Whether a call that passes no variable argument is ill-formed."""
    if not d.variadic:
        return False
    rest = d.parameter_names[-1]
    return any(
        (left, token, right) == (",", rest, ")")
        for left, token, right in zip(d.body, d.body[1:], d.body[2:], strict=False)
    )


def _other_numbers(old: Meaning, new: Meaning) -> bool:
    """Whether two replacements are the same tokens around different numbers.

    ``((lib_err)1)`` and ``((lib_err)2)`` have an unknown type, but not the same
    value. A quoted string takes part as text, not as a number."""
    if len(old.tokens) != len(new.tokens) or old.leaves != new.leaves:
        return False
    pairs = [
        (_number(a), _number(b))
        for a, b in zip(old.tokens, new.tokens, strict=True)
        if a != b
    ]
    if any(a is None or b is None for a, b in pairs):
        return False
    return any(a and b and not a.same_value(b) for a, b in pairs)


def _number(token: str) -> Constant | None:
    number = token.lstrip(".")[:1].isdigit()
    return evaluate((token,), cxx=False) if number else None


def _by_meaning(
    macros: MacroComparison,
    name: str,
    a: Definition,
    b: Definition,
    old: Meaning,
    new: Meaning,
    shown: tuple[str, str],
) -> Change | None:
    settled = not (old.leaves or new.leaves)
    if settled and only_decorates(old.tokens) and only_decorates(new.tokens):
        return _by_decoration(name, old, new, shown)
    if (kept := explicit_conditions_kept(old.tokens, new.tokens)) is not None:
        what = (
            f"Public macro {name!r} gives a constructor another explicit condition: "
            f"{shown[0]} became {shown[1]}."
        )
        if kept:
            return expansion_changed(name, *shown, what)
        what += " An implicit conversion that compiled can be rejected."
        return value_changed(name, *shown, what)
    if a.params is None and b.params is None:
        x, y = macros.constant(old), macros.constant(new)
        if x is not None and y is not None:
            if not x.same_value(y):
                shown = x.spelling(), y.spelling()
                what = f"Public macro {name!r} changed value from {shown[0]} to {shown[1]}."
                return value_changed(name, *shown, what)
            if x.type != y.type:
                what = (
                    f"Public macro {name!r} keeps its value and changes its type from "
                    f"{x.type} to {y.type}. A comparison, an overload or a format string "
                    "that uses it can give another result."
                )
                return expansion_changed(name, *shown, what)
            lost = lost_use(x, y)
            if not lost:
                return None
            what = f"Public macro {name!r} keeps its value, but it {lost}."
            return expansion_changed(name, *shown, what)
        if _other_numbers(old, new):
            return _other_number(name, shown)
    what = (
        f"Public macro {name!r} expands to other text. Rebuilt code gets the new "
        "expansion; built code keeps the old one."
    )
    return expansion_changed(name, *shown, what)


def _other_number(name: str, shown: tuple[str, str]) -> Change:
    what = (
        f"Public macro {name!r} changed value from {shown[0]} to {shown[1]}: "
        "the same text around another number."
    )
    return value_changed(name, *shown, what)


def _by_decoration(
    name: str, before: Meaning, after: Meaning, shown: tuple[str, str]
) -> Change | None:
    """The declarations of the library show theirs; a client's own do not."""
    old, new = before.tokens, after.tokens
    was, now = calling_conventions(old), calling_conventions(new)
    if was != now:
        what = (
            f"Public macro {name!r} gives another calling convention: "
            f"{was or 'the default'} became {now or 'the default'}. A callback declared "
            "with it no longer fits after a rebuild."
        )
        return value_changed(name, *shown, what)
    gone, came = client_effects(old), client_effects(new)
    if gone == came:
        return None
    if _other_numbers(before, after):
        return _other_number(name, shown)
    what = (
        f"Public macro {name!r} gives a declaration other specifiers: "
        f"{', '.join(gone) or 'none'} became {', '.join(came) or 'none'}. One that a "
        "client writes with it changes after a rebuild."
    )
    return expansion_changed(name, *shown, what)


def _form(d: Definition) -> str:
    if d.params is None:
        return "an object-like macro"
    n = d.fixed
    more = " or more" if d.variadic else ""
    return f"a macro of {n}{more} argument{'' if n == 1 and not more else 's'}"


def macro_became_declaration(name: str, before: str) -> Change:
    """The macro is gone and the new headers declare its name."""
    what = (
        f"Public macro {name!r} is a declaration now. Rebuilt code uses the "
        "declaration; built code keeps the expansion, and '#ifdef' no longer sees "
        "the name."
    )
    return expansion_changed(name, before, "", what)
