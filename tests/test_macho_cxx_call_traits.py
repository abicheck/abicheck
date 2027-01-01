# SPDX-License-Identifier: Apache-2.0
"""Apple Itanium C++ call traits and declaration identities."""

import pytest

from abicheck.compare.value_passing import diff_value_passing
from abicheck.extract.headers.clang.deleted_comparisons import literal_operator
from abicheck.extract.headers.clang.private_access import collect_private_access
from abicheck.model import AbiSnapshot, Fact, Function, Param, RecordType, TypeField
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.export_read import ExportReadState
from abicheck.model.macho_facts import MachoExport, MachoMetadata
from abicheck.policy.unused_private_members import _unlinkable


def _snapshot(
    trivial: bool | None, bits: int | None = 32, cpu: str = "ARM64"
) -> AbiSnapshot:
    symbol = "_Z4echo1S"
    snap = AbiSnapshot(
        library="lib.dylib",
        version="1",
        from_headers=True,
        macho=MachoMetadata(cpu_type=cpu, exports=[MachoExport(symbol)]),
    )
    scalar = Fact.present(AbiFundamental(FundamentalEncoding.SIGNED, 4, 4))
    fields = [
        TypeField(f"x{i}", "int", offset_bits=i * 32, type_abi_fact=scalar)
        for i in range((bits or 32) // 32)
    ]
    snap.declarations.types = [
        RecordType(
            "S",
            "struct",
            fields=fields,
            size_bits=bits,
            alignment_bits=32,
            trivial_for_calls=trivial,
        )
    ]
    identity: Fact[tuple[str, ...]] = Fact.present(("S",))
    snap.declarations.functions = [
        Function(
            "echo",
            symbol,
            "S",
            params=[Param("value", "S", type_identities_fact=identity)],
            return_type_identities_fact=identity,
            return_by_value_fact=Fact.present(True),
        )
    ]
    return snap


@pytest.mark.parametrize(
    ("cpu", "direct"), [("ARM64", "general"), ("X86_64", "regs(INTEGER)")]
)
def test_apple_invisible_result_and_parameter(cpu: str, direct: str) -> None:
    before, after = _snapshot(True, cpu=cpu), _snapshot(False, cpu=cpu)
    operands = (f"ret:{direct}|p0:{direct}", "ret:sret|p0:invisible-reference")
    for left, right, expected in (
        (before, after, operands),
        (after, before, operands[::-1]),
    ):
        [finding] = diff_value_passing(left, right)
        assert finding.symbol == "_Z4echo1S"
        assert (finding.old_value, finding.new_value) == expected


def test_apple_call_needs_positive_evidence_of_direct_transport() -> None:
    assert not diff_value_passing(_snapshot(None), _snapshot(False))
    assert not diff_value_passing(_snapshot(True, None), _snapshot(False, None))
    assert not diff_value_passing(_snapshot(True, 192), _snapshot(False, 192))
    assert not diff_value_passing(_snapshot(True), _snapshot(True))


def test_private_absence_requires_complete_macho_exports() -> None:
    snap = _snapshot(True)
    names = {"_Z4echo1S", "_ZN1S1fEv"}
    assert _unlinkable(snap, names) == {"_ZN1S1fEv"}
    assert snap.macho is not None
    snap.macho.export_read = ExportReadState.PARTIAL
    assert not _unlinkable(snap, names)


def test_clang_private_symbol_matches_export_spelling() -> None:
    method = {
        "kind": "CXXMethodDecl",
        "id": "f",
        "name": "f",
        "mangledName": "__ZN1S1fEv",
    }
    owner = {
        "kind": "CXXRecordDecl",
        "tagUsed": "class",
        "name": "S",
        "completeDefinition": True,
        "inner": [method],
    }
    assert collect_private_access(owner, lambda _: False) == {"_ZN1S1fEv": ()}


def test_decorated_literal_excludes_explicit_asm_labels() -> None:
    node = {"kind": "FunctionDecl", "name": 'operator""_x', "mangledName": "__Zli2_xy"}
    assert literal_operator(node)
    assert not literal_operator({**node, "inner": [{"kind": "AsmLabelAttr"}]})
