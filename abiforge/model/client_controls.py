# SPDX-License-Identifier: Apache-2.0
"""Client questions independent of the diagnostic chosen for each edit.

These five experiments previously had no observable effect on the original
client. Only the two typed C uses claim a source break for ordinary callers.
A private member use, a different overload and an unused version have their
own observations. None of the five claims a frozen binary failure.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from abiforge.model.seeds import RoleText, Seed


@dataclass(frozen=True)
class Probe:
    effect: str
    imports: tuple[str, ...]
    program: str
    output: str
    # A second source use that should be rejected when rebuilt. The program
    # above stays compilable, even with the replacement headers.
    rejected: str = ""
    adapted: str = ""
    diagnostic: str = ""
    rebuilt: str = ""


VERSION = "c_elf_alt/empty_version_node_dropped"
PIMPL = "cxx_more/pimpl_member_renamed_under_inline_body"
OPAQUE = "cxx_more/opaque_record_defined"
ATOMIC = "c_elf/field_became_atomic"
CONST = "c_elf/object_lost_const"

PROBES = {
    ATOMIC: Probe(
        "source-break",
        ("flags_b@LIBEDIT_1.0",),
        # Check binding without passing a record whose new type disagrees.
        """int (*volatile slot)(struct flags *) = flags_b;
int main(void) { printf("%d\\n", slot != NULL); }""",
        "1",
        "int *slot(struct flags *p) { return &p->b; }",
        "_Atomic int *slot(struct flags *p) { return &p->b; }",
        "incompatible-pointer-types",
    ),
    CONST: Probe(
        "source-break",
        ("g_k@LIBEDIT_1.0",),
        'int main(void) { printf("%d\\n", g_k); }',
        "3",
        "extern const int g_k;",
        "extern int g_k;",
        "conflicting type qualifiers",
    ),
    VERSION: Probe(
        "unused-version",
        ("api_v1_open@LIBEDIT_1.0",),
        'int main(void) { printf("%d\\n", api_v1_open(41)); }',
        "42",
    ),
    OPAQUE: Probe(
        "rebuild-changed-overload",
        ("_Z7koc_newv", "_Z7koc_getP3KOC"),
        """template<class T, size_t = sizeof(T)> int mode(T*) { return 2; }
int mode(...) { return 1; }
int main() {
    auto *p = koc_new();
    printf("%d %d\\n", koc_get(p), mode(p));
}""",
        "0 1",
        rebuilt="0 2",
    ),
    PIMPL: Probe(
        "detail-source-only",
        ("_ZN3kib2KWC1Ev",),
        'int main() { kib::KW value; printf("%d\\n", value.n()); }',
        "3",
        "int read(kib::detail::Impl& x) { return x.count; }",
        "int read(kib::detail::Impl& x) { return x.size_; }",
        "has no member named 'count'",
    ),
}

# The inline holder reaches the renamed field. A second holder has no
# inline accessor. A third has one but points to an unrelated, longer name.
HOLDERS = Probe(
    "attribution",
    ("_ZN1AC1Ev", "_ZN1BC1Ev", "_ZN1CC1Ev", "_ZNK1B3getEv"),
    'int main() { A a; B b; C c; printf("%d %d %d\\n", a.get(), b.get(), c.get()); }',
    "3 5 9",
)


def holders(member: str) -> Seed:
    header = """namespace detail { struct Impl { int NAME; }; struct ImplProbe { int data; }; }
class A { detail::Impl* p; public: A(); int get() const { return p->NAME; } };
class B { detail::Impl* p; public: B(); int get() const; };
class C { detail::ImplProbe* p; public: C(); int get() const { return p->data; } };"""
    source = """#include "edit_seed.h"
A::A() : p(new detail::Impl{3}) {}
B::B() : p(new detail::Impl{5}) {}
int B::get() const { return p->NAME; }
C::C() : p(new detail::ImplProbe{9}) {}"""
    return Seed(
        "holders",
        "c++",
        (header.replace("NAME", member),),
        (source.replace("NAME", member),),
        {},
    )


def control(case: str, seed: Seed) -> dict[str, RoleText]:
    """Vary one spelling, private representation or unused version per edit."""
    if case == ATOMIC:
        return {"elf.flags": ("struct flags { int a; signed int b; int c; };", "")}
    if case == CONST:
        return {"elf.k": ("extern signed int const g_k;", "const int g_k = 3;")}
    if case == VERSION:
        script, _ = seed.roles["build.vscript"]
        return {
            "build.vscript": (
                script + "\nLIBEDIT_1.2 { local: never_*; } LIBEDIT_1.1;",
                "",
            )
        }
    if case == OPAQUE:
        header, source = seed.roles["k.opq"]
        return {"k.opq": (header, source.replace("int v;", "long spare; int v;"))}
    if case == PIMPL:
        header, source = seed.roles["k.ibr"]
        return {
            "k.ibr": (
                header.replace("* p;", "* impl_;").replace("p->", "impl_->"),
                source.replace(": p(", ": impl_("),
            )
        }
    raise ValueError(f"no control for {case}")


def _check_clients(probe: Probe, clients: dict[str, Any], *, paired: bool) -> None:
    origins = {"old", "new", "control"} if paired else {"old", "new"}
    if clients.keys() != origins:
        raise ValueError("incomplete set of frozen clients")
    for origin, client in clients.items():
        destinations = {"old": origins, "new": {"new"}, "control": {"control", "old"}}[
            origin
        ]
        expected = (probe.rebuilt or probe.output) if origin == "new" else probe.output
        if client["outputs"] != dict.fromkeys(destinations, expected):
            raise ValueError(f"unexpected {origin} client replay")
        if not set(probe.imports) <= set(client["imports"]):
            raise ValueError(f"missing imports on {origin} client")


def _check_receipt(case: str, probe: Probe, receipt: dict[str, Any]) -> None:
    if receipt["effect"] != probe.effect:
        raise ValueError(f"wrong focused effect for {case}")
    _check_clients(probe, receipt["clients"], paired=True)
    if probe.rejected and probe.diagnostic not in receipt["rejection"]:
        raise ValueError(f"unrelated compile failure for {case}")
    if case == VERSION and receipt["versions"] != {
        "old": ["LIBEDIT_1.0", "LIBEDIT_1.1"],
        "new": ["LIBEDIT_1.0"],
        "control": ["LIBEDIT_1.0", "LIBEDIT_1.1", "LIBEDIT_1.2"],
    }:
        raise ValueError("incorrect version nodes")
    if case == PIMPL:
        _check_clients(HOLDERS, receipt["holders"]["clients"], paired=False)


def summary(experiments: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Separate release verdicts and false attribution in a mixed release."""
    effects: Counter[str] = Counter()
    verdicts: Counter[str] = Counter()
    failed = 0
    misattributed = []
    for case, probe in PROBES.items():
        row = experiments[case]
        if "error" in row:
            failed += 1
            continue
        receipt = row["evidence"]["focused"]
        _check_receipt(case, probe, receipt)
        effects[probe.effect] += 1
        controls = receipt["controls"]
        if controls.keys() != {"forward", "reverse"}:
            raise ValueError(f"incomplete paired controls for {case}")
        for report in controls.values():
            verdict = report["verdict"]
            if verdict not in {
                "NO_CHANGE",
                "COMPATIBLE",
                "COMPATIBLE_WITH_RISK",
                "API_BREAK",
                "BREAKING",
            }:
                raise ValueError(f"undecided control for {case}")
            verdicts[verdict] += 1
        if case == PIMPL:
            names = receipt["holders"]["inline_subjects"]
            if names.count("A") != 1:
                raise ValueError("missing or duplicated inline holder")
            misattributed = [name for name in names if name != "A"]
    return {
        "effects": dict(effects),
        "failed": failed,
        "control_verdicts": dict(verdicts),
        "false_blocks": verdicts["API_BREAK"] + verdicts["BREAKING"],
        "unrelated_inline_subjects": misattributed,
    }
