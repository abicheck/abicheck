"""SYCL overload-set removal from the mangled name alone.

The Itanium mangled name encodes every parameter type, so a symbols-only
(``{B}``) or DWARF capture establishes a ``sycl::queue&`` first parameter even
where ``Function.params`` is empty or spells the type bare (``queue&``). The
detector read only ``params`` and grouped by ``fn.name``, which a
symbols-only capture sets to the mangled spelling (different per overload), so
withdrawing every ``sycl::queue&`` overload read as plain removals
(edit corpus, ``sycl_queue_overloads_withdrawn`` on binary and DWARF views).

Oracle: each entry point is declared here as text; its mangling is written by
hand from the Itanium grammar, independent of the demangler under test.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.checker_policy import ChangeKind
from abicheck.diff_cpp_patterns import detect_sycl_overload_set_removal
from abicheck.model import AbiSnapshot, Function, Visibility

# (first-parameter spelling, its mangled encoding, is a SYCL queue)
_FIRST = [
    ("sycl::_V1::queue&", "RN4sycl3_V15queueE", True),
    ("sycl::queue&", "RN4sycl5queueE", True),
    ("cl::sycl::queue&", "RN2cl4sycl5queueE", True),
    ("mylib::queue&", "RN5mylib5queueE", False),
]
_ENTRY = ["sq_compute", "sq_train", "sq_infer"]


def _mangle(name: str, params: str) -> str:
    return f"_Z{len(name)}{name}{params}"


def _symbols_only(mangled: str) -> Function:
    # A symbols-only capture: no params, the name is the mangled spelling.
    return Function(
        name=mangled, mangled=mangled, return_type="", visibility=Visibility.ELF_ONLY
    )


def _snap(functions: list[Function]) -> AbiSnapshot:
    return AbiSnapshot(library="libedit.so", version="1", functions=functions)


@pytest.mark.parametrize(("spelling", "encoding", "is_sycl"), _FIRST)
@pytest.mark.parametrize("entries", [1, 2, 3])
def test_withdrawn_queue_overloads_group_by_mangled_signature(
    spelling: str, encoding: str, is_sycl: bool, entries: int
) -> None:
    names = _ENTRY[:entries]
    host = [_mangle(n, "Pfm") for n in names]
    queued = [_mangle(n, f"{encoding}Pfm") for n in names]
    old = _snap([_symbols_only(m) for m in host + queued])
    new = _snap([_symbols_only(m) for m in host])

    findings, suppressed = detect_sycl_overload_set_removal(old, new)

    grouped = is_sycl and entries >= 2  # the detector's floor: two entry points
    assert [f.kind for f in findings] == (
        [ChangeKind.SYCL_OVERLOAD_SET_REMOVED] if grouped else []
    ), spelling
    assert suppressed == (set(queued) if grouped else set())


@pytest.mark.parametrize(
    ("withdrawn", "kept_host"), list(itertools.product([True, False], repeat=2))
)
def test_grouping_needs_the_queue_twins_gone_and_the_host_ones_kept(
    withdrawn: bool, kept_host: bool
) -> None:
    host = [_mangle(n, "Pfm") for n in _ENTRY]
    queued = [_mangle(n, "RN4sycl3_V15queueEPfm") for n in _ENTRY]
    old = _snap([_symbols_only(m) for m in host + queued])
    new = _snap(
        [
            _symbols_only(m)
            for m in (host if kept_host else []) + ([] if withdrawn else queued)
        ]
    )

    findings, _ = detect_sycl_overload_set_removal(old, new)

    assert bool(findings) == (withdrawn and kept_host)


def test_a_queue_in_a_later_position_is_not_a_sycl_overload() -> None:
    host = [_mangle(n, "Pfm") for n in _ENTRY]
    later = [_mangle(n, "PfRN4sycl5queueE") for n in _ENTRY]
    old = _snap([_symbols_only(m) for m in host + later])
    new = _snap([_symbols_only(m) for m in host])

    assert detect_sycl_overload_set_removal(old, new) == ([], set())


@pytest.mark.parametrize(
    "replacement",
    ["St8optionalIN4sycl3_V15queueEE", "St10unique_ptrIN4sycl3_V15queueEE", "i"],
)
def test_a_replaced_queue_parameter_withdraws_no_overload_set(replacement: str) -> None:
    """``run(queue&)`` -> ``run(std::optional<queue>)``: the retyped function is new,
    so no host overload survived and each lost overload keeps its own finding."""
    queued = [_mangle(n, "RN4sycl3_V15queueE") for n in _ENTRY]
    retyped = [_mangle(n, replacement) for n in _ENTRY]
    old = _snap([_symbols_only(m) for m in queued])
    new = _snap([_symbols_only(m) for m in retyped])

    assert detect_sycl_overload_set_removal(old, new) == ([], set())


def test_an_entry_point_of_another_namespace_is_not_a_surviving_overload() -> None:
    """CastXML names ``ns1::compute`` and ``ns2::compute`` both ``compute``."""

    def scoped(space: str, name: str, params: str) -> Function:
        return Function(
            name=name,
            mangled=f"_ZN{len(space)}{space}{len(name)}{name}E{params}",
            return_type="void",
            visibility=Visibility.PUBLIC,
        )

    queued = [scoped("ns1", n, "RN4sycl3_V15queueE") for n in _ENTRY]
    host = [scoped("ns2", n, "Pf") for n in _ENTRY]
    twins = [scoped("ns1", n, "Pf") for n in _ENTRY]

    assert detect_sycl_overload_set_removal(_snap(queued + host), _snap(host)) == (
        [],
        set(),
    )
    findings, grouped = detect_sycl_overload_set_removal(
        _snap(queued + twins), _snap(twins)
    )
    assert [f.kind for f in findings] == [ChangeKind.SYCL_OVERLOAD_SET_REMOVED]
    assert grouped == {f.mangled for f in queued}
