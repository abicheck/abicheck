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

from abicheck.checker import compare
from abicheck.cli import main
from abicheck.compare.typedef_type_identity import CTypeNames
from abicheck.model import AbiSnapshot, Function, Param
from abicheck.model.entities import RecordType

TYPEDEFS = {
    "handle_t": "void *",
    "alias_t": "handle_t",
    "cbuf_t": "const void *",
    "nothing_t": "void",
    "count_t": "int",
    "rec_t": "struct rec",
    "rec_p": "struct rec *",
    "self": "struct self",
    "cb_t": "int (*)(int, void *)",
    "fn_t": "int (int, handle_t)",
    "vcb_t": "int (*)(int, ...)",
    "row_t": "int[4]",
}
_DECLARATIONS = """
struct rec { int a; }; struct self { int b; };
typedef void *handle_t; typedef handle_t alias_t; typedef const void *cbuf_t;
typedef void nothing_t; typedef int count_t; typedef struct rec rec_t;
typedef struct rec *rec_p; typedef struct self self;
typedef int (*cb_t)(int, void *); typedef int fn_t(int, handle_t);
typedef int (*vcb_t)(int, ...); typedef int row_t[4];
"""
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
    if not shutil.which("gcc"):
        pytest.skip("missing gcc")
    pairs = list(combinations(SPELLINGS, 2))
    body = "".join(
        f'printf("%d", __builtin_types_compatible_p({a}, {b}));' for a, b in pairs
    )
    source = tmp_path / "oracle.c"
    source.write_text(
        f"#include <stdio.h>\n{_DECLARATIONS}int main(void){{{body}return 0;}}\n"
    )
    subprocess.run(["gcc", source, "-o", tmp_path / "oracle"], check=True)
    answer = subprocess.check_output([tmp_path / "oracle"], text=True)
    # (An enum and its underlying type are left out: GCC calls them compatible,
    # and the resolver keeps them apart, which can only withhold a proof.)
    names = CTypeNames(_snapshot())
    resolved = {s: names.resolve(s, parameter=True) for s in SPELLINGS}
    assert None not in resolved.values()
    # The builtin, like a parameter's type, ignores top-level qualifiers.
    wrong = [
        (a, b)
        for (a, b), same in zip(pairs, answer, strict=True)
        if (resolved[a] == resolved[b]) != (same == "1")
    ]
    assert not wrong
    assert answer.count("1") >= 20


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
    assert CTypeNames(snapshot).resolve(spelling) is None


def test_a_scoped_or_ambiguous_alias_proves_nothing() -> None:
    for qualified in (
        {"A::handle_t": "void *"},
        {"handle_t": "void *", "A::handle_t": "int *"},
    ):
        snapshot = _snapshot(typedefs_qualified=qualified)
        assert CTypeNames(snapshot).resolve("handle_t") is None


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
        ("void *", "handle_t", "COMPATIBLE_WITH_RISK", "abi_equivalent_type_changed"),
        ("alias_t", "void *", "COMPATIBLE_WITH_RISK", "abi_equivalent_type_changed"),
        (
            "struct rec *",
            "rec_p",
            "COMPATIBLE_WITH_RISK",
            "abi_equivalent_type_changed",
        ),
        ("void *", "rec_p", "BREAKING", "func_params_changed"),
        ("void *", "handle_t *", "BREAKING", "func_params_changed"),
        ("void *", "unknown_t", "BREAKING", "func_params_changed"),
        ("int", "cbuf_t", "BREAKING", "func_params_changed"),
    ],
)
@pytest.mark.parametrize("language", ["c", "cpp"])
def test_parameter_respelling_keeps_real_breaks(
    before: str, after: str, verdict: str, kind: str, language: str
) -> None:
    assert _verdict(before, after, language=language) == (verdict, {kind})


@pytest.mark.parametrize(
    ("before", "after", "direct"),
    [
        ("void *", "cbuf_t", ("void *", "const void *")),
        ("cbuf_t", "void *", ("const void *", "void *")),
        ("cbuf_t", "handle_t", ("const void *", "void *")),
        ("rec_p", "const rec_t *", ("struct rec *", "const struct rec *")),
    ],
)
def test_a_qualifier_change_reads_as_its_direct_spelling(
    before: str, after: str, direct: tuple[str, str]
) -> None:
    verdict, kinds = _verdict(before, after)
    assert (verdict, kinds) == _verdict(*direct)
    assert kinds < {"param_pointee_qualifier_added", "param_pointee_qualifier_changed"}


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
    assert verdict == ("COMPATIBLE_WITH_RISK" if proved else "BREAKING")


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
        ("same", 0, {"abi_equivalent_type_changed"}),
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
