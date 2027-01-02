# SPDX-License-Identifier: Apache-2.0
"""C callback parameters with a fixed compatible integer type."""

import pytest

from abicheck.compare.abi_equivalent_retype import refine_abi_equivalent_retypes
from abicheck.model import AbiSnapshot, EnumType, Fact
from abicheck.model.abi_fundamental import (
    AbiFundamental,
    FundamentalEncoding,
    Indirection,
)
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.elf_facts import ElfMetadata


def _side(arg):
    s = AbiSnapshot(
        library="lib",
        version="1",
        from_headers=True,
        language_profile="c",
        typedefs={"cb": f"int (*)({arg})"},
        enums=[EnumType("Byte", underlying_type="unsigned char")],
    )
    s.elf = ElfMetadata(machine="EM_X86_64", elf_class=64)
    s.typedef_abi_facts = {
        "cb": Fact.present(
            AbiFundamental(
                FundamentalEncoding.UNSIGNED, 8, 8, indirection=Indirection.POINTER
            )
        )
    }
    return s


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize(
    "target,problem",
    [
        ("unsigned char", ""),
        ("unsigned char", "bare"),
        ("signed char", ""),
        ("unsigned short", ""),
        ("unsigned char, int", ""),
        ("unsigned char, ...", ""),
        *[
            ("unsigned char", p)
            for p in (
                "result",
                "unknown",
                "ambiguous",
                "missing",
                "other_abi",
                "other_language",
                "unavailable",
                "different_enum",
            )
        ],
    ],
)
def test_underlying_callback_parameter(reverse, target, problem):
    a, b = _side("Byte" if problem == "bare" else "enum Byte"), _side(target)
    if problem == "result":
        b.declarations.typedefs["cb"] = "long (*)(unsigned char)"
    if problem == "unknown":
        a.declarations.enums[0].underlying_type = "?"
    if problem == "ambiguous":
        a.declarations.enums.append(EnumType("Byte", underlying_type="unsigned char"))
    if problem == "missing":
        a.declarations.enums.clear()
    if problem == "other_abi":
        b.elf.elf_class = 32
    if problem == "other_language":
        a.language_profile = "c++"
    if problem == "unavailable":
        a.typedef_abi_facts = {}
    if problem == "different_enum":
        b.declarations.enums[0].underlying_type = "signed char"
    if reverse:
        a, b = b, a
    change = Change(
        kind=ChangeKind.TYPEDEF_BASE_CHANGED,
        symbol="cb",
        description="typedef changed",
        old_value=a.declarations.typedefs["cb"],
        new_value=b.declarations.typedefs["cb"],
    )
    (out,) = refine_abi_equivalent_retypes([change], a, b)
    compatible = target == "unsigned char" and problem in ("", "bare")
    expected = (
        ChangeKind.ABI_EQUIVALENT_TYPE_CHANGED
        if compatible
        else ChangeKind.TYPEDEF_BASE_CHANGED
    )
    assert out.kind == expected
    assert (out.old_value, out.new_value) == (change.old_value, change.new_value)


@pytest.mark.integration
@pytest.mark.parametrize("backend,family", [("castxml", "gcc"), ("clang", "clang")])
def test_c23_callback_retarget(tmp_path, backend, family):
    """Only a compatible parameter may keep the binary contract."""
    import shutil
    from dataclasses import replace

    from abiforge.model.api_variants import schedule
    from abiforge.model.api_variants.core import Instance
    from abiforge.run.api_variants import build, driver, judge, outcomes
    from abiforge.run.c_abi_l2 import native_glibc_version

    cc = driver(family, "c23")
    if not native_glibc_version() or not cc or not shutil.which(backend):
        pytest.skip("needs Linux AMD64, header reader and compiler")
    from subprocess import run

    probe = run(
        [cc, "-std=c2x", "-xc", "-", "-fsyntax-only"],
        text=True,
        input="enum E : unsigned char { A };",
        capture_output=True,
    )
    if probe.returncode:
        pytest.skip("requires fixed C enumeration support")
    for edit, kind in (("same", "uchar"), ("size_change", "enum")):
        cls = "retarget_same_size" if edit == "same" else "retarget_size_change"
        inst = Instance.parse(
            f"typedef/{cls},enum_fixed,{kind},callback_parameter,global,typedef,c23"
        )
        pair = schedule.render(inst)
        root = tmp_path / edit
        if edit == "size_change":
            # A callback testing for 7 must agree with its caller. The old
            # parameter takes the low byte of 263, the new one takes all bits.
            pair = replace(
                pair,
                source=tuple(
                    code.replace("v_obj = V_LAST;", "v_obj = (enum VTiny)263;")
                    .replace(
                        "v_obj = (enum VColor)V_LAST;", "v_obj = (enum VColor)263;"
                    )
                    .replace("a(v_obj) == 1", "a(v_obj) == (v_obj == 7)")
                    for code in pair.source
                ),
            )
        # Materialize different images even if both optimized calls are identical.
        pair = replace(
            pair,
            source=tuple(
                code + f"\nint revision(void) {{ return {v}; }}"
                for v, code in enumerate(pair.source)
            ),
        )
        sides = [build(pair, i, root / str(i), cc, "c23") for i in (0, 1)]
        assert sides[0].so.read_bytes() != sides[1].so.read_bytes()
        old, rebuilt = outcomes(pair, sides, root, family, cc, "c23")
        verdict, kinds = judge(sides, backend, None, "c23")
        if edit == "same":
            assert (old, rebuilt) == ("keeps", "accepts")
            assert (
                verdict == "COMPATIBLE_WITH_RISK"
                and "ABI_EQUIVALENT_TYPE_CHANGED" in kinds
            )
        else:
            assert (old, rebuilt) == ("breaks", "rejects")
            assert verdict == "BREAKING" and "TYPEDEF_BASE_CHANGED" in kinds
