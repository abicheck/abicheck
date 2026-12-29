"""Tests for VECTOR_ABI_CHANGED detection.

Vector-function (SIMD clone) ABI drift: when the vector-ABI compiler flag
selection changes between builds (-mveclibabi= GCC, -fveclib= clang,
-vecabi= Intel-style), the vectorized call variants of functions resolve to a
different ABI. This is a binary break for callers of the vector entry points.

Detection is keyed on the vector-ABI flags carried in DWARF DW_AT_producer, so
these tests exercise both the producer parser and the diff, plus the policy
partition, without needing a compiler.
"""

from __future__ import annotations

import pytest

from abicheck.checker import ChangeKind, compare
from abicheck.checker_policy import BREAKING_KINDS
from abicheck.compare.vector_calling_convention import vector_calling_convention_change
from abicheck.dwarf_advanced import (
    AdvancedDwarfMetadata,
    ToolchainInfo,
    _parse_producer,
)
from abicheck.model import AbiSnapshot, Function, Visibility
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.call_interface import CLANG_VECTOR_TARGET_FLAGS
from abicheck.model.change_catalog.assembled import REGISTRY
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol
from abicheck.model.fact import Fact


def _snap(vector_abi_flags: set[str]) -> AbiSnapshot:
    """Minimal AbiSnapshot whose DWARF carries the given vector-ABI flags."""
    meta = AdvancedDwarfMetadata(
        has_dwarf=True,
        toolchain=ToolchainInfo(
            producer_string="synthetic -O2",
            compiler="GCC",
            vector_abi_flags=set(vector_abi_flags),
        ),
    )
    return AbiSnapshot(
        library="lib.so",
        version="1.0",
        functions=[
            Function(
                name="foo",
                mangled="foo",
                return_type="void",
                visibility=Visibility.PUBLIC,
            ),
        ],
        dwarf_advanced=meta,
    )


@pytest.mark.parametrize(
    ("old_context", "new_context", "explicit", "breaking"),
    (
        (True, True, False, True),
        (False, False, False, True),
        (True, False, False, False),
        (False, True, False, False),
        (True, False, True, True),
        (False, True, True, True),
    ),
)
def test_wide_return_requires_comparable_target_context(
    old_context: bool, new_context: bool, explicit: bool, breaking: bool
) -> None:
    function = Function(
        name="give",
        mangled="give",
        return_type="Wide",
        return_type_abi_fact=Fact.present(
            AbiFundamental(FundamentalEncoding.FLOAT, size=32, align=32, lanes=8)
        ),
        is_extern_c=True,
    )

    def snapshot(width: str, with_context: bool) -> AbiSnapshot:
        target = {
            "target_triple_effective": "x86_64-linux-gnu",
            "clang_sysv_vector_register_bytes": width,
        }
        if explicit:
            target[CLANG_VECTOR_TARGET_FLAGS] = "explicit"
        return AbiSnapshot(
            library="lib.so",
            version=width,
            elf=ElfMetadata(
                elf_class=64, machine="EM_X86_64", symbols=[ElfSymbol(name="give")]
            ),
            language_profile="c",
            ast_toolchain=target,
            ast_producer="clang",
            parsed_with_build_context=with_context,
        )

    change = vector_calling_convention_change(
        "give",
        function,
        function,
        snapshot("16", old_context),
        snapshot("32", new_context),
    )
    if breaking:
        assert change is not None
        assert change.kind is ChangeKind.CALLING_CONVENTION_CHANGED
        assert change.new_value == "256-bit vector registers"
    else:
        assert change is None


class TestParseProducerVectorAbi:
    """_parse_producer must extract vector-ABI flags across compiler families."""

    def test_gcc_mveclibabi(self) -> None:
        info = _parse_producer("GNU C++17 13.3.0 -mavx -mveclibabi=svml -g")
        assert "-mveclibabi=svml" in info.vector_abi_flags

    def test_clang_fveclib(self) -> None:
        info = _parse_producer("clang version 17.0.0 -fveclib=libmvec -O2")
        assert "-fveclib=libmvec" in info.vector_abi_flags

    def test_intel_vecabi(self) -> None:
        info = _parse_producer("Intel(R) oneAPI DPC++ -vecabi=cmdtarget -O3")
        assert "-vecabi=cmdtarget" in info.vector_abi_flags

    def test_no_vector_flag_means_empty(self) -> None:
        info = _parse_producer("GNU C++17 13.3.0 -O2 -g -fPIC")
        assert info.vector_abi_flags == set()

    def test_vector_flag_not_confused_with_abi_flags(self) -> None:
        """Vector-ABI flags go to their own bucket, not abi_flags."""
        info = _parse_producer("GNU C 13.3.0 -fshort-enums -mveclibabi=acml")
        assert "-mveclibabi=acml" in info.vector_abi_flags
        assert "-mveclibabi=acml" not in info.abi_flags
        assert "-fshort-enums" in info.abi_flags


class TestVectorAbiChanged:
    """VECTOR_ABI_CHANGED must fire when the vector-ABI flag set drifts."""

    def test_flag_added_is_detected(self) -> None:
        old = _snap(set())
        new = _snap({"-mveclibabi=svml"})
        kinds = {c.kind for c in compare(old, new).changes}
        assert ChangeKind.VECTOR_ABI_CHANGED in kinds

    def test_flag_removed_is_detected(self) -> None:
        old = _snap({"-mveclibabi=svml"})
        new = _snap(set())
        kinds = {c.kind for c in compare(old, new).changes}
        assert ChangeKind.VECTOR_ABI_CHANGED in kinds

    def test_flag_value_changed_is_detected(self) -> None:
        old = _snap({"-vecabi=legacy"})
        new = _snap({"-vecabi=cmdtarget"})
        kinds = {c.kind for c in compare(old, new).changes}
        assert ChangeKind.VECTOR_ABI_CHANGED in kinds

    def test_identical_flags_no_event(self) -> None:
        old = _snap({"-mveclibabi=svml"})
        new = _snap({"-mveclibabi=svml"})
        kinds = {c.kind for c in compare(old, new).changes}
        assert ChangeKind.VECTOR_ABI_CHANGED not in kinds

    def test_no_flags_either_side_no_event(self) -> None:
        old = _snap(set())
        new = _snap(set())
        kinds = {c.kind for c in compare(old, new).changes}
        assert ChangeKind.VECTOR_ABI_CHANGED not in kinds

    def test_old_new_values_populated(self) -> None:
        old = _snap({"-vecabi=legacy"})
        new = _snap({"-vecabi=cmdtarget"})
        change = next(
            c
            for c in compare(old, new).changes
            if c.kind == ChangeKind.VECTOR_ABI_CHANGED
        )
        assert change.old_value == "-vecabi=legacy"
        assert change.new_value == "-vecabi=cmdtarget"

    @pytest.mark.parametrize(
        ("old_flags", "new_flags", "expected"),
        [
            # Callee-library selection only: the binary's own exports are
            # unchanged, so the flag is a risk (new imports report the rest).
            (set(), {"-mveclibabi=svml"}, "COMPATIBLE_WITH_RISK"),
            ({"-mveclibabi=svml"}, set(), "COMPATIBLE_WITH_RISK"),
            ({"-fveclib=libmvec"}, {"-fveclib=SVML"}, "COMPATIBLE_WITH_RISK"),
            ({"-mveclibabi=acml"}, {"-fveclib=libmvec"}, "COMPATIBLE_WITH_RISK"),
            # Intel -vecabi changes the ABI of the binary's own SIMD clones.
            ({"-vecabi=legacy"}, {"-vecabi=cmdtarget"}, "BREAKING"),
            (set(), {"-vecabi=cmdtarget"}, "BREAKING"),
            # Any -vecabi change in the mix keeps the break.
            (
                {"-mveclibabi=svml", "-vecabi=legacy"},
                {"-mveclibabi=svml", "-vecabi=cmdtarget"},
                "BREAKING",
            ),
            ({"-mveclibabi=svml"}, {"-vecabi=cmdtarget"}, "BREAKING"),
        ],
    )
    def test_verdict_follows_which_flag_family_changed(
        self, old_flags: set[str], new_flags: set[str], expected: str
    ) -> None:
        assert compare(_snap(old_flags), _snap(new_flags)).verdict.value == expected


class TestVectorAbiPartition:
    """The new kind must be registered as BREAKING with a plugin_abi override."""

    def test_in_breaking_kinds(self) -> None:
        assert ChangeKind.VECTOR_ABI_CHANGED in BREAKING_KINDS

    def test_registry_verdict_is_breaking(self) -> None:
        meta = REGISTRY.get("vector_abi_changed")
        assert meta is not None
        assert meta.default_verdict is Verdict.BREAKING

    def test_plugin_abi_downgrades_to_compatible(self) -> None:
        meta = REGISTRY.get("vector_abi_changed")
        assert meta is not None
        assert meta.policy_overrides.get("plugin_abi") is Verdict.COMPATIBLE


class TestVectorAbiSerializationRoundTrip:
    """vector_abi_flags must survive a snapshot JSON round-trip so that
    comparisons run from saved snapshots still report the change."""

    def test_round_trip_preserves_vector_abi_flags(self) -> None:
        from abicheck.serialization import snapshot_from_dict, snapshot_to_dict

        snap = _snap({"-mveclibabi=svml"})
        restored = snapshot_from_dict(snapshot_to_dict(snap))
        assert restored.declarations.debug_advanced.toolchain.vector_abi_flags == {
            "-mveclibabi=svml"
        }

    def test_round_trip_still_detects_change(self) -> None:
        from abicheck.serialization import snapshot_from_dict, snapshot_to_dict

        old = snapshot_from_dict(snapshot_to_dict(_snap(set())))
        new = snapshot_from_dict(snapshot_to_dict(_snap({"-vecabi=cmdtarget"})))
        kinds = {c.kind for c in compare(old, new).changes}
        assert ChangeKind.VECTOR_ABI_CHANGED in kinds
