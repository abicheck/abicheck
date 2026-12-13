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

"""G23 Phase D2 — ``long double`` ABI-transition detector.

A migration of ``long double`` between representations — ppc64 IBM
double-double ↔ IEEE binary128, or 80-bit x87 ↔ ``__float128`` — keeps the
source signature identical but changes the floating-point format a function
passes and returns. On the platforms where the change also changes the Itanium
mangling (``e`` long double, ``g`` ``__float128``, ``u9__ieee128`` IEEE128), a
symbol is *removed* under its old encoding and *added* under the new one, which
a plain symbol diff reports as an unrelated remove+add.

This detector re-pairs such removed↔added symbols by their **demangled** type
spelling: two symbols that demangle to the same function except that a
long-double-family parameter/return type was swapped for another
long-double-family type are one ``long_double_abi_changed`` finding, not a
removal and an addition. Comparing demangled type *spellings* (``long double``,
``__float128``, ``__ieee128``, …) avoids the ambiguity of the bare ``e``/``g``
type codes, which also occur inside ordinary length-prefixed identifiers.

The same-mangling case (``-mlong-double-64``/``-mabi=ibmlongdouble`` keeps the
``e`` encoding while changing the width) leaves no removed/added pair. When
DWARF is present on both sides this detector picks it up from the ``long
double`` base-type byte size (L1): a persisting exported symbol whose demangled
signature mentions ``long double`` is reported when that size differs between
the two snapshots. On SysV AMD64, L2 can also read the width observed by
the header frontend for C-linkage value parameters, returns, exported
objects and fields reachable through public C declarations.

Accepted limitation — ppc64 IBM double-double ↔ IEEE binary128 at EQUAL width:
both representations are 16 bytes, so a return-only function (whose return type
is not mangled, keeping the symbol identical) exhibits *no* observable signal at
L0 or L1 — no removed/added pair, no DWARF base-type size delta, and the base
type is spelled ``long double`` on both sides. Distinguishing the two 16-byte
formats requires the L3 build flag (``-mabi=ibmlongdouble`` vs
``-mabi=ieeelongdouble``); it is out of reach for the artifact/DWARF tiers this
detector operates on. The unequal-width ppc64 modes and the x87↔__float128
transitions (which DO change size or mangling) are covered above.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from .compare.c_value_slots import has_nested_c_value_type
from .compare.call_axis_shadow import abi_of
from .compare.public_surface import reconciled_variable_surfaces
from .compare.template_surface import reconciled_public_function_maps
from .compare.typedef_spelling_keys import (
    TypedefSpellingIndex,
    resolves_to_unqualified_type,
    typedef_spelling_index,
)
from .demangle import demangle, demangle_batch
from .detector_registry import registry
from .diff_helpers import build_type_map, lookup_matched_type, make_change
from .elf_symbol_filter import is_abi_relevant_elf_symbol
from .model import AbiSnapshot, Fact, FactStatus, Function, stdlib_namespaces_excluded
from .model.abi_fundamental import AbiFundamental, FundamentalEncoding, Indirection
from .model.call_interface import SYSV_AMD64
from .model.change import Change
from .model.change_catalog.kinds import ChangeKind
from .model.surface_facts import is_binary_exported, is_header_declared
from .surface_graph import build_surface_graph

# Human spellings of the long-double family, longest-first so a longer spelling
# is normalized before a substring of it. ``long double`` is normalized as a
# whole, so a plain ``double`` parameter is left untouched.
_LD_SPELLINGS: tuple[str, ...] = (
    "__ieee128",
    "__float128",
    "__ibm128",
    "__float80",
    "long double",
)
_LD_SENTINEL = "\x01LD\x01"
_REAL_LONG_DOUBLE = frozenset({"long double"})
_COMPLEX_LONG_DOUBLE = frozenset(
    {"_Complex long double", "long double _Complex", "__complex__ long double"}
)
_COMPLEX_FORMATS = {
    FundamentalEncoding.FLOAT: FundamentalEncoding.COMPLEX_BINARY64,
    FundamentalEncoding.X87_EXTENDED: FundamentalEncoding.COMPLEX_X87,
    FundamentalEncoding.IEEE_BINARY128: FundamentalEncoding.COMPLEX_BINARY128,
}


def _has_ld(dem: str) -> bool:
    return any(s in dem for s in _LD_SPELLINGS)


def _normalize_ld(dem: str) -> str:
    for s in _LD_SPELLINGS:
        dem = dem.replace(s, _LD_SENTINEL)
    return dem


def _exported(
    snap: AbiSnapshot, *, filter_runtime: bool = True, cxx_only: bool = True
) -> set[str]:
    elf = snap.elf
    if elf is None:
        return set()
    # When the inspected DSO *is* the C++ runtime (libstdc++/libc++), its own
    # ``std::…(long double)`` exports are the ABI surface under test, not a
    # transitive dependency leak — so keep them (filter_runtime=False), else a
    # runtime release that flips one of its public std:: symbols from the `e`
    # encoding to `g`/`u9__ieee128` would have both sides filtered out and the
    # long_double_abi_changed break would go unreported.
    #
    # ``cxx_only`` keeps only Itanium ``_Z…`` names (the removed↔added mangling
    # pairing path can only reason about demangled C++ signatures). The
    # same-mangling DWARF-size path passes ``cxx_only=False`` so C / ``extern
    # "C"`` exports (e.g. ``long double f(void)`` → symbol ``f``) are kept and
    # checked against their recorded function types.
    return {
        s.name
        for s in elf.symbols
        if (s.name.startswith("_Z") or not cxx_only)
        and is_abi_relevant_elf_symbol(
            s.name, filter_transitive_runtime_symbols=filter_runtime
        )
    }


def _ld_base_size(snap: AbiSnapshot) -> int | None:
    """DWARF byte size of the ``long double`` base type, or None if unknown."""
    from .compare.debug_layout_view import debug_layout_view

    view = debug_layout_view(snap)
    if not view.present:
        return None
    return view.base_type_sizes.get("long double")


@dataclass(frozen=True, slots=True)
class _FloatFormat:
    encoding: FundamentalEncoding
    size: int


def _direct_slot_format(
    spelling: str,
    fact: Fact[AbiFundamental] | None,
    snapshot: AbiSnapshot,
    aliases: TypedefSpellingIndex,
) -> _FloatFormat | None:
    if fact is None or fact.status is not FactStatus.PRESENT or fact.value is None:
        return None
    abi = fact.value
    if abi.indirection is not Indirection.NONE or abi.lanes:
        return None
    if abi.encoding.is_complex or (
        abi.encoding.is_float
        and resolves_to_unqualified_type(spelling, "long double", snapshot, aliases)
    ):
        return _FloatFormat(abi.encoding, abi.size)
    return None


def _slot_format(
    spelling: str,
    fact: Fact[AbiFundamental] | None,
    snapshot: AbiSnapshot,
    aliases: TypedefSpellingIndex,
) -> _FloatFormat | None:
    if direct := _direct_slot_format(spelling, fact, snapshot, aliases):
        return direct
    toolchain = snapshot.ast_toolchain or {}
    encoding = toolchain.get("sysv_long_double_encoding")
    size = toolchain.get("sysv_long_double_bytes")
    if encoding is None or encoding not in _COMPLEX_FORMATS or size not in {"8", "16"}:
        return None
    real = FundamentalEncoding(encoding)
    if has_nested_c_value_type(
        spelling, snapshot, aliases, _COMPLEX_LONG_DOUBLE, follow_data_pointers=True
    ):
        return _FloatFormat(_COMPLEX_FORMATS[real], 2 * int(size))
    if has_nested_c_value_type(
        spelling, snapshot, aliases, _REAL_LONG_DOUBLE, follow_data_pointers=True
    ):
        return _FloatFormat(real, int(size))
    return None


def _slot_formats(
    function: Function, snapshot: AbiSnapshot, aliases: TypedefSpellingIndex
) -> Iterator[_FloatFormat | None]:
    yield _slot_format(
        function.return_type, function.return_type_abi_fact, snapshot, aliases
    )
    for param in function.params:
        yield _slot_format(param.type, param.type_abi_fact, snapshot, aliases)


def _format_changed(
    previous: _FloatFormat | None, current: _FloatFormat | None
) -> bool:
    return (
        previous is not None
        and current is not None
        and previous.encoding.is_complex == current.encoding.is_complex
        and (
            previous.size != current.size
            or (
                previous.encoding != current.encoding
                and FundamentalEncoding.FLOAT
                not in (previous.encoding, current.encoding)
            )
        )
    )


def _diff_header_objects(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[Change]:
    if abi_of(old) != SYSV_AMD64 or abi_of(new) != SYSV_AMD64:
        return
    if any(
        (snap.ast_toolchain or {}).get("resolved_lang_mode") != "c"
        for snap in (old, new)
    ):
        return
    before, after = reconciled_variable_surfaces(old, new)
    old_aliases, new_aliases = typedef_spelling_index(old), typedef_spelling_index(new)
    roots: list[tuple[str, str]] = []
    for symbol in sorted(before.keys() & after.keys()):
        var, updated = before[symbol], after[symbol]
        if not all(
            is_binary_exported(v) and is_header_declared(v) for v in (var, updated)
        ):
            continue
        roots.append((var.name, updated.name))
        left = _slot_format(var.type, var.type_abi_fact, old, old_aliases)
        right = _slot_format(updated.type, updated.type_abi_fact, new, new_aliases)
        if left is not None and right is not None and _format_changed(left, right):
            yield make_change(
                ChangeKind.VAR_TYPE_CHANGED,
                symbol=symbol,
                name=var.name,
                description=f"Floating-point object format changed: {var.name}",
                old=f"{left.encoding} ({left.size} bytes)",
                new=f"{right.encoding} ({right.size} bytes)",
            )
    old_funcs, new_funcs = reconciled_public_function_maps(old, new)
    exports = _exported(old, cxx_only=False) & _exported(new, cxx_only=False)
    for symbol in sorted(old_funcs.keys() & new_funcs.keys() & exports):
        old_func, new_func = old_funcs[symbol], new_funcs[symbol]
        if old_func.is_extern_c and new_func.is_extern_c:
            roots.append((old_func.name, new_func.name))
    if not roots:
        return
    old_graph, new_graph = build_surface_graph(old), build_surface_graph(new)
    before_reached = set().union(
        *(old_graph.reachable_types(name) for name, _ in roots)
    )
    after_reached = set().union(*(new_graph.reachable_types(name) for _, name in roots))
    before_records = build_type_map(old.declarations.types)
    after_records = build_type_map(new.declarations.types)
    for record in before_records.values():
        if record.name not in before_reached:
            continue
        new_record = lookup_matched_type(before_records, after_records, record)
        if new_record is None or new_record.name not in after_reached:
            continue
        new_fields = {field.name: field for field in new_record.fields if field.name}
        for field in record.fields:
            new_field = new_fields.get(field.name)
            if new_field is None:
                continue
            left = _slot_format(field.type, field.type_abi_fact, old, old_aliases)
            right = _slot_format(
                new_field.type, new_field.type_abi_fact, new, new_aliases
            )
            if left is not None and right is not None and _format_changed(left, right):
                yield make_change(
                    ChangeKind.TYPE_FIELD_TYPE_CHANGED,
                    symbol=record.name,
                    name=record.name,
                    detail=field.name,
                    field_name=field.name,
                    old=f"{left.encoding} ({left.size} bytes)",
                    new=f"{right.encoding} ({right.size} bytes)",
                    qualified_name=record.qualified_name,
                    entity_id=record.entity_id,
                )


def _diff_header_format(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[Change]:
    if abi_of(old) != SYSV_AMD64 or abi_of(new) != SYSV_AMD64:
        return
    old_functions, new_functions = reconciled_public_function_maps(old, new)
    old_aliases = typedef_spelling_index(old)
    new_aliases = typedef_spelling_index(new)
    persisting = _exported(old, cxx_only=False) & _exported(new, cxx_only=False)
    for symbol in sorted(old_functions.keys() & new_functions.keys() & persisting):
        before, after = old_functions[symbol], new_functions[symbol]
        if not (before.is_extern_c and after.is_extern_c):
            continue
        for previous, current in zip(
            _slot_formats(before, old, old_aliases),
            _slot_formats(after, new, new_aliases),
            strict=False,
        ):
            if (
                previous is None
                or current is None
                or not _format_changed(previous, current)
            ):
                continue
            name = (
                "complex long double" if previous.encoding.is_complex else "long double"
            )
            if previous.size != current.size:
                detail = f"public {name} byte size {previous.size} → {current.size}"
            else:
                detail = (
                    f"public {name} format {previous.encoding} → {current.encoding}"
                )
            yield make_change(
                ChangeKind.LONG_DOUBLE_ABI_CHANGED,
                symbol=symbol,
                name=before.name,
                old=symbol,
                new=symbol,
                detail=detail,
            )
            break


def _diff_same_mangling(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Catch a ``long double`` width change that keeps the mangling (L1).

    ``-mlong-double-64`` (and ppc64's IBM↔IEEE toggle at equal width is handled
    by the mangling path) leaves the symbol name identical, so only the DWARF
    ``long double`` byte size reveals the ABI break. Fires once per persisting
    exported symbol (C++ *or* C / ``extern "C"``) whose demangled signature or
    recorded function types mention ``long double``.
    """
    old_size, new_size = _ld_base_size(old), _ld_base_size(new)
    if old_size is None or new_size is None or old_size == new_size:
        return []
    filter_runtime = stdlib_namespaces_excluded(old, new)
    # Include C / extern "C" exports (cxx_only=False): their symbol name (`f`)
    # encodes neither params nor return type, so a `long double` width flip is
    # only visible through the recorded function types below.
    persisting = _exported(
        old, filter_runtime=filter_runtime, cxx_only=False
    ) & _exported(new, filter_runtime=filter_runtime, cxx_only=False)
    detail = f"long double byte size {old_size} → {new_size}"
    # The mangled name is an unreliable signal here: Itanium omits the return
    # type (`long double f()` stays `_Z1fv`) and a C export encodes no types at
    # all. So consult the recorded function types — a `long double` in any
    # parameter OR the return type — as the authoritative signal, which covers
    # C++ return-only breaks and C/extern-"C" exports alike.
    ld_by_mangled = {
        f.mangled
        for f in old.declarations.functions
        if (f.return_type and "long double" in f.return_type)
        or any("long double" in p.type for p in f.params)
    }
    changes: list[Change] = []
    for sym in sorted(persisting):
        dem = demangle(sym)
        param_hit = dem is not None and "long double" in dem
        if not (param_hit or sym in ld_by_mangled):
            continue
        changes.append(
            make_change(
                ChangeKind.LONG_DOUBLE_ABI_CHANGED,
                symbol=sym,
                name=dem or sym,
                old=sym,
                new=sym,
                detail=detail,
            )
        )
    return changes


@registry.detector(
    "long_double",
    requires_support=lambda o, n: (
        o.elf is not None and n.elf is not None,
        "missing ELF metadata on one side",
    ),
)
def _diff_long_double(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Detect long-double ABI transitions via demangled removed↔added pairing (D2)."""
    filter_runtime = stdlib_namespaces_excluded(old, new)
    old_syms = _exported(old, filter_runtime=filter_runtime)
    new_syms = _exported(new, filter_runtime=filter_runtime)
    removed = old_syms - new_syms
    added = new_syms - old_syms
    # The persisting-symbol paths read DWARF and native header facts.
    changes: list[Change] = _diff_same_mangling(old, new)
    reported = {change.symbol for change in changes}
    changes.extend(
        change
        for change in _diff_header_format(old, new)
        if change.symbol not in reported
    )
    changes.extend(_diff_header_objects(old, new))
    if not removed or not added:
        return changes

    # Index added symbols that carry a long-double type by their LD-normalized
    # demangled form, so a removed LD symbol can find its renamed counterpart.
    # One batch for both sides: the loops below demangle every added and
    # removed symbol, and per-name calls fork one `c++filt` each for any name
    # an earlier batch did not warm (all of them, on a Mach-O comparison).
    # (`demangle_batch` itself skips names that are not Itanium-mangled.)
    demangle_batch(sorted((*added, *removed)))
    added_by_key: dict[str, list[str]] = {}
    added_dem: dict[str, str] = {}
    for a in added:
        dem = demangle(a)
        if not dem or not _has_ld(dem):
            continue
        added_dem[a] = dem
        added_by_key.setdefault(_normalize_ld(dem), []).append(a)

    if not added_by_key:
        return changes
    used_added: set[str] = set()
    for r in sorted(removed):
        r_dem = demangle(r)
        if not r_dem or not _has_ld(r_dem):
            continue
        key = _normalize_ld(r_dem)
        candidates = [a for a in added_by_key.get(key, []) if a not in used_added]
        if not candidates:
            continue
        a = min(candidates)
        used_added.add(a)
        a_dem = added_dem[a]
        if a_dem == r_dem:
            continue  # identical demangling → not an LD-token change
        changes.append(
            make_change(
                ChangeKind.LONG_DOUBLE_ABI_CHANGED,
                symbol=r,
                name=r_dem,
                # old_value/new_value carry the mangled symbols so
                # SuppressRenamedPairs collapses the redundant func_removed(r) +
                # func_added(a) into this single finding.
                old=r,
                new=a,
                detail=f"{r_dem} → {a_dem}",
            )
        )
    return changes
