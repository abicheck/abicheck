"""Recorded corpus mismatches: strict xfails, each tied to a known-gaps entry.

A ``Known`` entry says: for this operator on these seeds, under configs where
``when`` holds, the cell reconciles to exactly ``cls``. The corpus test
xfails such a cell only while that class reproduces; any other class, a pass
included, fails, so a fixed detector forces the entry (and its
``docs/contribute/known-gaps.md`` row, named in ``gap``) to be removed.

Nothing here is fixed in abicheck: entries record detector findings, they do
not excuse harness bugs (``oracle-conflict`` is never allowed).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from abiforge.model.config import Config

_CLASSES = frozenset({"cxx_classes"})

GAP_O2_STD = (
    "An `-O2` rebuild of a C++ library that uses `std::string` reads as a risk on gcc, "
    "or a break on MinGW"
)
GAP_FLAG_INVISIBLE_LAYOUT = (
    "A config-level layout flag a public header cannot carry: stripped {B,H} reads the "
    "layout without it (reduced-assurance signal pending the WS-2 ADR, plan §11.2)"
)


def _ev(*levels: str) -> Callable[[Config], bool]:
    return lambda c: c.evidence in levels


@dataclass(frozen=True)
class Known:
    op: str
    seeds: frozenset[str]
    cls: str
    when: Callable[[Config], bool]
    reason: str
    gap: str
    # The exact finding: ``abiforge.model.expect.issue_keys`` of the problems,
    # and the abicheck verdicts it was observed with. A cell xfails only when
    # class, issues and verdict all match; anything else fails.
    issues: frozenset[str]
    verdicts: frozenset[str]
    # Another class the same finding reconciles to under some consumers: an
    # over-strong verdict is ``false-positive`` where every consumer runs and
    # compiles, ``wrong-verdict`` where one observes a source break (a
    # compiler that rejects an implicit declaration) -- the finding is the same.
    also_cls: frozenset[str] = frozenset()

    def expected_cls(self, execution_available: bool) -> str:
        """The class this finding reconciles to on a host with or without execution.

        ``false-clean`` and ``false-positive`` need the execution oracle (to
        show the break, or that consumers still run); where it is unavailable
        (a non-ELF host) the same issues read as the plain verdict or kind
        mismatch ``reconcile`` gives them.
        """
        if execution_available or self.cls not in ("false-clean", "false-positive"):
            return self.cls
        verdict_issue = any(
            i.startswith(("weaker-than:", "stronger-than:")) for i in self.issues
        )
        return "wrong-verdict" if verdict_issue else "wrong-kind"

    def matches(
        self,
        cls: str,
        issues: frozenset[str],
        verdict: str,
        execution_available: bool = True,
    ) -> bool:
        return (
            (cls == self.expected_cls(execution_available) or cls in self.also_cls)
            and issues == self.issues
            and verdict in self.verdicts
        )


KNOWN: tuple[Known, ...] = (
    # Stripped {B,H}: a config-level layout flag the public header cannot carry
    # ADR-095 keeps these detail/overstatement cases open without build data.
    Known(
        "field_removed_without_shrink",
        frozenset({"cxx_more"}),
        "wrong-kind",
        lambda c: (
            c.stripped
            and not c.build_data
            and c.header_backend == "clang"
            and c.flags.pack == 1
        ),
        "-fpack-struct=1 leaves no hole: the header dump lays out the record without "
        "the flag, so the offset and size changes read as the field removal alone",
        GAP_FLAG_INVISIBLE_LAYOUT,
        issues=frozenset(
            {"none-of:TYPE_FIELD_OFFSET_CHANGED", "none-of:TYPE_SIZE_CHANGED"}
        ),
        verdicts=frozenset({"BREAKING"}),
    ),
    Known(
        "array_grown_into_padding",
        frozenset({"cxx_more"}),
        "wrong-kind",
        lambda c: c.stripped and not c.build_data and c.flags.pack == 1,
        "-fpack-struct=1 leaves no padding: the grown array reads as a type change, not "
        "an offset or size change, without the layout flag",
        GAP_FLAG_INVISIBLE_LAYOUT,
        issues=frozenset(
            {"none-of:TYPE_FIELD_OFFSET_CHANGED", "none-of:TYPE_SIZE_CHANGED"}
        ),
        verdicts=frozenset({"BREAKING"}),
    ),
    Known(
        "enum_underlying_narrow",
        frozenset({"cxx_classes"}),
        "false-positive",
        lambda c: c.stripped and not c.build_data and c.flags.short_enums,
        "-fshort-enums already sizes the enum to its values, so narrowing the underlying "
        "type leaves the size unchanged (both consumers run); the header dump without the "
        "flag reads ENUM_UNDERLYING_SIZE_CHANGED (BREAKING)",
        GAP_FLAG_INVISIBLE_LAYOUT,
        issues=frozenset({"stronger-than:COMPATIBLE_WITH_RISK"}),
        verdicts=frozenset({"BREAKING"}),
    ),
    Known(
        "rebuild_optimized",
        frozenset({"cxx_stdlib"}),
        "false-positive",
        # PE records no binding, so the coalesced-copy rule has no signal there
        # (ADR-089's PE limit); against libc++ (macOS) the rebuild reads NO_CHANGE.
        # gcc (MinGW) is libstdc++; the old probe of the installed driver made the
        # record depend on the runner. A pinned family is the same condition here.
        lambda c: c.objfmt == "pe" and c.producer.family == "gcc",
        "MinGW: -O2 inlines the std::string instantiations the -O0 build exported; a PE "
        "export carries no WEAK binding, so their loss reads func_removed / "
        "func_visibility_changed (BREAKING) while every consumer still runs",
        GAP_O2_STD,
        issues=frozenset({"stronger-than:COMPATIBLE"}),
        verdicts=frozenset({"BREAKING", "COMPATIBLE_WITH_RISK"}),
    ),
)


def known_mismatch(op: str, seed: str, config: Config) -> Known | None:
    for k in KNOWN:
        if k.op == op and seed in k.seeds and k.when(config):
            return k
    return None
