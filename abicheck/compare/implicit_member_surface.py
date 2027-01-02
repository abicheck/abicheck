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

"""Implicit special members of a record that exists on one side only.

castxml emits every implicitly-declared special member of a class -- the
default/copy/move constructors, copy/move ``operator=`` and the destructor
(``artificial="1"``, recorded as ``Function.is_compiler_generated``) -- even
for a plain C struct parsed as C++. None of them is a user declaration, and
castxml gives the constructors and destructor no mangled name, so their
snapshot keys are abicheck's own placeholders (``__abicheck_ctor__T()``,
``~T``; ``model/synthetic_key.py``).

When the owning record itself is new (or gone), each such member is a pure
consequence of the record's ``TYPE_ADDED``/``TYPE_REMOVED``: the compiler
synthesizes it in every consumer that uses the type, nothing exports it,
and nothing about it can be compared. Left on the compared surface it was
reported as a string of ``FUNC_ADDED``/``INLINE_FUNCTION_REMOVED`` findings
keyed on those internal placeholder names (issue #1713) -- one per implicit
member of every new struct.

The members stay on the surface whenever the owner exists on both sides:
there, an implicit member appearing or disappearing is a real source-level
change of a surviving type (a ``const`` member deleting the implicit default
constructor, catalog case30), and that finding is kept.

One such disappearance changes no client: a user-declared destructor or copy
operation suppresses the implicit *move* operations, and a move expression
then selects the copy operation ([class.copy.ctor]/8). While the class still
has a usable public copy counterpart, the lost move is not a removal, and a
move that comes back is no added overload. The same
holds for an implicit member a declared public one replaces under another key:
``S()`` by ``S(int = 0)`` or by a constructor template with a parameter pack, or ``~S`` by a destructor the header backend mangles.

A specialization one side's headers only name (``sycl::item<1> *``) has no member
list there, so for its implicit members that side has no record. The same is true
of every unexported member when no public header defines the template: its
constructors appear when a declaration first needs the complete type, and the
template did not change.

Headers read as C record no implicit member of any struct. Beside headers read
as C++ that says nothing about the class, so the C++ side's are left out too.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, TypeVar

from ..demangle import demangle
from ..diff_cxx_rules import owner_class_of
from ..model.header_lang_mode import read_as_c_beside_cxx
from ..model.identity import InlineNamespace
from ..model.surface_facts import is_binary_exported
from ..model.synthetic_key import is_synthetic_dtor_key, synthetic_ctor_owner
from ..model.vocabulary import AccessLevel
from .aggregate_templates import takes_no_values
from .uninstantiated_records import measured_types, unlisted_nonpublic

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function, RecordType

_F = TypeVar("_F", bound="Function")

_TEMPLATE_ARGUMENTS = re.compile(r"<.*>")


def implicit_member_owner(key: str, f: Function) -> str | None:
    """The record an implicit special member belongs to, or ``None``."""
    if f.is_hidden_friend:
        return f.hidden_friend_owner
    owner = synthetic_ctor_owner(key)
    if owner:
        return owner
    if is_synthetic_dtor_key(key):
        return key[1:] or None
    return owner_class_of(f)


def _record_names(
    types: Iterable[RecordType], source_scopes: Mapping[str, str]
) -> frozenset[str]:
    """Every name a record answers to. An implicit member is keyed without the
    inline namespaces of its class, so ``a::v1::S`` is present as ``a::S`` too."""
    return frozenset(t.qualified_name or t.name for t in types) | frozenset(
        source_scopes.values()
    )


def _maybe_present(own: frozenset[str], other: frozenset[str]) -> frozenset[str]:
    """Names in *own*'s spelling that *other* may declare, by full name or leaf.

    A record without a recorded scope may be the namespaced one of the same
    leaf; two scoped names never are (``a::S`` moved to ``b::S``). A homonym
    both sides declare is a record of its own and says nothing.
    """
    loose = other - own
    leaves = {name.rsplit("::", 1)[-1] for name in loose}
    return other | {
        n
        for n in own
        if (n in leaves if "::" not in n else n.rsplit("::", 1)[-1] in loose)
    }


def is_unexported_implicit_member(f: Function) -> bool:
    """A compiler-synthesized special member no export table confirms."""
    return f.is_compiler_generated is True and not is_binary_exported(f)


def _is_orphan_implicit_member(
    key: str,
    f: Function,
    own: frozenset[str],
    present: frozenset[str],
    present_leaves: set[str],
    source_scopes: Mapping[str, str],
) -> bool:
    if not is_unexported_implicit_member(f):
        return False
    # Compare the spelling used by the type table, including specialization
    # arguments. An encoded owner such as VIiE cannot match a surviving V<int>.
    owner = _operation_owner(key, f)
    if owner is None or not present.isdisjoint(
        (owner, source_scopes.get(owner, owner))
    ):
        return False
    # An owner its own side does not describe cannot be told from a homonym.
    return owner in own or owner.rsplit("::", 1)[-1] not in present_leaves


def _operation_owner(key: str, f: Function) -> str | None:
    """:func:`implicit_member_owner`, with template arguments spelled out.

    A mangled special member of ``V<int>`` has the owner ``VIiE`` while an
    implicit one is keyed ``V<int>``; the demangled name gives both one owner.
    """
    owner = implicit_member_owner(key, f)
    leaf = f.name.rsplit("::", 1)[-1]
    encoded = owner is not None and "<" not in owner and owner.endswith("E")
    if not encoded or (
        leaf != "operator="
        and not str(owner).rsplit("::", 1)[-1].startswith(leaf.lstrip("~") + "I")
    ):
        return owner
    spelled = demangle(f.mangled) or ""
    qualified = spelled.rpartition(f"::{leaf}(")[0]
    return qualified.replace(", ", ",") or owner


def _special_operation(key: str, f: Function) -> tuple[str, str, str] | None:
    """``(owner, "ctor" | "assign", "copy" | "move")`` of a copy/move member."""
    if len(f.params) != 1:
        return None
    owner = _operation_owner(key, f)
    if owner is None:
        return None
    leaf = f.name.rsplit("::", 1)[-1]
    record = _TEMPLATE_ARGUMENTS.sub("", owner).rsplit("::", 1)[-1]
    if _TEMPLATE_ARGUMENTS.sub("", leaf) not in ("operator=", record):
        return None
    spelled = _TEMPLATE_ARGUMENTS.sub("", f.params[0].type).replace(" ", "")
    if not spelled.endswith("&"):
        return None
    named = spelled.rstrip("&").replace("::", " ").replace("const", " ").split()
    if not named or named[-1] != record:
        return None
    form = "move" if spelled.endswith("&&") else "copy"
    return owner, "assign" if leaf == "operator=" else "ctor", form


def offered_operation(key: str, f: Function) -> tuple[str, str, str] | None:
    """The special operation *f* provides, as ``(owner, member, form)``.

    A default constructor may have parameters with default arguments, and a
    destructor is one operation however its key is spelled.
    """
    if (operation := _special_operation(key, f)) is not None:
        return operation
    owner = _operation_owner(key, f)
    if owner is None:
        return None
    record, leaf = (
        _TEMPLATE_ARGUMENTS.sub("", n).rsplit("::", 1)[-1] for n in (owner, f.name)
    )
    if leaf == f"~{record}":
        return owner, "dtor", ""
    if leaf == record and all(p.default is not None for p in f.params):
        return owner, "ctor", "default"
    return None


def _source_scopes(types: Iterable[RecordType]) -> dict[str, str]:
    """Record qualified name -> the name without its inline namespaces.

    Source names ``a::v1::S`` as ``a::S`` when ``v1`` is inline, and the record's
    entity scope leaves such a segment out. A name two records would share is
    left as it is written.
    """
    found: dict[str, list[str]] = {}
    for record in types:
        entity = record.entity_id
        qualified = record.qualified_name
        if entity is None or qualified is None:
            continue
        scope = [
            str(getattr(s, "name", ""))
            for s in entity.scope
            if not isinstance(s, InlineNamespace)
        ]
        found.setdefault("::".join((*scope, record.name)), []).append(qualified)
    return {owners[0]: source for source, owners in found.items() if len(owners) == 1}


def is_same_implicit_transfer(key: str, old: Function, new: Function) -> bool:
    """Whether *key* is one unexported implicit copy or move on both sides.

    Its parameter is the class itself by rule, so another spelling of it is
    another spelling of the class (it entered an inline namespace). What
    happened to the class is reported on the class and on the exports that use
    it.
    """
    return (
        is_unexported_implicit_member(old)
        and is_unexported_implicit_member(new)
        and (operation := _special_operation(key, new)) is not None
        and operation == _special_operation(key, old)
    )


def _unlisted(snapshot: AbiSnapshot, peer: AbiSnapshot) -> frozenset[str]:
    """The non-public templates' specializations named without members."""
    unlisted = [
        t for t in snapshot.declarations.types if unlisted_nonpublic(snapshot, t, peer)
    ]
    return _record_names(unlisted, _source_scopes(unlisted))


def _without_unlisted(
    members: dict[str, _F], own: AbiSnapshot, other: AbiSnapshot
) -> dict[str, _F]:
    if read_as_c_beside_cxx(other.ast_toolchain, own.ast_toolchain):
        members = {
            key: f for key, f in members.items() if not is_unexported_implicit_member(f)
        }
    unlisted = _unlisted(other, own)
    if not unlisted:
        return members
    return {
        key: f
        for key, f in members.items()
        if is_binary_exported(f) or _operation_owner(key, f) not in unlisted
    }


def drop_replaced_implicit_members(
    old_map: dict[str, _F],
    new_map: dict[str, _F],
    names: Mapping[str, str] = {},
    source_scopes: tuple[Mapping[str, str], Mapping[str, str]] = ({}, {}),
) -> dict[str, _F]:
    """*old_map* without the implicit members the new class still answers for:
    with the same operation under another key, a move with its copy, or the
    default constructor with a constructor template that *names*, the source
    names of the new release, records.

    The rule reads the same in the other direction: an implicit member only
    the new side has adds no operation when the old class answered for it. An
    implicit move that comes back is one, since the copy served every move
    expression before. *source_scopes* (:func:`_source_scopes` of each side)
    gives a class that entered or left an inline namespace one owner.
    """
    old_scopes, new_scopes = source_scopes
    gone = {
        key: (old_scopes.get(operation[0], operation[0]), *operation[1:])
        for key in old_map.keys() - new_map.keys()
        if is_unexported_implicit_member(old_map[key])
        and (operation := offered_operation(key, old_map[key])) is not None
    }
    if not gone:
        return old_map
    offered = {
        (new_scopes.get(operation[0], operation[0]), *operation[1:])
        for key, f in new_map.items()
        if not f.is_deleted
        and f.access is AccessLevel.PUBLIC
        and (operation := offered_operation(key, f)) is not None
    }
    served = {
        key
        for key, (owner, member, form) in gone.items()
        if (owner, member, form) in offered
        or (form == "move" and (owner, member, "copy") in offered)
        or (
            form == "default"
            and takes_no_values(names, _TEMPLATE_ARGUMENTS.sub("", owner))
        )
    }
    return {key: f for key, f in old_map.items() if key not in served}


def drop_orphan_implicit_members(
    old_map: dict[str, _F],
    new_map: dict[str, _F],
    old: AbiSnapshot,
    new: AbiSnapshot,
) -> tuple[dict[str, _F], dict[str, _F]]:
    """Remove from each side the unexported compiler-generated members whose
    owning record the other side does not declare or list the members of.

    A side that declares no record at all proves one absent only when the
    other side declares some and the empty one is more than a symbol table.
    """
    scopes = (
        _source_scopes(old.declarations.types),
        _source_scopes(new.declarations.types),
    )
    old_records = _record_names(measured_types(old, new), scopes[0])
    new_records = _record_names(measured_types(new, old), scopes[1])
    old_map, new_map = (
        _without_unlisted(old_map, old, new),
        _without_unlisted(new_map, new, old),
    )
    if new_records or (old_records and not new.elf_only_mode):
        present = _maybe_present(old_records, new_records)
        leaves = {name.rsplit("::", 1)[-1] for name in present}
        old_map = {
            k: f
            for k, f in old_map.items()
            if not _is_orphan_implicit_member(
                k, f, old_records, present, leaves, scopes[0]
            )
        }
    if old_records or (new_records and not old.elf_only_mode):
        present = _maybe_present(new_records, old_records)
        leaves = {name.rsplit("::", 1)[-1] for name in present}
        new_map = {
            k: f
            for k, f in new_map.items()
            if not _is_orphan_implicit_member(
                k, f, new_records, present, leaves, scopes[1]
            )
        }
    old_names, new_names = old.cxx_source_names or {}, new.cxx_source_names or {}
    return (
        drop_replaced_implicit_members(old_map, new_map, new_names, scopes),
        drop_replaced_implicit_members(new_map, old_map, old_names, scopes[::-1]),
    )
