# Copyright 2026 Nikolay Petrov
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

"""Binary-only (no-DWARF / L0) C++ layout detectors.

The Itanium C++ ABI fixes the on-disk size of two emitted objects for every
polymorphic class, and both sizes encode layout facts that are otherwise only
visible in DWARF debug info:

* **vtable** (``_ZTV<type>``) — laid out as ``[offset-to-top, typeinfo*,
  slot0, slot1, …]`` in the simple single-inheritance case, so its ``st_size``
  grows or shrinks by one pointer per vtable *entry* net added or removed;
  ``slots ≈ size/pointer_size - 2`` for the primary vtable.  Three caveats the
  kind's name (``vtable_slot_count_changed``) does not carry:

  * An entry is not a source-level virtual function.  A virtual destructor
    occupies **two** entries (complete-object ``D1`` and deleting ``D0``), so
    adding one grows ``_ZTV`` by two pointers — verified against GCC on
    x86-64, 24 B to 40 B.  Read the delta as entries, never as a count of
    declarations changed.
  * The symbol covers the whole vtable *group* — vcall/vbase offsets plus a
    secondary table per polymorphic base beyond the primary — so an
    inheritance-shape change alone can resize it with no virtual added or
    removed (``struct D : A`` → ``struct D : virtual A``).  The detected fact
    is "the emitted group changed size", not "the slot count changed".
  * A pure reorder of existing virtuals keeps the size identical, so it is
    invisible here even though it is a hard break.

  Either way L0 never answers *which* slot moved; identity needs L1/L2.

* **typeinfo** (``_ZTI<type>``) — its concrete runtime class encodes the
  inheritance shape:

  =====================  =============================  ==================
  Runtime class          Size (64-bit)                  Meaning
  =====================  =============================  ==================
  ``__class_type_info``  2 words (16 B)                 no base classes
  ``__si_class_type_info`` 3 words (24 B)               exactly one public,
                                                        non-virtual base
  ``__vmi_class_type_info`` ≥ 4 words                   multiple / virtual /
                                                        non-public bases
  =====================  =============================  ==================

This means a *size-changing* virtual-method or base-class change is observable
from ``.dynsym`` symbol sizes **alone** — no debug info, no headers.  That
narrows the blind spot a pure symbol-name dump has: adding a virtual method
need not rename any mangled symbol, yet it does resize the class's ``_ZTV``.
It does not close the blind spot: a base-class change that keeps the same
``type_info`` runtime class and base count leaves ``_ZTI`` the same size.
(That says nothing about ``_ZTV`` — a replacement base with a different
virtual surface keeps ``__si_class_type_info`` while resizing the derived
class's vtable group.)

Scope: this detector only fires when the *same* ``_ZTV`` / ``_ZTI`` symbol is
present on **both** sides with a **different** size.  A vtable/typeinfo object
that only appears or only disappears is a symbol add/remove already reported by
the generic ELF symbol diff (and, for the class as a whole, by the type
add/remove detectors), so handling it here too would double-count.

See ADR-020b's sibling discussion of evidence tiers; these are L0 signals.
"""

from __future__ import annotations

import re
from collections.abc import Collection

from .compare.base_change_layout import grade_base_changes
from .compare.covariant_vbase import check_covariant_result_words
from .compare.final_class_vtable import grade_final_class_appends
from .compare.platform_export_delta import both_export_tables_read
from .compare.secondary_destructor_slots import check_secondary_destructor_slots
from .compare.secondary_method_vcalls import check_secondary_method_vcalls
from .compare.virtual_base_slots import check_virtual_base_slots
from .demangle import demangle
from .detector_registry import registry
from .diff_helpers import make_change
from .model import AbiSnapshot, stdlib_namespaces_excluded
from .model.change import Change
from .model.change_catalog.kinds import ChangeKind
from .model.change_catalog.registry import Verdict
from .model.evidence_status import Confidence
from .name_classification import STDLIB_RTTI_PREFIXES as _RUNTIME_RTTI_PREFIXES


def _type_key(name: str, prefix: str) -> str:
    """Mangled type encoding that identifies the class (``_ZTV4Base`` → ``4Base``)."""
    return name[len(prefix) :]


def _is_runtime(name: str) -> bool:
    return name.startswith(_RUNTIME_RTTI_PREFIXES)


def _is_class_type_rtti(type_key: str) -> bool:
    """True iff the Itanium type encoding names a class / struct / union / enum.

    A class-type RTTI encoding starts with a digit (an unqualified source name,
    e.g. ``6Widget``), ``N`` (a nested-name ``N…E``), or ``S`` (the ``std::``
    substitution / standard abbreviations, e.g. ``St9type_info`` / ``Ss``).

    Fundamental types (``_ZTIi`` int, ``_ZTIc`` char, …) and compound types
    (``_ZTIPc`` char*, ``_ZTIKc`` const char, ``_ZTIRi`` int&, ``_ZTIA…``
    arrays, ``_ZTIF…`` functions, ``_ZTIM…`` pointer-to-member, ``_ZTID…``)
    begin with a builtin letter or a compound operator and carry **no** base
    classes — decoding their ``_ZTI`` size as inheritance shape would be
    nonsense (e.g. reporting that ``int`` gained a base class). Such symbols can
    leak from a statically-linked / re-exported runtime, so guard against them.
    """
    return bool(type_key) and (type_key[0].isdigit() or type_key[0] in ("N", "S"))


def _class_name(mangled: str) -> str:
    """Human-readable class name for a vtable/typeinfo symbol, best-effort."""
    dem = demangle(mangled)
    if dem:
        # "vtable for Foo" / "typeinfo for Foo" → "Foo"
        for marker in (" for ",):
            if marker in dem:
                return dem.split(marker, 1)[1]
        return dem
    return mangled


def _layout_family(snap: AbiSnapshot) -> str | None:
    """The binary format whose symbol metadata this snapshot carries."""
    if snap.elf is not None:
        return "elf"
    if snap.macho is not None:
        return "macho"
    return None


def _symbol_entries(snap: AbiSnapshot) -> list[tuple[str, int | None]]:
    """``(name, size)`` for every symbol the layout detectors read.

    ELF: every ``.dynsym`` entry with its ``st_size``. Mach-O: every export,
    sized only where :mod:`abicheck.extract.macho_object_sizes` derived a size
    (``None`` otherwise, which the callers treat as "no size fact").
    """
    if snap.elf is not None:
        return [(sym.name, sym.size) for sym in snap.elf.symbols]
    if snap.macho is not None:
        return [(exp.name, exp.size) for exp in snap.macho.exports]
    return []


def _defined_names(snap: AbiSnapshot) -> Collection[str]:
    """Names the binary defines and exports, for "method symbol still present"."""
    if snap.elf is not None:
        return snap.elf.symbol_aliases
    if snap.macho is not None:
        return snap.macho.export_map
    return ()


def _pointer_size(snap: AbiSnapshot) -> int | None:
    """Pointer width of the snapshot's slice, or ``None`` when unknown."""
    if snap.elf is not None:
        return snap.elf.pointer_size or None
    if snap.macho is not None:
        return _MACHO_POINTER_SIZE_4 if _macho_is_ilp32(snap.macho.cpu_type) else 8
    return None


#: Mach-O slices whose pointers are 4 bytes. macholib names i386, ARM and
#: PowerPC. ARM64_32 (ILP32) is absent from macholib's table, so it reads back
#: as the hex cpu type ``0x200000c``.
_MACHO_POINTER_SIZE_4 = 4
_MACHO_ILP32_CPU = frozenset({"i386", "ARM", "PowerPC", "0x200000c"})


def _macho_is_ilp32(cpu_type: str) -> bool:
    return cpu_type in _MACHO_ILP32_CPU


def _sized_rtti(
    snap: AbiSnapshot,
    prefix: str,
    *,
    skip_runtime: bool,
) -> dict[str, int]:
    """Map ``type_key → size`` for every ``prefix`` symbol with a size.

    ``skip_runtime`` mirrors :func:`abicheck.model.stdlib_namespaces_excluded`:
    when comparing the C++ runtime *itself* (libstdc++ / libc++) it is False, so
    the runtime's own ``_ZTVSt*`` / ``_ZTISt*`` vtables and typeinfo stay in the
    surface and their size changes are reported; otherwise those symbols are
    transitive runtime noise leaked into an ordinary library and are skipped.
    """
    out: dict[str, int] = {}
    for name, size in _symbol_entries(snap):
        if not name.startswith(prefix):
            continue
        if skip_runtime and _is_runtime(name):
            continue
        if size is None or size <= 0:
            continue
        key = _type_key(name, prefix)
        # Only decode RTTI that actually names a class/struct/union/enum.
        # Fundamental (_ZTIi) and pointer/compound (_ZTIPc, _ZTIKc …) typeinfo
        # carry no inheritance and would otherwise be misread as class layout.
        if not _is_class_type_rtti(key):
            continue
        # First definition wins (weak vtables can appear once); ignore dupes.
        out.setdefault(key, size)
    return out


def _pointer_words_delta(old_size: int, new_size: int, pointer_size: int) -> int | None:
    """Signed change in pointer-sized words, or ``None`` if not a clean multiple.

    This is the only count L0 can state without inventing structure.  An
    *absolute* entry count cannot be derived from the symbol size: the earlier
    ``size/ptr - 2`` form subtracted exactly one table's ``[offset-to-top,
    typeinfo]`` header, but a group carrying secondary tables has one such
    header per table (plus any vcall/vbase offsets), so the subtraction is
    right only for the single-table case and silently wrong elsewhere.  An
    80-byte LP64 group holds 10 pointer-sized components, not 8, and how many
    of those are dispatch slots depends on structure the symbol size does not
    carry.

    The *difference* between two sizes needs none of that: it is exact
    whenever both sides share a pointer width, which is what makes it safe to
    report.  Identity — which slot or base moved — still needs L1/L2.
    """
    if pointer_size <= 0:
        pointer_size = 8
    delta = new_size - old_size
    if delta % pointer_size:
        return None
    return delta // pointer_size


def _inheritance_shape(size_bytes: int, pointer_size: int) -> str:
    """Describe the inheritance shape implied by a typeinfo object's size."""
    if pointer_size <= 0:
        pointer_size = 8
    if size_bytes == 2 * pointer_size:
        return "no base class (__class_type_info)"
    if size_bytes == 3 * pointer_size:
        return "single base class (__si_class_type_info)"
    # VMI adds two 32-bit fields, followed by a pointer and ptrdiff_t per base.
    payload = size_bytes - (2 * pointer_size + 8)
    if payload <= 0 or payload % (2 * pointer_size):
        return f"unknown inheritance shape ({size_bytes} bytes)"
    count = payload // (2 * pointer_size)
    noun = "base class" if count == 1 else "base classes"
    return f"{count} {noun} (__vmi_class_type_info)"


# ── G23 Phase B1 — Itanium thunk / VTT surface (L0) ──────────────────────────
# Virtual-override thunks encode a `this`-pointer adjustment in their mangled
# name: `_ZThn<off>_<base>` (non-virtual), `_ZTv<o1>_<o2>_<base>` (virtual),
# `_ZTc<call-off><call-off>_<base>` (covariant, whose two call-offsets each carry
# their own `h`/`v` adjustment-kind letter, e.g. `_ZTch0_h8_N1D5cloneEv`). The
# base is the target method's mangled encoding, stable across versions; the
# offset can identify a fixed adjustment or a vtable lookup. The three kinds carry
# a different NUMBER of `_`-separated offset components, so a single non-greedy
# split cannot find the base boundary reliably — a virtual thunk's second offset
# starts with a digit (`_ZTv0_12_N…`) and would be mistaken for the base. Each
# kind is therefore parsed with its own call-offset grammar (Itanium §5.1.4.2):
#   h  non-virtual : h <nv-offset> _                      → one component
#   v  virtual     : v <offset> _ <virtual-offset> _      → two components
#   c  covariant   : c <call-offset> <call-offset> _base  → two h/v call-offsets
# `_ZTV`/`_ZTI`/`_ZTS`/`_ZTT`/`_ZTC` start with an uppercase letter, so the
# lowercase `[hvc]` marker never collides with them.
_THUNK_H_RE = re.compile(r"^_ZTh(?P<offset>n?\d+)_(?P<base>.+)$")
_THUNK_V_RE = re.compile(r"^_ZTv(?P<offset>n?\d+_n?\d+)_(?P<base>.+)$")
# One covariant call-offset: `h<nv-offset>_` or `v<offset>_<virtual-offset>_`.
_THUNK_C_CALL = r"(?:hn?\d+_|vn?\d+_n?\d+_)"
_THUNK_C_RE = re.compile(
    rf"^_ZTc(?P<offset>{_THUNK_C_CALL}{_THUNK_C_CALL})(?P<base>.+)$"
)


def _parse_thunk(name: str) -> tuple[str, str] | None:
    """Split a thunk symbol into ``(base_encoding, offset_signature)`` or None.

    ``base_encoding`` identifies the target method (stable across versions);
    ``offset_signature`` holds the encoded fixed adjustment or lookup offsets.
    Each kind is matched with its own grammar so the base is extracted correctly
    even when an offset component (or the base) starts with a digit.
    """
    if name.startswith("_ZTh"):
        m = _THUNK_H_RE.match(name)
        return (m.group("base"), f"h:{m.group('offset')}") if m else None
    if name.startswith("_ZTv"):
        m = _THUNK_V_RE.match(name)
        return (m.group("base"), f"v:{m.group('offset')}") if m else None
    if name.startswith("_ZTc"):
        m = _THUNK_C_RE.match(name)
        if m is None:
            return None
        # Drop the trailing `_` between the last call-offset and the base.
        return m.group("base"), f"c:{m.group('offset').rstrip('_')}"
    return None


def _base_is_runtime(base: str) -> bool:
    """True if a thunk's target method belongs to the std:: runtime."""
    # A std:: member nests as `NSt…`/`NKSt…`, or appears via the `St`/`Ss`/`Si`/
    # `So` substitution abbreviations for std:: names.
    return base.startswith(("NSt", "NKSt", "St", "Ss", "Si", "So"))


def _thunks_by_base(snap: AbiSnapshot, *, skip_runtime: bool) -> dict[str, set[str]]:
    """Map ``base_encoding → {offset_signatures}`` for every thunk symbol."""
    out: dict[str, set[str]] = {}
    for name, _size in _symbol_entries(snap):
        parsed = _parse_thunk(name)
        if parsed is None:
            continue
        base, off_sig = parsed
        if skip_runtime and _base_is_runtime(base):
            continue
        out.setdefault(base, set()).add(off_sig)
    return out


def _method_name(base: str) -> str:
    """Human-readable name for a thunk's target method (``_Z`` + base)."""
    return _class_name("_Z" + base) if not base.startswith("_Z") else _class_name(base)


def _diff_thunks(
    old: AbiSnapshot, new: AbiSnapshot, *, skip_runtime: bool
) -> list[Change]:
    """Detect thunk offset / set drift (B1)."""
    old_t = _thunks_by_base(old, skip_runtime=skip_runtime)
    new_t = _thunks_by_base(new, skip_runtime=skip_runtime)
    old_syms = _defined_names(old)
    new_syms = _defined_names(new)
    changes: list[Change] = []

    # A virtual call-offset encodes a lookup displacement, so reordering
    # slots can change the thunk symbol even with identical subobject layout.
    for base in sorted(old_t.keys() & new_t.keys()):
        o_offs, n_offs = old_t[base], new_t[base]
        if o_offs == n_offs:
            continue
        old_offsets, new_offsets = ", ".join(sorted(o_offs)), ", ".join(sorted(n_offs))
        name = _method_name(base)
        virtual = any(
            kind == "v" or (kind == "c" and "v" in signature)
            for kind, _, signature in (
                offset.partition(":") for offset in o_offs ^ n_offs
            )
        )
        description = (
            f"Virtual thunk adjustment encoding changed for {name}: "
            f"{old_offsets} → {new_offsets}. The encoding includes a vtable lookup displacement."
            if virtual
            else None
        )
        changes.append(
            make_change(
                ChangeKind.VTABLE_THUNK_OFFSET_CHANGED,
                # Report the target method's own mangled symbol (`_Z`+base) — a
                # real, stable identifier — rather than fabricating a `_ZTh…`
                # non-virtual-thunk name that misstates the kind for a v/c thunk
                # (the true kind lives in the offset signatures below).
                symbol="_Z" + base,
                name=name,
                old=old_offsets,
                new=new_offsets,
                description=description,
                confidence=Confidence.MEDIUM,
            )
        )

    # Set change: a method whose *plain* symbol persists across versions gained
    # or lost its exported thunk family. Requiring the plain method symbol on
    # both sides avoids double-counting when the method itself changes.
    for base in sorted(old_t.keys() ^ new_t.keys()):
        plain = "_Z" + base
        if plain not in old_syms or plain not in new_syms:
            continue
        gained = base in new_t
        changes.append(
            make_change(
                ChangeKind.VTABLE_THUNK_SET_CHANGED,
                symbol=plain,
                name=_method_name(base),
                detail="exported thunk added" if gained else "exported thunk removed",
                old="(none)" if gained else ", ".join(sorted(old_t[base])),
                new=", ".join(sorted(new_t[base])) if gained else "(none)",
                confidence=Confidence.MEDIUM,
            )
        )

    # Some providers export only the adjustment entry point. Losing its
    # entire family then has no plain method removal or offset drift to report.
    standalone = {
        base for base in old_t.keys() - new_t.keys() if "_Z" + base not in old_syms
    }
    if standalone and old.elf is not None and both_export_tables_read(old, new, "elf"):
        for name in sorted(old_syms):
            parsed = _parse_thunk(name)
            if parsed and parsed[0] in standalone:
                export = old.elf.unambiguous_symbol(name)
                changes.append(
                    make_change(
                        ChangeKind.FUNC_REMOVED_ELF_ONLY,
                        symbol=name,
                        description=f"exported adjustment thunk removed: {name}",
                        old=name,
                        symbol_binding=export.binding.value
                        if export is not None
                        else None,
                    )
                )
    return changes


def _layout_support(old: AbiSnapshot, new: AbiSnapshot) -> tuple[bool, str]:
    """Both sides must carry the same format's symbol metadata.

    Mixing ELF and Mach-O would compare st_size with a derived size, so a
    cross-format pair is unsupported rather than matched. A Mach-O side whose
    size derivation never ran (``sizes_derived`` is not True) is unsupported
    too: its missing sizes mean "not derived", and reporting them as a clean
    layout check would be a zero-finding result the detector never earned.
    """
    family = _layout_family(old)
    if family is None or family != _layout_family(new):
        return False, "missing ELF or Mach-O symbol metadata on one side"
    if family == "macho":
        for side in (old, new):
            assert side.macho is not None  # guaranteed by _layout_family
            if side.macho.sizes_derived is not True:
                return False, (
                    "Mach-O layout sizes were not derived for this snapshot "
                    "(written before size derivation, or derivation did not run)"
                )
    return True, ""


def _span_uncorroborated(old: AbiSnapshot, new: AbiSnapshot, sym: str) -> bool:
    """True when a Mach-O derived size cannot be compared across the two sides.

    A derived span is the distance to the label that closes it. When the two
    sides name different closers (a local was stripped, or another label was
    inserted between object and closer), the two spans measure different
    things, so comparing them would report a change no object made. ELF sizes
    are exact and never uncorroborated.
    """
    if old.macho is None or new.macho is None:
        return False
    o = old.macho.export_map.get(sym)
    n = new.macho.export_map.get(sym)
    if o is None or n is None:
        return True
    return o.size_bound_by is None or o.size_bound_by != n.size_bound_by


def _base_access_only_widened(old: AbiSnapshot, new: AbiSnapshot, key: str) -> bool:
    """Whether the type descriptors of *key* differ in one respect: a base that
    was not public is public now, at the offset it had.

    One public base takes the short descriptor and one private base the long
    one, so the size changes with the access. Old casts to a public base still
    match, and a cast that found nothing before may find the base. The offset
    has to be known: a base without virtual functions that gains one moves to
    offset 0 and may leave the vtable's size as it was.
    """
    if old.elf is None or new.elf is None:
        return False
    before, after = (
        (side.elf.rtti_access or {}).get("_ZTI" + key)
        for side in (old, new)
        if side.elf
    )
    if not before or not after or before.keys() != after.keys() or before == after:
        return False
    placed = [
        (side.elf.rtti_base_offsets or {}).get("_ZTI" + key, {})
        for side in (old, new)
        if side.elf
    ]
    if placed[0] != placed[1] or placed[0].keys() != before.keys():
        return False
    sizes = [
        {s.name: s.size for s in side.elf.symbols if s.name[4:] == key}
        for side in (old, new)
        if side.elf
    ]
    return (
        all(after[base] or not public for base, public in before.items())
        and sizes[0].get("_ZTV" + key) == sizes[1].get("_ZTV" + key)
        and all("_ZTT" + key not in found for found in sizes)
    )


def _diff_rtti_inheritance(
    old: AbiSnapshot, new: AbiSnapshot, pointer_size: int, skip_runtime: bool
) -> list[Change]:
    changes: list[Change] = []
    old_ti = _sized_rtti(old, "_ZTI", skip_runtime=skip_runtime)
    new_ti = _sized_rtti(new, "_ZTI", skip_runtime=skip_runtime)
    for key in sorted(old_ti.keys() & new_ti.keys()):
        o_size, n_size = old_ti[key], new_ti[key]
        sym = "_ZTI" + key
        if old.elf and new.elf:
            before = (old.elf.rtti_access or {}).get(sym, {})
            after = (new.elf.rtti_access or {}).get(sym, {})
            for base in sorted(before.keys() & after.keys()):
                if before[base] and not after[base]:
                    changes.append(
                        make_change(
                            ChangeKind.RTTI_INHERITANCE_CHANGED,
                            symbol=sym,
                            name=_class_name(sym),
                            description=f"RTTI for {_class_name(sym)} marks its direct base {_class_name(base)} nonpublic. Existing cross-casts and base exception handlers can stop matching.",
                            old="public",
                            new="nonpublic",
                            confidence=Confidence.HIGH,
                        )
                    )
        if o_size == n_size or _span_uncorroborated(old, new, "_ZTI" + key):
            continue
        sym = "_ZTI" + key
        cls = _class_name(sym)
        o_shape = _inheritance_shape(o_size, pointer_size)
        n_shape = _inheritance_shape(n_size, pointer_size)
        widened = _base_access_only_widened(old, new, key)
        changes.append(
            make_change(
                ChangeKind.RTTI_INHERITANCE_CHANGED,
                symbol=sym,
                name=cls,
                detail=f"{o_shape} → {n_shape}"
                + (", the same bases with wider access" if widened else ""),
                old=str(o_size),
                new=str(n_size),
                effective_verdict=Verdict.COMPATIBLE if widened else None,
                modulation_rule="rtti-base-access-widened" if widened else None,
                modulation_reason=(
                    "the descriptor names the same bases at the same offsets, "
                    "and each public one is still public"
                )
                if widened
                else None,
                # Inheritance shape inferred from _ZTI symbol size alone.
                confidence=Confidence.MEDIUM,
            )
        )
    return changes


@registry.detector("elf_layout", requires_support=_layout_support)
def _diff_elf_layout(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Binary-only vtable / RTTI layout change detector (no DWARF needed).

    Runs on ELF ``st_size`` and on the Mach-O sizes derived in
    :mod:`abicheck.extract.macho_object_sizes`; both are symbol-table facts.
    """
    pointer_size = _pointer_size(new) or _pointer_size(old) or 8

    # When either side IS the C++ runtime (libstdc++/libc++), its own std:: RTTI
    # is the surface under test — keep it. Otherwise std:: RTTI is leaked
    # dependency noise and is filtered. Single source of truth shared with the
    # type detectors (model.stdlib_namespaces_excluded).
    skip_runtime = stdlib_namespaces_excluded(old, new)

    changes: list[Change] = []

    # ── Vtable slot count (_ZTV) ─────────────────────────────────────────────
    old_vt = _sized_rtti(old, "_ZTV", skip_runtime=skip_runtime)
    new_vt = _sized_rtti(new, "_ZTV", skip_runtime=skip_runtime)
    if (
        old.elf is not None
        and new.elf is not None
        and both_export_tables_read(old, new, "elf")
    ):
        same_size = {
            "_ZTV" + key for key, size in old_vt.items() if new_vt.get(key) == size
        }
        changes.extend(check_secondary_destructor_slots(old.elf, new.elf, same_size))
        changes.extend(check_secondary_method_vcalls(old.elf, new.elf, same_size))
        changes.extend(check_covariant_result_words(old, new, same_size))
        changes.extend(
            check_virtual_base_slots(
                old.elf, new.elf, same_size, class_name=_class_name
            )
        )
    for key in sorted(old_vt.keys() & new_vt.keys()):
        o_size, n_size = old_vt[key], new_vt[key]
        if o_size == n_size or _span_uncorroborated(old, new, "_ZTV" + key):
            continue
        sym = "_ZTV" + key
        cls = _class_name(sym)
        words = _pointer_words_delta(o_size, n_size, pointer_size)
        detail = (
            f"{words:+d} pointer-sized word{'' if abs(words) == 1 else 's'}"
            if words is not None
            else f"{n_size - o_size:+d} bytes"
        )
        changes.append(
            make_change(
                ChangeKind.VTABLE_SLOT_COUNT_CHANGED,
                symbol=sym,
                name=cls,
                qualified_name=cls,
                review_evidence={
                    # One label for both formats: report/review_groups.py keys on it.
                    "kind": "elf_vtable_group_size",
                    "old_bytes": o_size,
                    "new_bytes": n_size,
                },
                detail=detail,
                old=str(o_size),
                new=str(n_size),
                # Derived from symbol size alone (no DWARF/headers): the slot
                # count is inferred, not authoritative, so label it MEDIUM.
                confidence=Confidence.MEDIUM,
            )
        )

    changes.extend(_diff_rtti_inheritance(old, new, pointer_size, skip_runtime))

    # ── VTT slot count (_ZTT) ────────────────────────────────────────────────
    # The virtual-table-table's size encodes the number of construction
    # sub-vtables; a change means the virtual-inheritance shape changed (B1).
    old_vtt = _sized_rtti(old, "_ZTT", skip_runtime=skip_runtime)
    new_vtt = _sized_rtti(new, "_ZTT", skip_runtime=skip_runtime)
    for key in sorted(old_vtt.keys() & new_vtt.keys()):
        o_size, n_size = old_vtt[key], new_vtt[key]
        if o_size == n_size or _span_uncorroborated(old, new, "_ZTT" + key):
            continue
        sym = "_ZTT" + key
        changes.append(
            make_change(
                ChangeKind.VTT_SLOT_COUNT_CHANGED,
                symbol=sym,
                name=_class_name(sym),
                detail=f"~{o_size // pointer_size} → ~{n_size // pointer_size} sub-vtables",
                old=str(o_size),
                new=str(n_size),
                confidence=Confidence.MEDIUM,
            )
        )

    # ── Thunk offset / set drift (_ZTh / _ZTv / _ZTc) ────────────────────────
    changes.extend(_diff_thunks(old, new, skip_runtime=skip_runtime))

    return grade_final_class_appends(grade_base_changes(changes, old, new), old, new)
