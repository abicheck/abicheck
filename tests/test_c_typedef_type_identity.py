# SPDX-License-Identifier: Apache-2.0
"""A C slot respelled through a typedef to the same type is not a break.

The oracle for "the same type" is the C compiler, asked with
``__builtin_types_compatible_p`` for every pair of a list of spellings.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from itertools import combinations
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from abicheck.checker import compare
from abicheck.cli import main
from abicheck.compare.typedef_type_identity import CTypeNames
from abicheck.model import AbiSnapshot, Function, Param, Variable
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.entities import EnumType, RecordType, TypeField
from abicheck.model.fact import Fact

TYPEDEFS = {
    "handle_t": "void *",
    "alias_t": "handle_t",
    "cbuf_t": "const void *",
    "nothing_t": "void",
    "count_t": "int",
    "rec_t": "struct rec",
    "rec_p": "struct rec *",
    "crec_p": "const struct rec *",
    "self": "struct self",
    "cb_t": "int (*)(int, void *)",
    "fn_t": "int (int, handle_t)",
    "vcb_t": "int (*)(int, ...)",
    "row_t": "int[4]",
}
#: ``{n}`` is the alignment a header could give each alias of an object type.
#: An alias of ``void`` or of a function type takes no such attribute.
_DECLARATIONS = """
struct rec {{ int a; }}; struct self {{ int b; }};
typedef void *handle_t {0}; typedef handle_t alias_t {1};
typedef const void *cbuf_t {2}; typedef void nothing_t;
typedef int count_t {3}; typedef struct rec rec_t {4};
typedef struct rec *rec_p {5}; typedef struct self self {6};
typedef int (*cb_t)(int, void *) {7}; typedef int fn_t(int, handle_t);
typedef int (*vcb_t)(int, ...) {8}; typedef int row_t[4] {9};
"""
_ALIGNED = [f"__attribute__((aligned({64 << n})))" for n in range(10)]
SPELLINGS = [
    "void *",
    "const void *",
    "void **",
    "void *const *",
    "handle_t",
    "alias_t",
    "handle_t *",
    "const handle_t *",
    "const handle_t",
    "nothing_t *",
    "const nothing_t *",
    "cbuf_t",
    "struct rec *",
    "rec_t *",
    "rec_p",
    "const rec_t *",
    "const rec_p",
    "struct self *",
    "self *",
    "int *",
    "signed int *",
    "count_t *",
    "unsigned *",
    "unsigned int *",
    "long int *",
    "long *",
    "long long *",
    "char *",
    "signed char *",
    "int (*)(int, void *)",
    "int (*)(const count_t, alias_t)",
    "cb_t",
    "fn_t *",
    "int (*)(int, const void *)",
    "int (*)(int, ...)",
    "vcb_t",
    "int (**)(int, void *)",
    "cb_t *",
    "handle_t (*)(int)",
    "void *(*)(int)",
    "int (*)[4]",
    "row_t *",
    "int (*)[5]",
]


def _snapshot(
    version: str = "1",
    typedefs: dict[str, str] | None = None,
    tags: tuple[str, ...] = ("rec", "self"),
    **kw,
) -> AbiSnapshot:
    return AbiSnapshot(
        library="libdemo.so",
        version=version,
        typedefs=dict(TYPEDEFS if typedefs is None else typedefs),
        types=[RecordType(name=tag, kind="struct") for tag in tags],
        language_profile="c",
        **kw,
    )


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="GCC oracle")
def test_resolution_agrees_with_the_compiler_for_every_pair(tmp_path: Path) -> None:
    """Two spellings are proven equal exactly when GCC calls them compatible and
    no alignment on any alias can make them differ behind a pointer."""
    if not shutil.which("gcc"):
        pytest.skip("missing gcc")
    pairs = list(combinations(SPELLINGS, 2))
    levels = [f"_Alignof(__typeof__({'*' * depth}({{0}})0))" for depth in (1, 2)]

    two_deep = {"handle_t *", "const handle_t *", "cb_t *", "void **"}
    two_deep |= {"void *const *", "int (**)(int, void *)"}

    def same(a: str, b: str) -> str:
        if (a in two_deep) != (b in two_deep):
            return "0"
        return " && ".join(
            [f"__builtin_types_compatible_p({a}, {b})"]
            + [
                f"{level.format(a)} == {level.format(b)}"
                for level in levels[: 1 + (a in two_deep)]
            ]
        )

    body = "".join(f'printf("%d", {same(a, b)});' for a, b in pairs)
    source = tmp_path / "oracle.c"
    source.write_text(
        f"#include <stdio.h>\n{_DECLARATIONS.format(*_ALIGNED)}"
        f"int main(void){{{body}return 0;}}\n"
    )
    subprocess.run(["gcc", "-w", source, "-o", tmp_path / "oracle"], check=True)
    answer = subprocess.check_output([tmp_path / "oracle"], text=True)
    # (An enum and its underlying type are left out: GCC calls them compatible,
    # and the resolver keeps them apart, which can only withhold a proof.)
    names = CTypeNames(_snapshot())
    resolved = {s: names.types[s, True] for s in SPELLINGS}
    assert None not in resolved.values()
    # The builtin, like a parameter's type, ignores top-level qualifiers.
    wrong = [
        (a, b)
        for (a, b), same in zip(pairs, answer, strict=True)
        if (resolved[a] == resolved[b]) != (same == "1")
    ]
    assert not wrong
    assert answer.count("1") >= 15


@pytest.mark.parametrize(
    "spelling",
    [
        "loop_a *",
        "clash *",
        "ns::handle_t",
        "std::vector<int> *",
        "int &",
        "_Atomic(int) *",
        "int (*)(int) __attribute__((ms_abi))",
        "int (*)[N]",
        "int (*",
        "const row_t",
        "",
        "*",
        "rec_t rec_t *",
        "int count_t *",
        "int (*)(int count_t)",
        "int (*)(int[4) *",
        "int (*)(void * *(",
        "void (*)(int) int",
    ],
)
def test_no_proof_outside_the_grammar(spelling: str) -> None:
    typedefs = {
        **TYPEDEFS,
        "loop_a": "loop_b",
        "loop_b": "loop_a",
        "clash": "int",
    }
    snapshot = _snapshot(typedefs=typedefs, tags=("clash",))
    assert CTypeNames(snapshot).types[spelling, False] is None


def test_a_scoped_or_ambiguous_alias_proves_nothing() -> None:
    for qualified in (
        {"A::handle_t": "void *"},
        {"handle_t": "void *", "A::handle_t": "int *"},
    ):
        snapshot = _snapshot(typedefs_qualified=qualified)
        assert CTypeNames(snapshot).types["handle_t", False] is None


def _verdict(
    before: str,
    after: str,
    *,
    old_typedefs: dict[str, str] | None = None,
    new_typedefs: dict[str, str] | None = None,
    language: str = "c",
) -> tuple[str, set[str]]:
    def side(version: str, spelling: str, typedefs: dict[str, str] | None):
        return AbiSnapshot(
            library="libdemo.so",
            version=version,
            typedefs=dict(TYPEDEFS if typedefs is None else typedefs),
            types=[RecordType(name="rec", kind="struct")],
            language_profile=language,
            from_headers=True,
            functions=[
                Function(
                    "api",
                    "api",
                    "int",
                    params=[Param("p", spelling)],
                    is_extern_c=True,
                )
            ],
        )

    result = compare(
        side("1", before, old_typedefs or TYPEDEFS),
        side("2", after, new_typedefs or TYPEDEFS),
    )
    return result.verdict.value, {c.kind.value for c in result.changes}


@pytest.mark.parametrize(
    ("before", "after", "verdict", "kind"),
    [
        ("void *", "handle_t", "NO_CHANGE", None),
        ("alias_t", "void *", "NO_CHANGE", None),
        (
            "struct rec *",
            "rec_p",
            "NO_CHANGE",
            None,
        ),
        ("void *", "rec_p", "BREAKING", "func_params_changed"),
        ("void *", "handle_t *", "BREAKING", "func_params_changed"),
        ("int", "count_t", "NO_CHANGE", None),
        (
            "void *",
            "nothing_t *",
            "NO_CHANGE",
            None,
        ),
        (
            "int (*)(int, void *)",
            "cb_t",
            "NO_CHANGE",
            None,
        ),
        # An alias that carries an attribute is recorded like one that does not.
        ("struct rec *", "rec_t *", "BREAKING", "func_params_changed"),
        ("struct rec", "rec_t", "BREAKING", "func_params_changed"),
        ("int *", "count_t *", "BREAKING", "func_params_changed"),
        ("void **", "handle_t *", "BREAKING", "func_params_changed"),
        ("int (*)[4]", "row_t *", "BREAKING", "func_params_changed"),
        ("void *", "unknown_t", "BREAKING", "func_params_changed"),
        ("int", "cbuf_t", "BREAKING", "func_params_changed"),
    ],
)
@pytest.mark.parametrize("language", ["c", "cpp"])
def test_parameter_respelling_keeps_real_breaks(
    before: str, after: str, verdict: str, kind: str | None, language: str
) -> None:
    """Another name for one type is no change of the slot."""
    assert _verdict(before, after, language=language) == (
        verdict,
        {kind} if kind else set(),
    )


@pytest.mark.parametrize(
    ("before", "after", "direct"),
    [
        ("void *", "cbuf_t", ("void *", "const void *")),
        ("cbuf_t", "void *", ("const void *", "void *")),
        ("cbuf_t", "handle_t", ("const void *", "void *")),
        ("rec_p", "crec_p", ("struct rec *", "const struct rec *")),
    ],
)
def test_a_qualifier_change_reads_as_its_direct_spelling(
    before: str, after: str, direct: tuple[str, str]
) -> None:
    verdict, kinds = _verdict(before, after)
    assert (verdict, kinds) == _verdict(*direct)
    assert kinds < {"param_pointee_qualifier_added", "param_pointee_qualifier_changed"}


@pytest.mark.parametrize("word", ["bool", "_Bool"])
@pytest.mark.parametrize("sides", [(True, True), (True, False), (False, True)])
@pytest.mark.parametrize("spelling", ["{}", "{} *", "int (*)({})", "{} (*)(void)"])
def test_a_typedef_named_bool_leaves_every_bool_unproven(
    word: str, sides: tuple[bool, bool], spelling: str
) -> None:
    named = {**TYPEDEFS, "bool": "int"}
    old, new = CTypeNames.pair(
        *(_snapshot(typedefs=named if given else None) for given in sides)
    )
    assert old.types[spelling.format(word), False] is None
    assert new.types[spelling.format(word), False] is None
    plain = CTypeNames(_snapshot())
    assert (
        plain.types[spelling.format("bool"), False]
        == plain.types[spelling.format("_Bool"), False]
    )


def test_only_a_library_name_is_transparent_behind_a_pointer() -> None:
    snapshot = _snapshot(
        typedefs={"h": "struct o", "size_t": "size_impl", "size_impl": "unsigned long"}
        | {"mine": "size_t"}
    )
    snapshot.declarations.types.append(
        RecordType(name="o", kind="struct", is_opaque=True)
    )
    names = CTypeNames(snapshot)
    # The library can define the record privately and rely on the alignment
    # that the public alias gives it.
    assert names.types["h *", False] != names.types["struct o *", False] is not None
    assert names.types["h **", False] != names.types["struct o **", False]
    assert names.types["size_t *", False] == names.types["unsigned long *", False]
    assert names.types["mine *", False] != names.types["size_t *", False]


def _type_names() -> st.SearchStrategy[tuple[str, str]]:
    """``(spelling, expansion)``: the same type with and without aliases."""
    base = st.sampled_from(
        [("nothing_t", "void"), ("void", "void"), ("int", "signed int")]
        + [("long", "long int"), ("struct rec", "struct rec")]
    )
    # Deeper types are refused: test_a_deep_declarator_proves_nothing_...
    star = st.sampled_from(["*", "* const", "* volatile"])
    stars = st.lists(star, min_size=1, max_size=8)
    pointers = st.tuples(st.sampled_from(["", "const "]), base, stars.map(" ".join))
    return pointers.map(
        lambda t: (f"{t[0]}{t[1][0]} {t[2]}", f"{t[0]}{t[1][1]} {t[2]}")
    )


@given(st.lists(_type_names(), min_size=1, max_size=3), _type_names())
@settings(max_examples=150, deadline=None)
def test_resolution_is_the_expansion_of_the_alias(
    parameters: list[tuple[str, str]], result: tuple[str, str]
) -> None:
    """Aliases are generated with their expansion, so no resolver helper is
    asked what is right. A pointer alias at the top of a slot is its target; one
    pointer deeper, the same alias proves nothing."""
    written, expanded = (
        f"{result[side]} (*)({', '.join(p[side] for p in parameters)})"
        for side in (0, 1)
    )
    names = CTypeNames(_snapshot(typedefs={**TYPEDEFS, "alias": written}))
    direct = names.types[expanded, False]
    assert direct is not None
    assert names.types[written, False] == names.types["alias", False] == direct
    assert names.types["alias", True] == direct
    assert (
        names.types["alias *", False]
        != names.types[expanded.replace("(*)", "(**)", 1), False]
    )


def test_each_side_resolves_its_own_typedefs() -> None:
    """The new alias names another type there, whatever it named before."""
    verdict, kinds = _verdict(
        "void *", "handle_t", new_typedefs={**TYPEDEFS, "handle_t": "int *"}
    )
    assert verdict == "BREAKING" and "func_params_changed" in kinds


@pytest.mark.parametrize(
    ("symbol", "proved"),
    [
        ("api", True),
        ("_Z3apii", True),
        ("_ZN2ns3apiEi", False),  # a scope the spelling does not state
        ("_ZN2ns1S3apiEi", False),
        ("_Z3apiIiET_i", False),  # a template parameter could own the name
    ],
)
def test_cxx_needs_a_file_scope_declaration(symbol: str, proved: bool) -> None:
    def side(version: str, result: str) -> AbiSnapshot:
        return AbiSnapshot(
            library="libdemo.so",
            version=version,
            typedefs=dict(TYPEDEFS),
            language_profile="cpp",
            from_headers=True,
            functions=[
                Function(
                    "api",
                    symbol,
                    result,
                    params=[Param("p", "int")],
                    is_extern_c=symbol == "api",
                )
            ],
        )

    verdict = compare(side("1", "void *"), side("2", "handle_t")).verdict.value
    assert verdict == ("NO_CHANGE" if proved else "BREAKING")


_API = """struct payload {{ {member} data; }};
{typedefs}
int px_set(int option, {parameter});
{result} px_get(int option);
extern {variable};
int px_use(struct payload *p);
"""
_BASE = "typedef void *handle_t; typedef const void *cbuf_t; typedef int *ip_t;"


def _header(slot: str, spelling: str) -> str:
    slots = {
        "member": "void *",
        "parameter": "void *value",
        "result": "void *",
        "variable": "void *px_state",
    }
    name = {"parameter": " value", "variable": " px_state"}.get(slot, "")
    slots[slot] = spelling + name
    text = _API.format(typedefs=_BASE, **slots)
    # A member precedes the typedef block in the template.
    return _BASE + "\n" + text.replace(_BASE, "") if slot == "member" else text


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF")
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("slot", ["member", "parameter", "result", "variable"])
def test_cli_live_and_stored_agree(tmp_path: Path, backend: str, slot: str) -> None:
    from click.testing import CliRunner

    if not shutil.which(backend) or not shutil.which("gcc"):
        pytest.skip("missing native frontend or compiler")
    config = ["--set", "compile.lang=c", "--set", f"compile.frontend={backend}"]
    runner = CliRunner()

    def run(*args: object) -> int:
        result = runner.invoke(main, [str(a) for a in args])
        assert result.exit_code in (0, 2, 4), result.output
        return result.exit_code

    for side, spelling in (("old", "void *"), ("same", "handle_t"), ("bad", "ip_t")):
        root = tmp_path / side
        root.mkdir()
        header = _header(slot, spelling)
        (root / "api.h").write_text(header)
        definitions = "\n".join(
            line.removeprefix("extern ").replace(");", "){return 0;}")
            for line in header.splitlines()
            if line.startswith("extern") or " px_" in line or "*px_" in line
        )
        subprocess.run(
            ["gcc", "-O2", "-g0", "-s", "-shared", "-fPIC", "-xc", "-"]
            + ["-I", root, "-o", root / "libpx.so"],
            input=f'#include "api.h"\n{definitions}\n',
            text=True,
            check=True,
        )
        run(
            *("dump", root / "libpx.so", "-H", root / "api.h", *config),
            *("-o", root / "snapshot.json"),
        )
    for side, code, kinds in (
        # ``void *`` and an alias of it are one type: nothing changed.
        ("same", 0, set()),
        ("bad", 4, None),
    ):
        old, new = tmp_path / "old", tmp_path / side
        reports = []
        for operands in (
            [
                *(old / "libpx.so", new / "libpx.so"),
                *("-H", f"old={old / 'api.h'}", "-H", f"new={new / 'api.h'}", *config),
            ],
            [old / "snapshot.json", new / "snapshot.json"],
        ):
            out = new / "report.json"
            assert run("compare", *operands, "-o", f"json={out}") == code
            report = json.loads(out.read_text())
            reports.append((report["verdict"], {c["kind"] for c in report["changes"]}))
        assert reports[0] == reports[1]
        if kinds is not None:
            assert reports[0][1] == kinds


@pytest.mark.parametrize(
    ("before", "after", "depths", "kept"),
    [
        ("int", "int", (1, 2), True),
        ("int", "int", (0, 3), True),
        ("void *", "void *", (0, 2), True),
        ("handle_t", "handle_t", (2, 3), True),
        ("void *", "handle_t", (1, 0), False),
        ("handle_t", "void *", (0, 1), False),
        ("handle_t *", "void **", (1, 2), False),
        ("void *", "handle_t *", (1, 1), None),
        ("void *", "handle_t *", (1, 2), True),
    ],
)
def test_a_return_depth_change_needs_an_explaining_spelling(
    before: str, after: str, depths: tuple[int, int], kept: bool | None
) -> None:
    """A recorded depth change is dropped only when the resolved types agree
    and no recorded depth exceeds theirs: an unresolved alias only hides."""

    def side(version: str, spelling: str, depth: int) -> AbiSnapshot:
        function = Function(
            "api", "api", spelling, return_pointer_depth=depth, is_extern_c=True
        )
        return _snapshot(version, from_headers=True, functions=[function])

    result = compare(side("1", before, depths[0]), side("2", after, depths[1]))
    kinds = {change.kind.value for change in result.changes}
    if kept is None:
        assert "return_pointer_level_changed" not in kinds
        assert "func_return_changed" in kinds
    else:
        assert ("return_pointer_level_changed" in kinds) is kept


@pytest.mark.parametrize("length", [2, 31, 32, 33, 40])
def test_a_typedef_chain_is_followed_to_a_fixed_depth(length: int) -> None:
    chain = {f"t{n}": f"t{n + 1}" for n in range(length)} | {f"t{length}": "void *"}
    names = CTypeNames(_snapshot(typedefs=chain))
    assert (names.types["t0", False] == names.types["void *", False]) is (length < 32)


@pytest.mark.parametrize(
    ("written", "adjusted", "equal"),
    [
        ("int[4]", "int *", True),
        ("int[4]", "int[9]", True),
        ("int[4]", "long *", False),
        # The array alias could carry an alignment the caller has to honour.
        ("row_t", "int *", False),
        ("fn_t", "int (*)(int, void *)", True),
        ("fn_t", "int (*)(int, int *)", False),
        ("const count_t", "int", True),
    ],
)
def test_a_parameter_has_its_adjusted_type(
    written: str, adjusted: str, equal: bool
) -> None:
    """C17 6.7.6.3p7-8: an array or function parameter is a pointer."""
    names = CTypeNames(_snapshot())
    assert (names.types[written, True] == names.types[adjusted, True]) is equal


@pytest.mark.parametrize(
    ("before", "after"),
    [("void *", "handle_t"), ("handle_t", "alias_t"), ("struct rec *", "rec_p")],
)
@pytest.mark.parametrize("slot", ["parameter", "result", "variable", "field"])
@pytest.mark.parametrize("global_scope", [True, False])
@pytest.mark.parametrize("scoped_aliases", [True, False])
def test_a_cxx_slot_in_a_scope_needs_the_scope_of_its_aliases(
    before: str, after: str, slot: str, global_scope: bool, scoped_aliases: bool
) -> None:
    """Inside a C++ namespace the same words can name another type, and a
    snapshot from before schema v25 does not say which scope declares a name."""

    def side(version: str, spelling: str) -> AbiSnapshot:
        scope = "" if global_scope else "ns::"
        function = Function(
            f"{scope}api",
            "_Z3apiPv" if global_scope else "_ZN2ns3apiEPv",
            spelling if slot == "result" else "int",
            params=[
                Param("p", spelling if slot == "parameter" else f"{scope}holder *")
            ],
        )
        variable = Variable(
            f"{scope}item",
            "item" if global_scope else "_ZN2ns4itemE",
            spelling if slot == "variable" else "int",
        )
        holder = RecordType(
            name=f"{scope}holder",
            kind="struct",
            size_bits=64,
            fields=[TypeField("f", spelling if slot == "field" else "long", 0)],
        )
        return AbiSnapshot(
            library="libdemo.so",
            version=version,
            typedefs=dict(TYPEDEFS),
            typedefs_qualified=dict(TYPEDEFS) if scoped_aliases else {},
            types=[RecordType(name="rec", kind="struct"), holder],
            functions=[function],
            variables=[variable],
            language_profile="cpp",
            from_headers=True,
        )

    kinds = {c.kind.value for c in compare(side("1", before), side("2", after)).changes}
    if scoped_aliases or (global_scope and slot != "field"):
        assert not kinds
    elif slot != "parameter":  # also proven by the unchanged mangled name
        assert kinds - {"abi_equivalent_type_changed"}


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (("void *", "void *"), ("handle_t", "const void *")),
        (("void *", "void *"), ("const void *", "handle_t")),
        (("handle_t", "const void *"), ("alias_t", "void *")),
        (("struct rec *", "int"), ("const struct rec *", "count_t")),
        (("void *", "void *"), ("cbuf_t", "const void *")),
    ],
)
def test_a_respelled_slot_does_not_hide_a_qualifier_in_the_next(
    before: tuple[str, str], after: tuple[str, str]
) -> None:
    """Each slot gets the finding it would get alone, whatever its neighbour."""

    def kinds(old: tuple[str, ...], new: tuple[str, ...]) -> set[str]:
        sides = [
            AbiSnapshot(
                library="libdemo.so",
                version=str(n),
                typedefs=dict(TYPEDEFS),
                types=[RecordType(name="rec", kind="struct")],
                language_profile="c",
                from_headers=True,
                functions=[
                    Function(
                        "api",
                        "api",
                        "int",
                        params=[Param(f"p{i}", t) for i, t in enumerate(types)],
                        is_extern_c=True,
                    )
                ],
            )
            for n, types in enumerate((old, new))
        ]
        changes = compare(*sides).changes
        assert "func_params_changed" not in {c.kind.value for c in changes}
        return {c.kind.value for c in changes} - {"abi_equivalent_type_changed"}

    alone = [kinds((old,), (new,)) for old, new in zip(before, after)]
    assert kinds(before, after) == alone[0] | alone[1] != set()


@pytest.mark.parametrize("shape", ["void (*)({0}, {0})", "{0} (*)({0}, {0} *)"])
def test_a_branching_typedef_graph_is_not_expanded_without_a_bound(shape: str) -> None:
    """Each level at least doubles the expansion, far below the depth limit."""
    graph = {"t0": "void (*)(void)"}
    graph |= {f"t{n}": shape.format(f"t{n - 1}") for n in range(1, 31)}
    names = CTypeNames(_snapshot(typedefs=graph))
    assert names.types["t3", True] == names.types[graph["t3"], True] is not None
    # Without a bound this takes 2**30 steps or more.
    assert names.types["t30", True] is None
    # The work spent on one spelling does not count against the next.
    assert names.types["t3 *", False] is not None


@pytest.mark.parametrize("scoped", ["record", "enum"])
@pytest.mark.parametrize("spelling", ["o *", "struct o *", "h", "int (*)(o *)"])
def test_a_tag_that_a_scope_also_declares_proves_nothing(
    scoped: str, spelling: str
) -> None:
    """An ``extern "C"`` function in ``m`` writes ``m::o`` as ``o``."""
    typedefs = {"h": "o *"}
    snapshot = _snapshot(typedefs=typedefs, tags=("o",))
    assert CTypeNames(snapshot).types[spelling, False] is not None
    if scoped == "record":
        snapshot.declarations.types.append(
            RecordType(name="o", kind="struct", qualified_name="m::o")
        )
    else:
        snapshot.declarations.enums.append(EnumType("o", [], qualified_name="m::o"))
    assert CTypeNames(snapshot).types[spelling, False] is None


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF")
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("body", [" { long b[4]; }", ""])
def test_a_namespaced_c_function_keeps_a_break_between_namesakes(
    tmp_path: Path, backend: str, body: str
) -> None:
    from click.testing import CliRunner

    from abicheck.cli import main

    if not shutil.which(backend) or not shutil.which("g++"):
        pytest.skip("missing native frontend or compiler")
    args: list[str] = ["compare"]
    selected: list[str] = []
    for side, written in (("old", "o *"), ("new", "h")):
        root = tmp_path / side
        root.mkdir()
        (root / "api.h").write_text(
            "struct o { int a; }; typedef o *h;\n"
            f'namespace m {{ struct o{body}; extern "C" int f({written} p); }}\n'
        )
        subprocess.run(
            ["g++", "-O2", "-g0", "-s", "-shared", "-fPIC", "-xc++", "-"]
            + ["-I", root, "-o", root / "libpx.so"],
            input='#include "api.h"\n'
            f"namespace m {{ int f({written} p) {{ return p != 0; }} }}\n",
            text=True,
            check=True,
        )
        args.append(str(root / "libpx.so"))
        selected += ["-H", f"{side}={root / 'api.h'}"]
    args += [*selected, "--set", "compile.lang=c++"]
    args += ["--set", f"compile.frontend={backend}"]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 4, result.output


@pytest.mark.parametrize(
    "spelling",
    [
        "int (*)" + "[1]" * 1100,
        "int " + "*" * 5000,
        "int " + "(" * 3000 + "*" + ")" * 3000,
        "int (*" * 900 + ")(void)" * 900,
        "int (*)(" * 900 + "int" + ")" * 900,
    ],
    ids=["arrays", "pointers", "groups", "results", "callbacks"],
)
def test_a_deep_declarator_proves_nothing_and_does_not_fail(spelling: str) -> None:
    assert CTypeNames(_snapshot()).types[spelling, True] is None
    # The depth counts through typedefs too.
    chain = {"d0": "int"} | {f"d{n}": f"d{n - 1} " + "*" * 30 for n in range(1, 30)}
    names = CTypeNames(_snapshot(typedefs=chain))
    assert names.types["d29", True] is None
    assert names.types["d1 *", True] is not None
    # A wide type is not a deep one.
    wide = f"int (*)({', '.join(['int *'] * 40)})"
    assert names.types[wide, True] is not None


_SLOTS = ["parameter", "beside a qualifier", "return", "variable", "field", "typedef"]


_RETYPES = {
    "func_params_changed",
    "func_return_changed",
    "var_type_changed",
    "type_field_type_changed",
    "typedef_base_changed",
}


def _slot_side(
    slot: str,
    spelling: str,
    size: int | None,
    absent: Fact[AbiFundamental] | None = None,
) -> AbiSnapshot:
    fact = absent
    if size is not None:
        fact = Fact.present(AbiFundamental(FundamentalEncoding.FLOAT, size, size))
    side = _snapshot(typedefs={"ld_t": "long double"})
    d = side.declarations
    if slot in ("parameter", "beside a qualifier"):
        params = [Param("x", spelling, type_abi_fact=fact)]
        if slot != "parameter":
            const = "const " if spelling == "ld_t" else ""
            params.append(Param("p", f"{const}void *"))
        d.functions.append(Function("f", "f", "int", params=params))
    elif slot == "return":
        d.functions.append(Function("f", "f", spelling, return_type_abi_fact=fact))
    elif slot == "variable":
        d.variables.append(Variable("v", "v", spelling, type_abi_fact=fact))
    elif slot == "field":
        field = TypeField("x", spelling, offset_bits=0, type_abi_fact=fact)
        d.types.append(RecordType("s", "struct", fields=[field]))
    else:
        d.typedefs["t"] = spelling
        side.typedef_abi_facts = {} if fact is None else {"t": fact}
    return side


@pytest.mark.parametrize("slot", _SLOTS)
@pytest.mark.parametrize(
    ("old", "new"), [(16, 8), (8, 16), (8, 8), (8, None), (None, 8), (None, None)]
)
def test_a_recorded_abi_difference_overrides_equal_names(
    slot: str, old: int | None, new: int | None
) -> None:
    """``-mlong-double-64`` changes the type that ``long double`` names. A size
    that only one side records leaves the other side's type open."""
    sides = _slot_side(slot, "long double", old), _slot_side(slot, "ld_t", new)
    kinds = {c.kind.value for c in compare(*sides).changes}
    broken = kinds & _RETYPES
    assert bool(broken) is (new != old), kinds
    if broken:
        assert "abi_equivalent_type_changed" not in kinds


@pytest.mark.parametrize(
    ("fact", "proven"),
    [
        (Fact.not_collected(), True),
        (Fact.unsupported(), True),
        (Fact.failed("no layout"), False),
        (
            Fact.partial(AbiFundamental(FundamentalEncoding.FLOAT, 8, 8), "size only"),
            False,
        ),
    ],
    ids=["not collected", "unsupported", "failed", "partial"],
)
@pytest.mark.parametrize("slot", _SLOTS)
def test_an_incomplete_abi_fact_is_not_read_as_equality(
    slot: str, fact: Fact[AbiFundamental], proven: bool
) -> None:
    for facts in ((fact, None), (None, fact), (fact, fact)):
        spellings = zip(("long double", "ld_t"), facts)
        sides = [_slot_side(slot, text, None, absent) for text, absent in spellings]
        kinds = {c.kind.value for c in compare(*sides).changes}
        broken = kinds & _RETYPES
        assert bool(broken) is not proven, (facts, kinds)


@pytest.mark.parametrize("slot", ["variable", "typedef"])
@pytest.mark.parametrize(
    ("old", "new", "equal"),
    [
        ("const double", "volatile double", False),
        ("volatile double", "const double", False),
        ("cd_t", "volatile double", False),
        ("volatile double", "cd_t", False),
        ("const double", "const volatile double", True),
        ("cd_t", "const volatile double", True),
        ("double", "volatile double", True),
        ("void *const", "void *volatile", False),
        ("void *volatile", "void *const", False),
        ("void *const", "void *const volatile", True),
        ("const void *", "void *const", False),
    ],
)
def test_an_object_that_gains_or_loses_const_is_not_equivalent(
    slot: str, old: str, new: str, equal: bool
) -> None:
    """Size and encoding do not show that an object moved to read-only storage."""
    fact = Fact.present(AbiFundamental(FundamentalEncoding.FLOAT, 8, 8))
    sides = []
    for spelling in (old, new):
        side = _snapshot(typedefs={"cd_t": "const double"})
        if slot == "variable":
            side.declarations.variables.append(
                Variable("v", "v", spelling, type_abi_fact=fact)
            )
        else:
            side.declarations.typedefs["tt"] = spelling
            side.typedef_abi_facts = {"tt": fact}
        sides.append(side)
    kinds = {c.kind.value for c in compare(*sides).changes}
    assert ("abi_equivalent_type_changed" in kinds) is equal, kinds
    broken = {"var_type_changed", "typedef_base_changed"} & kinds
    assert bool(broken) is not equal, kinds


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF")
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("narrow", [False, True])
@pytest.mark.parametrize("cv", ["", "const "])
def test_an_option_that_changes_a_type_is_not_called_equivalent(
    tmp_path: Path, backend: str, narrow: bool, cv: str
) -> None:
    from click.testing import CliRunner

    if not shutil.which(backend) or not shutil.which("gcc"):
        pytest.skip("missing native frontend or compiler")
    if platform.machine() != "x86_64":
        pytest.skip("-mlong-double-64 is an x86 option")
    snapshots = []
    for side, written in (("old", f"{cv}long double"), ("new", "ld_t")):
        root = tmp_path / side
        root.mkdir()
        text = f"typedef long double ld_t;\nint f({written} x);\n"
        (root / "api.h").write_text(text)
        extra = ["-mlong-double-64"] if narrow and side == "new" else []
        subprocess.run(
            ["gcc", "-O2", "-g0", "-s", "-shared", "-fPIC", "-xc", "-", *extra]
            + ["-I", root, "-o", root / "libpx.so"],
            input='#include "api.h"\nint f(ld_t x) { return x > 1; }\n',
            text=True,
            check=True,
        )
        args = ["dump", root / "libpx.so", "-H", root / "api.h", "-o", root / "s.json"]
        args += ["--set", "compile.lang=c", "--set", f"compile.frontend={backend}"]
        if extra:
            args += ["--set", f"compile.options=[{extra[0]}]"]
        result = CliRunner().invoke(main, [str(a) for a in args])
        assert result.exit_code == 0, result.output
        snapshots.append(str(root / "s.json"))
    out = tmp_path / "r.json"
    result = CliRunner().invoke(main, ["compare", *snapshots, "-o", f"json={out}"])
    assert result.exit_code == (4 if narrow else 0), result.output
    kinds = {c["kind"] for c in json.loads(out.read_text())["changes"]}
    assert ("func_params_changed" in kinds) is narrow
    assert kinds or not narrow
    assert "abi_equivalent_type_changed" not in kinds


@pytest.mark.parametrize(
    ("postfix", "abstract"),
    [
        ("long int[2]*", "long (*)[2]"),
        ("long[2]**", "long (**)[2]"),
        ("const long[2][3] *", "const long (*)[2][3]"),
    ],
)
def test_the_spelling_of_a_pointer_to_an_array(postfix: str, abstract: str) -> None:
    """Frontends print ``T[N]*``; C writes ``T (*)[N]``. Both name one type."""
    types = CTypeNames(_snapshot()).types
    assert types[postfix, False] == types[abstract, False] is not None
    assert types[postfix, False] != types[postfix.replace("2", "9") + "*", False]
