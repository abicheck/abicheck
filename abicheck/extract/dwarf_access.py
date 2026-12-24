# SPDX-License-Identifier: Apache-2.0
"""``DW_AT_accessibility`` and the access a DIE without it has."""

from __future__ import annotations

from ..model import AccessLevel

__all__ = ["access_from_dwarf", "default_member_access_for_tag"]


def default_member_access_for_tag(tag: str) -> AccessLevel:
    """C++'s default member access for a record-type DWARF tag.

    A compiler only emits ``DW_AT_accessibility`` on a member when it
    *differs* from the enclosing record's language default — ``class``
    defaults to private, ``struct``/``union`` to public (matching the C++
    access-specifier rules) — so an absent attribute must resolve to this,
    not unconditionally to public (Codex review: a `class`'s first,
    unlabelled member, or an anonymous aggregate declared before any access
    label, both carry no ``DW_AT_accessibility`` at all and were previously
    misread as public).
    """
    return AccessLevel.PRIVATE if tag == "DW_TAG_class_type" else AccessLevel.PUBLIC


def access_from_dwarf(
    val: int, default: AccessLevel = AccessLevel.PUBLIC
) -> AccessLevel:
    """Map DW_AT_accessibility value to AccessLevel.

    *default* is returned for an absent attribute (``val == 0``) — the
    caller passes the enclosing record's actual language default (private
    for ``class``, public for ``struct``/``union``) where that distinction
    matters (record fields); other call sites keep the historical
    unconditional-public default.
    """
    if val == 2:  # DW_ACCESS_protected
        return AccessLevel.PROTECTED
    if val == 3:  # DW_ACCESS_private
        return AccessLevel.PRIVATE
    if val == 1:  # DW_ACCESS_public
        return AccessLevel.PUBLIC
    return default  # 0 (absent)
