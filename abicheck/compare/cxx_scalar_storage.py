# SPDX-License-Identifier: Apache-2.0
"""Small C++ storage contracts on AMD64 SysV.

For typedefs and variables only. The caller has paired the same public
name. A changed function name or missing specialization remains a separate
binary break. Insist on a scalar payload and prove each wrapper separately.
"""

from __future__ import annotations

from ..model.abi_fundamental import AbiFundamental, abi_equivalent
from ..model.entities import RecordType
from ..model.lp64_scalars import lp64_scalar
from ..model.snapshot import AbiSnapshot
from .slot_reading import plain_char_sign
from .typedef_type_identity import CType


def _payload(snap: AbiSnapshot, name: str) -> AbiFundamental | None:
    kind, _, tag = name.partition(" ")
    if kind == "enum":
        found = [
            e for e in snap.declarations.enums if (e.qualified_name or e.name) == tag
        ]
        if len(found) != 1:
            return None
        enum = found[0]
        # An unscoped 'int' could be the legacy default. Scoped enums
        # without a written base are fixed to int by [dcl.enum].
        if enum.underlying_type == "int" and enum.is_scoped is True:
            return lp64_scalar("int")
        if enum.underlying_type == "unsigned char":
            return lp64_scalar("unsigned char")
        return None
    if name == "char":
        sign = plain_char_sign(snap)
        return AbiFundamental(sign, 1, 1) if sign else None
    return lp64_scalar(name)


def _plain(r: RecordType) -> bool:
    return (
        not r.is_union
        and not r.is_opaque
        and r.is_standard_layout is True
        and r.trivial_for_calls is True
        and len(r.fields) == 1
        and r.is_trivially_copyable_fact is not None
        and r.is_trivially_copyable_fact.is_present
        and r.is_trivially_copyable_fact.value is True
        and all(
            f is not None and f.is_present and f.value == []
            for f in (r.bases_fact, r.virtual_bases_fact, r.vtable_fact)
        )
    )


def _tokens(spelling: str) -> list[str]:
    words = spelling.split()
    if words[:1] == ["enum"]:
        return words[1:]
    tokens = sorted(words)
    # CastXML can include the optional int in unsigned short int.
    if tokens == ["int", "short", "unsigned"]:
        return tokens[1:]
    return tokens


def _member(
    snap: AbiSnapshot, root: str, arg: str
) -> tuple[str, AbiFundamental] | None:
    kind, _, base = root.partition(" ")
    if kind != "record" or not base:
        return None
    # The type parser orders builtin tokens. Require an exact specialization
    # and member spelling after that same normalization.
    tokens = _tokens(arg)
    candidates = []
    for record in snap.declarations.types:
        name, sep, rest = (record.qualified_name or record.name).partition("<")
        argument, closing, tail = rest.partition(">")
        if (
            sep
            and name == base
            and closing
            and not tail
            and _tokens(argument) == tokens
        ):
            candidates.append(record)
    if len(candidates) != 1 or not _plain(candidates[0]):
        return None
    record = candidates[0]
    field = record.fields[0]
    if field.offset_bits != 0 or field.is_bitfield or not field.name:
        return None
    if _tokens(field.type) != tokens:
        return None
    fact = field.type_abi_fact
    abi = _payload(snap, arg)
    if (
        abi is None
        or record.size_bits != 8 * abi.size
        or record.alignment_bits != 8 * abi.align
    ):
        return None
    if fact is not None and (not fact.is_present or fact.value != abi):
        return None
    return field.name, abi


def storage_matches(old: AbiSnapshot, new: AbiSnapshot, a: CType, b: CType) -> bool:
    if not all(s.from_headers and s.language_profile == "cpp" for s in (old, new)):
        return False
    if a == b:
        return False
    match a, b:
        case (("*" | "&") as op, cv, ("leaf", qa, x)), (
            other,
            cv2,
            ("leaf", qb, y),
        ) if op == other and cv == cv2 and qa == qb:
            if not any(n.partition(" ")[0] == "enum" for n in (x, y)):
                return False
            left, right = _payload(old, x), _payload(new, y)
            return (
                left is not None and right is not None and abi_equivalent(left, right)
            )
        case ("leaf", cv, base, (("leaf", qa, x),)), (
            "leaf",
            cv2,
            base2,
            (("leaf", qb, y),),
        ) if base == base2 and cv == cv2 and not (qa or qb):
            first, second = _member(old, base, x), _member(new, base, y)
            return first is not None and first == second
        case ("*", cv, ("()", (("leaf", qa, x),), False, ("leaf", ra, "int"))), (
            "*",
            cv2,
            ("()", (("leaf", qb, y),), False, ("leaf", rb, "int")),
        ) if not (cv or cv2 or qa or qb or ra or rb):
            # A single INTEGER argument and INTEGER result on SysV AMD64.
            # C++ assignment still requires matching function types.
            if x == "int":
                return (
                    _payload(new, y) == lp64_scalar("int")
                    and y.partition(" ")[0] == "enum"
                )
            return (
                y == "int"
                and x.partition(" ")[0] == "enum"
                and _payload(old, x) == lp64_scalar("int")
            )
        case _:
            return False
