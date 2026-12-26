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

"""Does an old caller still call the new function correctly? (ADR-094 D8)

:func:`assess_call_interface` answers ADR-094's ``call`` axis for one
function whose signature changed, on the x86-64 System V convention
(:mod:`abicheck.model.call_interface`):

* ``PRESERVED`` -- every argument the new function reads is in the register
  the old caller wrote it to, in the same representation; no parameter was
  inserted; a hidden sret pointer neither appeared nor disappeared; and the
  old caller reads nothing (``void``) or reads the result where, and in the
  form, the new function leaves it.
* ``BROKEN`` -- the model says some argument or the result is not intact.
* ``UNKNOWN`` -- the signature is outside the modelled domain: another ABI, a
  variadic or unprototyped function, a slot without a modelled
  representation, more arguments than registers, or parameters that cannot
  be matched by name or, when a name is missing, by position.

Old and new parameters correspond by name, which is how a parameter keeps its
identity across an edit (the fragments' ``p0, p1, …`` and ``ins``). A new
parameter whose name the old function did not have is an insertion: it is
read from a register the old caller never set, so the call is ``BROKEN``. A
rename is indistinguishable from an insertion plus a removal; it is reported
as one, which only ever errs towards ``BROKEN``.

A non-static member function's implicit ``this`` is the leading slot
``this`` (:class:`ImplicitThis`): on Itanium x86-64 it is passed exactly as a
first declared pointer argument, after any hidden sret pointer, so the proved
``locAt``/``argLoc`` placement covers it unchanged (``formal/MEMBER_FRAGMENT.md``,
confirmed by execution). Whether a function is such a member is read from
``Function.member_kind_fact``; without it the axis is ``UNKNOWN``.

The answer is checked case by case against the proved model on every case of
the E13 and E14 fragments (``tests/test_call_interface_fragments.py``). A
result is intact when every piece the old caller reads is left in the same
register bits as the same kind of value (``ret_image``), and a result in
caller memory did not grow; for struct returns that is proved equal to the
member-read oracle (``formal/lean/AbiLean/StructRetFragment.lean``) and
checked against execution on every case of
``formal/experiments/struct_ret_fragment.py``
(``tests/test_formal_struct_ret_fragment.py``). Struct *parameters* are
not modelled: a by-value record parameter has no :class:`Rep`, so the axis is
``UNKNOWN``. This module decides no verdict; ADR-094 D9's shadow comparison and switch do.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from ..model.availability import FactStatus
from ..model.call_interface import (
    MAX_INTEGER_ARGS,
    MAX_SSE_ARGS,
    SYSV_AMD64,
    ArgClass,
    ArgSlot,
    Member,
    Rep,
    RetShape,
    arg_locations,
    ret_image,
    ret_location,
    ret_shape_of,
    returns_scalar_register,
    slot_rep,
)
from ..model.cc_attributes import is_cc_attribute
from ..model.declarations import Function
from ..model.member_kind import MemberKind
from ..model.owner_recovery import is_mangled_identity
from ..model.snapshot import AbiSnapshot
from ..model.sysv_aggregate import StructReturn

__all__ = [
    "AxisStatus",
    "CallAxis",
    "CallSignature",
    "ImplicitThis",
    "assess_call_interface",
    "call_signature_of",
    "linkage_evidence_reliable",
]


class AxisStatus(StrEnum):
    """An ADR-094 axis value (D2). ``NOT_APPLICABLE`` is not produced here."""

    PRESERVED = "preserved"
    BROKEN = "broken"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class CallAxis:
    """The ``call`` axis for one function, with the reason that decided it."""

    status: AxisStatus
    reason: str


class ImplicitThis(StrEnum):
    """Whether a call passes an implicit ``this`` that ``params`` does not list.

    ``PRESENT`` for a non-static member function: on x86-64 SysV (Itanium C++
    ABI) ``this`` is an object pointer passed exactly like a first declared
    pointer argument -- the first INTEGER register, or the second after a
    hidden sret pointer (``formal/MEMBER_FRAGMENT.md``). ``ABSENT`` for a free
    or static member function. ``UNKNOWN`` when the evidence cannot say.
    """

    ABSENT = "absent"
    PRESENT = "present"
    UNKNOWN = "unknown"


#: The name the implicit ``this`` takes among the slots. A C++ keyword, so no
#: declared parameter can carry it; a function that gains or loses ``this``
#: therefore gains or loses a parameter.
THIS_SLOT = "this"


@dataclass(frozen=True, slots=True)
class CallSignature:
    """A signature reduced to what the convention sees.

    ``params`` is ``None`` when any parameter is outside the modelled domain,
    ``ret`` is ``None`` when the return is, and ``variadic`` is ``None`` when
    it is unknown whether the function takes ``...``. ``convention`` is ``""``
    for the platform default, a calling-convention attribute (``ms_abi``) when
    one is declared, and ``None`` when attributes were not captured.
    ``implicit_this`` says whether the call passes an implicit ``this``;
    when it is ``PRESENT``, ``params`` starts with the ``this`` slot.
    ``unknown_reason`` says why it is ``UNKNOWN``. ``ret_members`` and
    ``ret_size`` (bits) are a struct return's flattened member layout and
    size, ``None`` when unknown (:mod:`abicheck.model.sysv_aggregate`).
    """

    params: tuple[ArgSlot, ...] | None
    ret: RetShape | None
    variadic: bool | None
    convention: str | None = ""
    implicit_this: ImplicitThis = ImplicitThis.ABSENT
    unknown_reason: str = ""
    ret_members: tuple[Member, ...] | None = None
    ret_size: int | None = None
    #: ``ret`` is not modelled, but is known to come back in a scalar register.
    ret_in_register: bool = False


#: The extractor generation from which the clang header backend records a
#: class member declared inside an ``extern "C"`` block as C++ linkage
#: ([dcl.link]/4). Earlier clang-produced snapshots can carry
#: ``is_extern_c=True`` (and, with an asm label, an unmangled symbol) for such
#: a member, so their linkage flag cannot exclude a member.
CLANG_MEMBER_LINKAGE_GENERATION = 84


def linkage_evidence_reliable(snapshot: AbiSnapshot) -> bool:
    """Whether *snapshot*'s ``is_extern_c`` flags reliably exclude members.

    True for a snapshot extracted by this process (``fact_generations`` is
    ``None``), for one extracted at or after
    :data:`CLANG_MEMBER_LINKAGE_GENERATION`, and for a castxml snapshot (never
    affected). A caller passes the result to :func:`call_signature_of`.
    """
    gens = snapshot.fact_generations
    if gens is None or gens[0] >= CLANG_MEMBER_LINKAGE_GENERATION:
        return True
    return snapshot.ast_producer == "castxml"


def call_signature_of(
    fn: Function,
    ret: RetShape | StructReturn | None = None,
    *,
    linkage_reliable: bool,
) -> CallSignature:
    """Reduce *fn* to a :class:`CallSignature` from its recorded facts.

    *ret* overrides the return shape for a struct return whose classification
    the caller knows -- a bare :class:`RetShape`, or a
    :class:`StructReturn` (``sysv_aggregate.struct_returns_in``) that also
    carries the member layout; otherwise a scalar or ``void`` return is read from the
    return slot's ABI fact. *linkage_reliable* is required, and is
    :func:`linkage_evidence_reliable` of the snapshot *fn* came from: there is
    no default, so a caller cannot forget it and trust a stale flag. When it
    is false, no function is taken to have C linkage.
    """
    convention = _convention(fn.contract_attributes)
    this, why = _implicit_this(fn, linkage_reliable)
    members: tuple[Member, ...] | None = None
    size: int | None = None
    shape: RetShape | None
    if isinstance(ret, StructReturn):
        shape, members, size = ret.shape, ret.members, ret.size
    else:
        shape = ret
    if shape is None:
        shape = ret_shape_of(
            fn.return_type_abi_fact, fn.return_pointer_depth, fn.return_type
        )
    slots = [ArgSlot(THIS_SLOT, Rep.I64)] if this is ImplicitThis.PRESENT else []
    params: tuple[ArgSlot, ...] | None = None
    for p in fn.params:
        rep = slot_rep(p.type_abi_fact, p.pointer_depth, p.type)
        if rep is None:
            break
        slots.append(ArgSlot(p.name, rep))
    else:
        params = tuple(slots)
    return CallSignature(
        params,
        shape,
        fn.is_variadic,
        convention,
        this,
        why,
        members,
        size,
        shape is None
        and fn.return_pointer_depth == 0
        and returns_scalar_register(fn.return_type_abi_fact, fn.return_type),
    )


def _implicit_this(fn: Function, linkage_reliable: bool) -> tuple[ImplicitThis, str]:
    """Whether *fn*'s call passes an implicit ``this``, and why not known.

    A C-linkage function (``is_extern_c`` AND an unmangled symbol: a linkage
    specification never changes a member's ``_Z`` symbol) has none. Otherwise
    only ``member_kind_fact`` decides: no older recorded fact identifies a
    member (``is_static`` means internal linkage on a free function, the name
    is the leaf, an uninstantiated template method's symbol is its bare name).
    A virtual function is modelled like any non-static member: a call through
    the vtable passes the same registers, and where the slot sits is the
    vtable's concern, not this axis's. ``const``/``volatile``/ref-qualifiers
    do not change the argument registers (they change the symbol, a ``load``
    axis question). Constructors and destructors stay unknown: their symbol
    variants (C1/C2, D0/D1/D2) differ, and the base-object variant of a class
    with virtual bases takes a hidden VTT argument after ``this``.
    """
    if linkage_reliable and fn.is_extern_c and not is_mangled_identity(fn.mangled):
        return ImplicitThis.ABSENT, ""
    fact = fn.member_kind_fact
    if fact is None or fact.status is not FactStatus.PRESENT:
        return ImplicitThis.UNKNOWN, (
            "member kind not recorded: a possible member function's implicit this is not modelled"
        )
    kind = fact.value
    if kind in (MemberKind.FREE, MemberKind.STATIC):
        return ImplicitThis.ABSENT, ""
    if kind is MemberKind.INSTANCE:
        return ImplicitThis.PRESENT, ""
    return ImplicitThis.UNKNOWN, (
        f"a {kind}: ABI variants and a possible VTT argument are not modelled"
    )


def _convention(attributes: list[str] | None) -> str | None:
    if attributes is None:
        return None
    declared = sorted(
        {a.split("(", 1)[0] for a in attributes if is_cc_attribute(a)} - {"sysv_abi"}
    )
    return ",".join(declared)


def _unknown(why: str) -> CallAxis:
    return CallAxis(AxisStatus.UNKNOWN, why)


def _uniquely_named(params: tuple[ArgSlot, ...]) -> bool:
    names = [s.name for s in params]
    return all(names) and len(set(names)) == len(names)


def _by_position(old: CallSignature, new: CallSignature) -> tuple[CallSignature, ...]:
    """*old* and *new* with positional names when names cannot pair the slots.

    A parameter name is optional in a declaration and never reaches the call.
    With equal arity and the same representation in every slot, position pairs
    the slots by itself; otherwise the names stay, and the axis stays unknown.
    """
    if old.params is None or new.params is None:
        return old, new
    if _uniquely_named(old.params) and _uniquely_named(new.params):
        return old, new
    if (old.implicit_this, [s.rep for s in old.params]) != (
        new.implicit_this,
        [s.rep for s in new.params],
    ):
        return old, new
    return tuple(
        replace(
            sig,
            params=tuple(
                ArgSlot(f"#{i}", slot.rep) for i, slot in enumerate(sig.params or ())
            ),
        )
        for sig in (old, new)
    )


def _domain_gap(old: CallSignature, new: CallSignature, abi: str) -> str | None:
    if abi != SYSV_AMD64:
        return f"ABI {abi or 'unknown'} is not modelled"
    for sig in (old, new):
        if sig.convention is None:
            return "calling-convention attributes not captured"
        if sig.convention:
            return f"non-default calling convention ({sig.convention})"
        if sig.implicit_this is ImplicitThis.UNKNOWN:
            return sig.unknown_reason or "implicit this unknown"
    if old.variadic is not False or new.variadic is not False:
        return "variadic or unprototyped function"
    if old.params is None or new.params is None:
        return "a parameter type outside the modelled domain"
    if new.ret is None and not (old.ret is RetShape.VOID and new.ret_in_register):
        return "a return type outside the modelled domain"
    if old.ret is None:
        return "a return type outside the modelled domain"
    for sig in (old, new):
        assert sig.params is not None
        if not _uniquely_named(sig.params):
            return "unnamed or duplicate parameter names"
        reps = [s.rep for s in sig.params]
        hidden = 1 if sig.ret is not None and sig.ret.is_sret else 0
        n_int = hidden + sum(r.arg_class is ArgClass.INTEGER for r in reps)
        if n_int > MAX_INTEGER_ARGS or len(reps) + hidden - n_int > MAX_SSE_ARGS:
            return "more arguments than registers (stack passing)"
    return None


def assess_call_interface(old: CallSignature, new: CallSignature, abi: str) -> CallAxis:
    """ADR-094's ``call`` axis for a function changed from *old* to *new*."""
    old, new = _by_position(old, new)
    gap = _domain_gap(old, new, abi)
    if gap is not None:
        return _unknown(gap)
    assert old.params is not None and new.params is not None
    assert old.ret is not None
    new_sret = new.ret is not None and new.ret.is_sret
    old_locs = arg_locations([s.rep for s in old.params], old.ret.is_sret)
    new_locs = arg_locations([s.rep for s in new.params], new_sret)
    old_at = {s.name: (s, loc) for s, loc in zip(old.params, old_locs, strict=True)}
    for slot, loc in zip(new.params, new_locs, strict=True):
        if slot.name not in old_at:
            return CallAxis(
                AxisStatus.BROKEN,
                f"parameter {slot.name} is new: it is read from a register the old caller never set",
            )
        old_slot, old_loc = old_at[slot.name]
        if old_loc != loc:
            return CallAxis(
                AxisStatus.BROKEN,
                f"parameter {slot.name} moved from {_reg(old_loc)} to {_reg(loc)}",
            )
        if old_slot.rep is not slot.rep:
            return CallAxis(
                AxisStatus.BROKEN,
                f"parameter {slot.name} changed representation ({old_slot.rep} -> {slot.rep})",
            )
    if old.ret is RetShape.VOID:
        if new_sret:
            return CallAxis(
                AxisStatus.BROKEN,
                "the new function returns through a hidden pointer the old caller never passed",
            )
    else:
        broken = _result_broken(old, new)
        if broken is None:
            return _unknown(
                "two struct returns in overlapping places; a member layout is unknown"
            )
        if broken:
            return CallAxis(AxisStatus.BROKEN, broken)
    return CallAxis(AxisStatus.PRESERVED, _preserved_reason(old, new))


def _result_broken(old: CallSignature, new: CallSignature) -> str | None:
    """Why an old non-``void`` caller misreads the new result, ``""`` when it
    reads it intact, ``None`` when that cannot be decided.

    Intact iff every piece the old caller reads (:func:`ret_image`) is one
    the new function leaves in the same register bits, as the same kind of
    value -- and, for a result in caller memory, the new struct is no larger
    than the buffer the old caller provides. Members the old caller does not
    read (a new trailing field in padding) do not matter.
    """
    assert old.ret is not None and new.ret is not None
    differ = (
        f"the old caller reads its result from {ret_location(old.ret)} as {old.ret}, "
        f"the new function leaves it in {ret_location(new.ret)} as {new.ret}"
    )
    old_img = ret_image(old.ret, old.ret_members)
    new_img = ret_image(new.ret, new.ret_members)
    if old_img is None or new_img is None:
        if old.ret.is_aggregate != new.ret.is_aggregate:
            return differ  # a scalar reader never gets a struct member
        if not _places(old.ret) <= _places(new.ret):
            return differ  # the old caller reads a register the new one never sets
        if (
            old.ret is RetShape.MEMORY
            and new.ret is RetShape.MEMORY
            and old.ret_size is not None
            and new.ret_size is not None
            and new.ret_size > old.ret_size
        ):
            return _grew(old.ret_size, new.ret_size)
        return None
    lost = old_img - new_img
    if lost:
        tag, reg, off, size, cls = min(lost, key=lambda p: (p[1], p[2]))
        if old.ret is not new.ret:
            return differ
        return (
            f"struct return ({old.ret}): the old caller reads a {size}-bit {cls} "
            f"{tag} at {reg} bit {off}, which the new layout does not place there"
        )
    if old.ret.is_sret and (
        old.ret_size is None or new.ret_size is None or new.ret_size > old.ret_size
    ):
        if old.ret_size is None or new.ret_size is None:
            return None
        return _grew(old.ret_size, new.ret_size)
    return ""


def _grew(old_size: int, new_size: int) -> str:
    return (
        f"struct return in memory grew from {old_size // 8} to "
        f"{new_size // 8} bytes: the new function writes past the old caller's buffer"
    )


def _places(shape: RetShape) -> frozenset[str]:
    loc = ret_location(shape)
    return frozenset({"rax" if r == "eax" else r for r in loc.split(":")})


_INT_REGS = ("rdi", "rsi", "rdx", "rcx", "r8", "r9")


def _reg(loc: tuple[ArgClass, int]) -> str:
    cls, i = loc
    return _INT_REGS[i] if cls is ArgClass.INTEGER else f"xmm{i}"


def _preserved_reason(old: CallSignature, new: CallSignature) -> str:
    assert old.params is not None and new.params is not None
    kept = {s.name for s in new.params}
    dropped = [s.name for s in old.params if s.name not in kept]
    parts = [
        "x86-64 SysV: old callers pass every surviving argument in the register the new function reads"
    ]
    if dropped:
        parts.append(f"removed parameter(s) {', '.join(dropped)} are ignored")
    if old.ret is RetShape.VOID and new.ret is not RetShape.VOID:
        parts.append("the old caller never reads the new result")
    return "; ".join(parts)
