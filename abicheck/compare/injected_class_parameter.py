# SPDX-License-Identifier: Apache-2.0
"""The parameter of a constructor that names the constructor's own class.

CastXML writes no symbol for some constructors, and they are matched by a
synthetic key that leaves an inline namespace out: ``lib::C(const C&)`` is one
key for ``lib::v1::C`` and ``lib::v2::C``. The parameter of a copy or move
constructor then reads ``const lib::v1::C&`` on one side and ``const lib::v2::C&``
on the other. That is the class's own new name, not a new parameter: what the
moved class does to a consumer is reported for the class and for the symbols
that encode it.
"""

from __future__ import annotations

from ..model.synthetic_key import SYNTHETIC_CTOR_KEY_PREFIX, synthetic_ctor_owner


def _class_path(spelling: str) -> list[str]:
    words = spelling.replace("&", " ").split()
    named = [w for w in words if w not in {"const", "volatile"}]
    return named[0].split("::") if len(named) == 1 else []


def _names(path: list[str], owner: list[str]) -> bool:
    """Whether *path* is *owner* with inline namespaces written out."""
    rest = iter(path)
    return bool(path) and path[-1] == owner[-1] and all(part in rest for part in owner)


def names_own_class(
    key: str, old_types: tuple[str, ...], new_types: tuple[str, ...]
) -> bool:
    """Whether the one parameter of the constructor *key* is its own class."""
    # A synthetic key writes its parameters out, and no linker name has a "(".
    if not len(old_types) == len(new_types) == 1 or "(" not in key:
        return False
    scope = synthetic_ctor_owner(key)
    if scope is None or "<" in scope:
        return False
    owner = scope.split("::")
    written = key[len(SYNTHETIC_CTOR_KEY_PREFIX) + len(scope) :].strip("()")
    return _class_path(written)[-1:] == owner[-1:] and all(
        _names(_class_path(types[0]), owner) for types in (old_types, new_types)
    )
