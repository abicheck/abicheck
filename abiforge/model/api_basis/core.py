"""Fixtures and edits of the API basis, and the expectation each edit implies.

An edit states two outcomes, both from the C or C++ standard and the platform
ABI, never from a checker:

* ``old_client``: whether a client compiled against the old header and linked
  to the old library runs the same against the new library
  (``keeps`` or ``breaks``);
* ``rebuilt``: what the same client source does when compiled against the new
  header: ``accepts`` (compiles, same result), ``rejects`` (does not compile)
  or ``differs`` (compiles, other result).

``formal/lean/ApiBasisExport.lean`` computes the same two outcomes from
declarations, and ``abiforge.run.api_goal`` measures them with gcc and clang.
The verdict bounds follow from the outcomes (``verdict_bounds``), so an edit
cannot state a verdict its outcomes contradict.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

OLD_CLIENT = ("keeps", "breaks")
REBUILT = ("accepts", "rejects", "differs")


@dataclass(frozen=True)
class Fixture:
    """One declaration group, its definition and the client lines that use it.

    Every fixture of a family is compiled into one library and one client, so
    names must be unique within the family. ``client`` runs inside ``main`` and
    adds to ``r``; ``client_decl`` sits at namespace scope.
    """

    #: The language-space construct of the fixture's role (``model.space``).
    construct: str
    header: str
    client: str
    source: str = ""
    client_decl: str = ""
    #: The first standard the fixture exists in (a ``__cplusplus`` value).
    since: int = 201103
    #: A second public header, installed beside the seed's own, and its text
    #: (``""``: this release does not have it). The checker is given the
    #: directory as an include root, as for an installed header tree.
    file: str = ""
    file_text: str = ""


@dataclass(frozen=True)
class ApiEdit:
    """One edit of one fixture: its class, new text and the outcomes it has."""

    name: str
    #: ``"<construct>/<class>"`` from ``abiforge.model.edit_model``. More than
    #: one only when the edit is an instance of several constructs' classes.
    classes: tuple[str, ...]
    fixture: str
    old_client: str
    rebuilt: str
    #: The language or ABI rule that decides the two outcomes.
    why: str
    #: The fixture's new header text; ``None`` keeps the old one.
    header: str | None = None
    #: The fixture's new definition; ``None`` keeps the old one.
    source: str | None = None
    #: The new text of the fixture's second header; ``""`` deletes the file and
    #: ``None`` keeps it.
    file_text: str | None = None
    #: ChangeKind names the report must hold, from the edit's meaning.
    kinds: tuple[str, ...] = ()
    #: Alternatives: at least one kind of each set.
    any_of: tuple[tuple[str, ...], ...] = ()
    #: A floor above the one the outcomes imply, or a ceiling above it, for an
    #: edit whose effect on *other* clients than the pinned one differs. State
    #: that client in ``why``.
    verdict_min: str | None = None
    verdict_max: str | None = None
    #: The first standard the *edit* needs, when later than the fixture's.
    since: int | None = None
    #: Conditions of ``NEEDS`` the two outcomes rest on. A build without one of
    #: them makes another edit of the same text, so no cell judges it there.
    needs: tuple[str, ...] = ()
    #: ``EditOp.syntax``: what a compiler of that standard may still lack.
    syntax: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.old_client not in OLD_CLIENT or self.rebuilt not in REBUILT:
            raise ValueError(f"{self.name}: unknown outcome")
        if self.header is None and self.source is None and self.file_text is None:
            raise ValueError(f"{self.name}: changes neither header nor source")
        if self.rebuilt == "differs" and not (self.kinds or self.any_of):
            raise ValueError(f"{self.name}: a changed result must be reported by kind")
        # The ceiling is raised for a client the edit does affect, so silence is
        # not an answer either.
        if self.verdict_max and not (self.kinds or self.any_of):
            raise ValueError(f"{self.name}: a raised ceiling must name its finding")

    @property
    def verdict_bounds(self) -> tuple[str, str]:
        """``(verdict_min, verdict_max)`` the two outcomes imply.

        A result that ``differs`` after a rebuild compiles, and how much a
        changed value matters is the taxonomy's decision per kind. The report
        must name it, so such an edit states its ``kinds``.
        """
        if self.old_client == "breaks":
            low, high = "BREAKING", "BREAKING"
        elif self.rebuilt == "rejects":
            low, high = "API_BREAK", "API_BREAK"
        elif self.rebuilt == "differs":
            low, high = "COMPATIBLE", "API_BREAK"
        else:
            low, high = "NO_CHANGE", "COMPATIBLE"
        return self.verdict_min or low, self.verdict_max or high


@dataclass(frozen=True)
class Family:
    """One gated seed: its fixtures, the edits of them, and its language."""

    #: The seed name, e.g. ``cxx_methods``.
    seed: str
    #: The role prefix, e.g. ``me``; no other seed may use it.
    prefix: str
    lang: str
    fixtures: dict[str, Fixture]
    edits: tuple[ApiEdit, ...]

    def __post_init__(self) -> None:
        names = [e.name for e in self.edits]
        if len(names) != len(set(names)):
            raise ValueError(f"{self.seed}: duplicate edit names")
        for edit in self.edits:
            if edit.fixture not in self.fixtures:
                raise ValueError(f"{edit.name}: no fixture {edit.fixture!r}")

    @property
    def gate(self) -> str:
        return f"{self.prefix}.gate"

    def role(self, fixture: str) -> str:
        return f"{self.prefix}.{fixture}"

    def file_role(self, fixture: str) -> str:
        return f"{self.prefix}.{fixture}.file"

    @property
    def extra_files(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """The seed's further headers, each one role's text."""
        return tuple(
            (f.file, (f"@@{self.file_role(name)}@@",))
            for name, f in self.fixtures.items()
            if f.file
        )

    @property
    def roles(self) -> dict[str, tuple[str, str]]:
        return {
            self.gate: ("", ""),
            **{
                self.role(name): (
                    self.guard(f.header, f.since),
                    self.guard(f.source, f.since),
                )
                for name, f in self.fixtures.items()
            },
            **{
                self.file_role(name): (f.file_text, "")
                for name, f in self.fixtures.items()
                if f.file
            },
        }

    def guard(self, text: str, since: int) -> str:
        """*text* withheld below the standard it needs."""
        if self.lang != "c++" or since <= 201103 or not text:
            return text
        return f"#if __cplusplus >= {since}\n{text}\n#endif"

    def client_guard(self, text: str, f: Fixture) -> str:
        """Client *text* of *f*, withheld where the library has no definition.

        A client newer than its library sees a declaration whose definition the
        library's own standard left out.
        """
        if self.lang == "c++" and f.since > 201103 and f.source and text:
            text = (
                "#if !defined EDIT_LIBRARY_STD || "
                f"EDIT_LIBRARY_STD >= {f.since // 100}\n{text}\n#endif"
            )
        return self.guard(text, f.since)

    @property
    def _slots(self) -> tuple[str, ...]:
        return tuple(f"@@{self.role(name)}@@" for name in self.fixtures)

    @property
    def header_template(self) -> tuple[str, ...]:
        guard = f"EDIT_SEED_{self.prefix.upper()}_H"
        c_open = ("#ifdef __cplusplus", 'extern "C" {', "#endif")
        c_close = ("#ifdef __cplusplus", "}", "#endif")
        return (
            f"#ifndef {guard}",
            f"#define {guard}",
            "#include <stddef.h>",
            *(c_open if self.lang == "c" else ()),
            "#pragma GCC visibility push(default)",
            *self._slots,
            "#pragma GCC visibility pop",
            *(c_close if self.lang == "c" else ()),
            "#endif",
        )

    @property
    def source_template(self) -> tuple[str, ...]:
        return ('#include "edit_seed.h"', *self._slots)

    @property
    def client(self) -> str:
        """One program that uses every fixture and prints one line for each."""
        printf = "std::printf" if self.lang == "c++" else "printf"
        stdio = "<cstdio>" if self.lang == "c++" else "<stdio.h>"
        body: list[str] = []
        for name, f in self.fixtures.items():
            block = (
                f'  {{ int r = 0; {f.client} {printf}("{name}=%d\\n", r); }}'
                if f.client
                else ""
            )
            body.append(self.client_guard(block, f))
        decls = [self.client_guard(f.client_decl, f) for f in self.fixtures.values()]
        lines: Iterable[str] = (
            '#include "edit_seed.h"',
            f"#include {stdio}",
            *filter(None, decls),
            "int main(void) {",
            *filter(None, body),
            "  return 0;",
            "}",
        )
        return "\n".join(lines) + "\n"
