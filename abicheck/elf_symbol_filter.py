# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""ELF ABI-relevance filtering shared by symbol and DWARF paths."""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Any

from .model.elf_facts import SymbolType

# Canonical stdlib/runtime RTTI prefixes (single source of truth in the
# dependency-free name_classification leaf). Imported under the historical local
# name; combined below with _STDLIB_PREFIXES to drop transitive runtime symbols.
from .model.execution_cache import memoized, request_key
from .model.execution_cache_scoped import InstanceMemo
from .model.name_decoration.itanium_template_origin import (
    has_foreign_template_argument,
    names_only_runtime_types,
)
from .name_classification import STDLIB_RTTI_PREFIXES as _STDLIB_RTTI_PREFIXES

# ELF symbol types (STT_*) that represent a callable function surface and a
# data/variable surface respectively. ``STT_NOTYPE`` is deliberately accepted by
# *both*: assembly stubs, IFUNC resolvers and stripped dynamic entries are
# frequently emitted as NOTYPE, so excluding them would drop real ABI. The minor
# over-inclusion (a NOTYPE name counting toward both sets) is harmless for the
# membership / retention checks these sets feed. ``SymbolType`` is a ``str``
# enum, so these string values compare equal to its members.
FUNCTION_SYMBOL_TYPES: frozenset[str] = frozenset({"func", "ifunc", "notype"})
VARIABLE_SYMBOL_TYPES: frozenset[str] = frozenset({"object", "tls", "common", "notype"})

#: Every symbol type the parser can produce, derived from ``SymbolType``
#: itself rather than listed.
#:
#: For the one question that is about a *name* rather than a kind: "did this
#: export exist at all before?" The two sets above are deliberately partial --
#: their union omits ``other``, the bucket an unrecognised ``st_info`` type
#: lands in (``elf_metadata``'s ``_TYPE_MAP.get(type_str, SymbolType.OTHER)``)
#: -- so an ``OTHER -> FUNC`` rename-in-place still read as a brand-new export
#: and was reported as an addition alongside the symbol-type-change finding
#: that already described it (Codex review).
#:
#: Derived, not spelled, because that is the third time this exact question
#: has been answered with a hand-listed subset: first one class, then the
#: union of two, each fixing the instance in front of it. A set built from the
#: enum covers whatever the parser learns to emit next without a fourth round.
ALL_SYMBOL_TYPES: frozenset[str] = frozenset(member.value for member in SymbolType)

# Prefixes that identify GCC/compiler-internal symbols which may leak into
# .dynsym through statically-linked runtime (e.g. libgcc_s, SVML).
_GCC_INTERNAL_PREFIXES = (
    "ix86_",
    "x86_64_",
    "__cpu_model",
    "__cpu_features",
    "__svml_",  # Intel Short Vector Math Library
    "__libm_sse2_",
    "__libm_avx_",
)

# ELF lifecycle entry/exit stubs and linker-defined section boundary symbols are
# emitted by toolchains/linkers rather than by the library's public ABI contract.
# Treat exact names only as non-ABI.
_ELF_LINKER_ARTIFACTS = frozenset(
    {
        "_init",
        "_fini",
        "__bss_start",
        "_edata",
        "_end",
    }
)

# Prefixes that identify transitive C++ standard-library symbols which may
# appear in .dynsym via weak linkage (libstdc++ / libc++).
_STDLIB_PREFIXES = (
    "std::",
    "__gnu_cxx::",
    "__gnu_debug::",
    "__cxxabiv1::",
    "__cxx11::",
    "_ZNSt",  # std:: namespace members (libstdc++)
    "_ZNKSt",  # const std:: methods
    "_ZNVSt",  # volatile std:: methods
    "_ZNRSt",  # ref-qualified std:: methods
    "_ZNKRSt",  # const/ref-qualified std:: methods
    "_ZNVRSt",  # volatile/ref-qualified std:: methods
    "_ZNSt3__1",  # libc++ inline-namespace __1
    "_ZTVN10__cxxabiv",  # vtables for RTTI (typeinfo infrastructure)
    "_ZSt",  # std:: global symbols (e.g. _ZSt4cout)
)


_TRANSITIVE_RUNTIME_PREFIXES: tuple[str, ...] = tuple(_STDLIB_PREFIXES) + tuple(
    _STDLIB_RTTI_PREFIXES
)

# A mangled member of the C++ runtime's *other* namespaces, under any CV/ref
# qualifier: ``_ZN9__gnu_cxx11char_traitsIcE2eqERKcS3_`` is the weak
# ``__gnu_cxx::char_traits<char>::eq`` instantiation every libstdc++ user that
# touches ``std::string`` at -O0 exports, exactly like the ``_ZNSt...`` members
# above. ``_STDLIB_PREFIXES`` named these namespaces only in their demangled
# spelling, so the export table's own (mangled) names slipped through.
_MANGLED_RUNTIME_NAMESPACE = re.compile(
    r"_ZN[rVK]*[RO]?(?:9__gnu_cxx|11__gnu_debug|10__cxxabiv1)"
)

# The replaceable global allocation functions ([new.delete.single],
# [new.delete.array]): plain, sized, aligned and nothrow operator new/new[]/
# delete/delete[], for any std::size_t (``j`` ILP32, ``m`` LP64, ``y`` LLP64).
# The C++ runtime supplies them, so a library's copy is an interposition,
# reported once as ``allocator_replacement_*`` -- not the library's own API.
# The match is exact: a placement or user-declared overload
# (``operator new(std::size_t, Pool&)`` = ``_ZnwmR4Pool``) is the library's.
_GLOBAL_ALLOCATION_FUNCTION = re.compile(
    r"_Zn[wa][jmy](?:St11align_val_t)?(?:RKSt9nothrow_t)?"
    # delete: no form takes both a size and a nothrow_t.
    r"|_Zd[la]Pv(?:[jmy](?:St11align_val_t)?|(?:St11align_val_t)?(?:RKSt9nothrow_t)?)"
)


def is_global_allocation_function(name: str) -> bool:
    """Whether *name* mangles a replaceable global operator new/delete."""
    return _GLOBAL_ALLOCATION_FUNCTION.fullmatch(name) is not None


#: Public read-only view of the linker-reserved names, for tests and callers
#: that enumerate the class rather than probe one name.
ELF_LINKER_RESERVED_SYMBOLS: frozenset[str] = _ELF_LINKER_ARTIFACTS


def is_linker_reserved_symbol(name: str) -> bool:
    """Whether *name* is an ELF symbol the linker/toolchain defines itself.

    ``_init``/``_fini`` and the section-boundary markers
    ``__bss_start``/``_edata``/``_end`` land in ``.dynsym`` depending on the
    linker (gold and Bazel's default link export them, bfd ``ld`` 2.42 does
    not), never because the library's author declared them. The single
    predicate every export-table consumer uses to drop them -- including the
    ones that must *not* apply the wider :func:`is_abi_relevant_elf_symbol`
    filter because they deliberately report leaked runtime symbols.
    """
    return name in _ELF_LINKER_ARTIFACTS


def is_libmvec_vector_symbol(name: str) -> bool:
    """Match a libmvec vector ABI prefix without matching Itanium guard variables."""
    return name.startswith(("_ZGVb", "_ZGVc", "_ZGVd", "_ZGVe", "_ZGVn", "_ZGVs"))


@memoized(maxsize=1 << 18)
def is_abi_relevant_elf_symbol(
    name: str,
    *,
    filter_transitive_runtime_symbols: bool = True,
) -> bool:
    """Return False for ELF symbols that are not the library's own ABI.

    This filter must be shared by both the ELF-only and DWARF-backed snapshot
    paths. Otherwise a weak transitive libstdc++ export can be excluded from
    symbols-only reports yet re-enter as a ``PUBLIC`` DWARF function, producing
    false ``FUNC_REMOVED`` and type-reachability findings.

    Set *filter_transitive_runtime_symbols* to ``False`` when the inspected DSO
    is itself the C++ runtime (``libstdc++`` / ``libc++``): stdlib exports are
    then the library's own ABI surface, not a transitive dependency leak.
    """
    if not name:
        return False

    if is_linker_reserved_symbol(name):
        return False

    # Virtual-override thunks (_ZTh / _ZTv / _ZTc) are compiler-generated vtable
    # artifacts, not independent public-API symbols: their add/remove/offset
    # churn mirrors the owning class's vtable and is owned by the L0
    # thunk/VTT detector (diff_elf_layout, G23-B1). Excluding them here keeps a
    # thunk-offset shift from also surfacing as a spurious func_added/removed/
    # renamed. The detector reads raw elf.symbols, so it still sees them.
    if name.startswith(("_ZTh", "_ZTv", "_ZTc")):
        return False

    if name.startswith(_GCC_INTERNAL_PREFIXES) or is_libmvec_vector_symbol(name):
        return False

    # One tuple-argument ``startswith`` per group: ``str.startswith`` scans a
    # tuple in C, where the earlier per-prefix Python loops cost ~48 calls per
    # symbol (169M calls on a 65k-export libmkl_rt scan).
    if filter_transitive_runtime_symbols:
        if (
            name.startswith(_TRANSITIVE_RUNTIME_PREFIXES)
            or _MANGLED_RUNTIME_NAMESPACE.match(name) is not None
            or is_global_allocation_function(name)
        ):
            return has_foreign_template_argument(name)
        if name.startswith(("_ZN", "_ZZ")) and names_only_runtime_types(name):
            return False

    # Private C symbols with __ as a namespace separator
    # (e.g. H5C__flush_marked_entries, MPI__send). C++ mangled names start
    # with _Z and are handled separately above.
    if not name.startswith("_Z") and "__" in name[2:]:
        return False

    return True


def exported_symbol_names(
    elf: Any,
    symbol_types: Collection[str],
    *,
    abi_relevant_only: bool = False,
    filter_transitive_runtime_symbols: bool = True,
) -> set[str]:
    """Return dynamic-export names of the requested ``symbol_types`` from *elf*.

    *elf* is an :class:`~abicheck.elf_metadata.ElfMetadata` (or ``None``).
    Returns an empty set when no ELF symbol table is present, so callers can use
    ``if not exported`` to fall back to a DWARF-derived view.

    ``getattr(sym.sym_type, "value", sym.sym_type)`` accepts both a ``SymbolType``
    enum member and a raw string (e.g. from a serialized snapshot). When
    *abi_relevant_only* is set, transitive runtime / compiler-internal exports
    are dropped via :func:`is_abi_relevant_elf_symbol`.
    """
    if elf is None or not getattr(elf, "symbols", None):
        return set()
    # Memoised on *elf* (like ``ElfMetadata.symbol_map``): a single compare
    # asks this of the same two tables ~80 times, each a full scan. Keyed on
    # the identity/length of ``symbols`` too, so a replaced list rebuilds.
    # Callers own (and may mutate) the returned set, hence the copy.
    symbols = elf.symbols
    names = _EXPORTED_NAMES_MEMO.get_or_compute(
        elf,
        request_key(
            symbols=id(symbols),
            count=len(symbols),
            symbol_types=frozenset(symbol_types),
            abi_relevant_only=abi_relevant_only,
            filter_transitive_runtime_symbols=filter_transitive_runtime_symbols,
        ),
        lambda: frozenset(
            _exported_symbol_names(
                symbols,
                symbol_types,
                abi_relevant_only,
                filter_transitive_runtime_symbols,
            )
        ),
        pin=symbols,
    )
    return set(names)


_EXPORTED_NAMES_MEMO = InstanceMemo(
    "abicheck.elf_symbol_filter.exported_names", "_exported_symbol_names_memo"
)


def drop_exported_symbol_names_memo(elf: object) -> None:
    """Forget *elf*'s memoised name sets (``compare`` scopes them per call)."""
    _EXPORTED_NAMES_MEMO.drop(elf)


def _exported_symbol_names(
    symbols: Any,
    symbol_types: Collection[str],
    abi_relevant_only: bool,
    filter_transitive_runtime_symbols: bool,
) -> set[str]:
    names: set[str] = set()
    for sym in symbols:
        if not sym.name:
            continue
        sym_type = getattr(sym.sym_type, "value", sym.sym_type)
        if sym_type not in symbol_types:
            continue
        if abi_relevant_only and not is_abi_relevant_elf_symbol(
            sym.name,
            filter_transitive_runtime_symbols=filter_transitive_runtime_symbols,
        ):
            continue
        names.add(sym.name)
    return names
