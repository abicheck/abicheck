# SPDX-License-Identifier: Apache-2.0
"""Whether two declarations read one slot alike, through any derivation.

An old client and a new library share the memory behind a pointer, the elements
of an array and the arguments of a callback as they share a direct parameter. So
one rule covers them all (``formal/lean/AbiLean/SlotReading.lean``): both types
are built by the same derivations, and the scalars at the ends have equal size,
alignment and sign (:func:`~abicheck.model.abi_fundamental.abi_equivalent`).
``long *`` and ``long long *`` read alike; ``long *`` and ``unsigned long *`` do
not.

Only the old binary is covered. Source code sees two different types: C++
rejects a ``long *`` argument for a ``long long *`` parameter. Everything the
rule does not know is unequal: two different typedef names (an alias can carry
an attribute that no frontend records), different records, qualifiers or array
bounds, and a plain ``char`` whose sign the snapshot does not state.
"""

from __future__ import annotations

from ..model.abi_fundamental import AbiFundamental, FundamentalEncoding, abi_equivalent
from ..model.lp64_scalars import lp64_scalar
from ..model.snapshot import AbiSnapshot
from .toolchain_flags import char_sign_is_explicit, char_signedness
from .typedef_type_identity import ADDRESSES, CType

__all__ = ["plain_char_sign", "reads_alike"]

_SIGNS = {
    "signed": FundamentalEncoding.SIGNED,
    "unsigned": FundamentalEncoding.UNSIGNED,
}


def plain_char_sign(snapshot: AbiSnapshot) -> FundamentalEncoding | None:
    """The sign of a plain ``char`` on this side, from the header target and the
    debug info. ``None`` when neither states it, or when they disagree."""
    observed = (snapshot.ast_toolchain or {}).get("sysv_plain_char_encoding")
    found = {_SIGNS[observed]} if observed in _SIGNS else set()
    debug = snapshot.declarations.debug_advanced
    if debug is not None:
        stated = char_signedness(debug)
        if stated is not None:
            found.add(_SIGNS["signed" if stated[0] else "unsigned"])
        elif debug.plain_char_encodings or char_sign_is_explicit(debug):
            return None  # Its units disagree, which is not the same as silence.
    return found.pop() if len(found) == 1 else None


#: A leaf with no value, and the leaves whose layout the snapshot compares.
_NO_VALUE_OF_ITS_OWN = frozenset({"void", "struct", "union", "record"})


def _scalar(name: str, char: FundamentalEncoding | None) -> AbiFundamental | None:
    if name == "char":
        return AbiFundamental(char, 1, 1) if char is not None else None
    return lp64_scalar(name)


def reads_alike(
    before: CType,
    after: CType,
    before_char: FundamentalEncoding | None,
    after_char: FundamentalEncoding | None,
) -> bool:
    """Whether both x86-64 LP64 types give every stored value one meaning."""

    def same(old: CType, new: CType) -> bool:
        if old[0] != new[0]:
            return False
        if old[0] == "()":
            _, old_params, old_variadic, old_result = old
            _, new_params, new_variadic, new_result = new
            if old_variadic != new_variadic or not same(old_result, new_result):
                return False
            if old_params is None or new_params is None:
                return old_params is new_params
            return len(old_params) == len(new_params) and all(
                map(same, old_params, new_params)
            )
        if old[1] != new[1]:  # qualifiers, or the bound of an array
            return False
        if old[0] == "[]" or old[0] in ADDRESSES:
            return same(old[2], new[2])
        if old[0] == "alias":
            return old[2] == new[2] and same(old[3], new[3])
        # Options such as -mlong-double-64 and -fshort-enums give one name two
        # sizes. Only a record proves itself: its own finding covers its layout.
        if old[2:] == new[2:] and old[2].split()[0] in _NO_VALUE_OF_ITS_OWN:
            return True
        first, second = _scalar(old[2], before_char), _scalar(new[2], after_char)
        return (
            first is not None and second is not None and abi_equivalent(first, second)
        )

    return same(before, after)
