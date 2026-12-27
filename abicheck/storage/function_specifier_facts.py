# SPDX-License-Identifier: Apache-2.0
"""Optional ``declarations`` facts for the ``noexcept`` and ``final`` specifiers."""

from __future__ import annotations

from typing import Any

from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = ["FINAL_MEMBER_FUNCTIONS", "NOEXCEPT_UNOBSERVED"]


def _str_list(value: Any) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise TypeError("expected a list of str")
    return sorted(set(value))


#: The functions whose ``noexcept`` exception specification the producer did
#: not observe (``Function.is_noexcept_fact`` ``NOT_COLLECTED``, extractor
#: generation 46): a castxml run whose clang join could not read a header that
#: spells one. Their mangled names, written on the ``declarations`` section
#: when there is at least one. Absent, every stored ``is_noexcept`` was
#: observed. An older reader that ignores it reads those functions as not
#: ``noexcept`` -- what a castxml snapshot always stored -- so it is optional.
NOEXCEPT_UNOBSERVED: ExtensionFact[list[str]] = ExtensionFact(
    name="abicheck.noexcept_unobserved",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="every stored noexcept specification was observed",
    owner="ADR-062",
    encode=_str_list,
    decode=_str_list,
)


def _final_member_functions(value: Any) -> dict[str, list[str]]:
    """``{"final": [...], "unobserved": [...]}``: mangled names of
    member functions declared ``final``, and of virtual ones whose specifier
    was not read."""
    if not isinstance(value, dict) or set(value) != {"final", "unobserved"}:
        raise TypeError("expected a {'final', 'unobserved'} map")
    return {k: _str_list(value[k]) for k in ("final", "unobserved")}


#: The ``final`` virt-specifier of virtual member functions
#: (``Function.is_final``). Written on the ``declarations`` section when a
#: header backend read it for some virtual function: the ``final`` list is
#: True, ``unobserved`` is not known, every other virtual function is False.
#: Absent, no virtual function's specifier is known -- what an older reader
#: concludes too, so it is optional.
FINAL_MEMBER_FUNCTIONS: ExtensionFact[dict[str, list[str]]] = ExtensionFact(
    name="abicheck.final_member_functions",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="no virtual member function's final specifier is known",
    owner="ADR-062",
    encode=_final_member_functions,
    decode=_final_member_functions,
)
