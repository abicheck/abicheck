# SPDX-License-Identifier: Apache-2.0
"""Itanium virtual override thunks shared by ELF and PE comparisons."""

from __future__ import annotations

import re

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


def parse_thunk(name: str) -> tuple[str, str] | None:
    """Split a thunk symbol into ``(base_encoding, offset_signature)`` or None.

    ``base_encoding`` identifies the target method (stable across versions);
    ``offset_signature`` holds the encoded fixed adjustment or lookup offsets.
    Each kind is matched with its own grammar so the base is extracted correctly
    even when an offset component (or the base) starts with a digit.
    """
    if not name.startswith("_ZT"):
        return None
    for kind, pattern in (("h", _THUNK_H_RE), ("v", _THUNK_V_RE), ("c", _THUNK_C_RE)):
        if match := pattern.fullmatch(name):
            offset = match.group("offset").rstrip("_")
            return match.group("base"), f"{kind}:{offset}"
    return None
