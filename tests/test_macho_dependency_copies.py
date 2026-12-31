# SPDX-License-Identifier: Apache-2.0
"""A weak library export is distinct from a copy owned by a dependency."""

import pytest

from abicheck.model import AbiSnapshot
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.policy.toolchain_rebuild_drift import COALESCED_COPY_RULE


@pytest.mark.parametrize(
    ("name", "bindings", "partial", "compatible"),
    [
        ("_ZNSt3__111char_traitsIcE6lengthEPKc", [True], False, True),
        ("_ZNSt3__111char_traitsIcE6lengthEPKc", [False], False, False),
        ("_ZNSt3__111char_traitsIcE6lengthEPKc", [False, True], False, False),
        ("_ZNSt3__111char_traitsIcE6lengthEPKc", [True], True, False),
        ("_ZN5mylib6detail6helperEv", [True], False, False),
    ],
)
def test_macho_dependency_copy_keeps_the_finding(
    name: str, bindings: list[bool], partial: bool, compatible: bool
) -> None:
    from abicheck.buildsource.cross_source_checks import run_crosschecks
    from abicheck.checker import compare
    from abicheck.model import Function, ScopeOrigin
    from abicheck.model.export_read import ExportReadState
    from abicheck.model.macho_facts import MachoExport, MachoMetadata

    def snapshot(version: str, flags: list[bool]) -> AbiSnapshot:
        exports = [MachoExport("anchor")]
        exports.extend(MachoExport(name, is_weak=weak) for weak in flags)
        snap = AbiSnapshot(
            library="lib.dylib",
            version=version,
            from_headers=True,
            macho=MachoMetadata(
                cpu_type="ARM64",
                exports=exports,
                export_read=ExportReadState.PARTIAL
                if partial and not flags
                else ExportReadState.COMPLETE,
            ),
        )
        snap.declarations.functions = [
            Function("anchor", "anchor", "int", origin=ScopeOrigin.PUBLIC_HEADER)
        ]
        snap.crosscheck_findings = run_crosschecks(snap).findings
        return snap

    result = compare(snapshot("old", []), snapshot("new", bindings))
    [finding] = [c for c in result.changes if c.kind is ChangeKind.EXPORTED_NOT_PUBLIC]
    assert finding.symbol == name
    assert (finding.modulation_rule == COALESCED_COPY_RULE) == compatible
    assert result.verdict is (
        Verdict.COMPATIBLE if compatible else Verdict.COMPATIBLE_WITH_RISK
    )


def test_libcxx_template_arguments_do_not_own_the_enclosing_method() -> None:
    from abicheck.extract.stdlib_local_origin import is_user_specializable_std_symbol

    # Clang 22, arm64-apple-macos13, std::map<int, std::string>::operator[].
    tree = (
        "_ZNSt3__16__treeINS_12__value_typeIiNS_12basic_stringIcNS_11char_traitsIcE"
        "ENS_9allocatorIcEEEEEENS_19__map_value_compareIiNS_4pairIKiS7_EENS_4lessI"
        "iEEEENS5_ISC_EEE12__find_equalB9nqe220108IiEENSA_IPNS_15__tree_end_nodeIP"
        "NS_16__tree_node_baseIPvEEEERSN_EERKT_"
    )
    assert not is_user_specializable_std_symbol(tree)
    assert is_user_specializable_std_symbol(
        "_ZNSt3__111char_traitsI6MyCharE6lengthEPKS1_"
    )
