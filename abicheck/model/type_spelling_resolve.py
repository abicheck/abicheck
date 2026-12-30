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

"""Resolve a type spelling to the record it names, whatever frontend wrote it.

The leak walk (:mod:`abicheck.compare.internal_leak_paths`) follows type *spellings* — a base,
a field type, a signature type — to records. Each header frontend spells the
same reference differently:

* castxml writes the bare leaf (``Impl``, ``Box<int>``), with fully qualified
  template arguments, and records which record the slot names in
  ``type_identities_fact`` (``("lib::detail::Impl",)``);
* clang writes the reference as the header did (``detail::Impl`` from inside
  ``namespace lib``; ``Wrap<detail::Impl>``), and records no identity;
* hand-built and DWARF-derived snapshots use a fully qualified or a bare name.

Records are keyed by their qualified identity (``qualified_name`` or, absent
that, ``name``), so two records sharing a leaf (``lib::Impl`` and
``lib::detail::Impl``) stay two records. :meth:`TypeResolver.resolve` tries, in
order: the spelling as a record key; the slot's recorded identities; C++ name
lookup of every name in the spelling (head and template arguments) from the
scope that wrote it; and, for a bare spelling only, the one record with that
leaf. A spelling none of these resolves is returned unchanged, which is what
the walk did before for every spelling.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import TYPE_CHECKING

from .specialization_spelling import split_top_level

if TYPE_CHECKING:
    from .entities import RecordType

_CHAIN = re.compile(r"(?<![\w:])(?:::)?[A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*")
_SEPARATOR_OR_BRACKET = re.compile("::|[<>]")
_SPACE_AROUND = re.compile(r"\s*(::|<|>|,|\*|&)\s*")


def normalize_spelling(text: str) -> str:
    """Whitespace-insensitive form: ``A< B ,C >`` and ``A<B, C>`` compare equal."""
    out = text.strip()
    if len(out.split(None, 1)) > 1:
        out = _SPACE_AROUND.sub(r"\1", out)
    return out.replace(",", ", ")


def direct_template_head(spelling: str) -> str | None:
    """Read the name of a spelled specialization with an ordinary qualified head."""
    head, marker, _ = spelling.partition("<")
    head = head.strip()
    if (
        not marker
        or not spelling.rstrip().endswith(">")
        or not all(part.isidentifier() for part in head.removeprefix("::").split("::"))
        or '"' in spelling
        or "'" in spelling
    ):
        return None
    return head


def split_components(name: str) -> list[str]:
    """``a::B<c::D>::E`` -> ``["a", "B<c::D>", "E"]`` (template-aware)."""
    if "<" not in name:
        return [p.strip() for p in name.split("::") if p.strip()]
    parts: list[str] = []
    depth = 0
    start = 0
    for mark in _SEPARATOR_OR_BRACKET.finditer(name):
        token = mark.group()
        if token == "<":
            depth += 1
        elif token == ">":
            depth -= 1
        elif depth == 0:
            parts.append(name[start : mark.start()])
            start = mark.end()
    parts.append(name[start:])
    return [p.strip() for p in parts if p.strip()]


def _stem(component: str) -> str:
    return component.split("<", 1)[0].strip()


def _abbreviates(spelling: str, identity: str) -> bool:
    """Whether *spelling* is *identity* without the defaulted template arguments
    the source leaves out (``vector<int>`` for
    ``std::vector<int, std::allocator<int>>``). A scope it writes must be one of
    the identity's: ``detail::Box<int>`` is not ``api::Box<int, X>``."""
    *scope, spelled = split_components(spelling) or [""]
    *outer, recorded = split_components(identity) or [""]
    enclosing = iter([_stem(part) for part in outer])
    if not all(_stem(part) in enclosing for part in scope):
        return False
    if not (spelled.endswith(">") and recorded.endswith(">")):
        return False
    head, _, given = spelled[:-1].partition("<")
    recorded_head, _, stated = recorded[:-1].partition("<")
    if head != recorded_head:
        return False
    args = [a.strip() for a in split_top_level(given, ",")] if given else []
    full = [a.strip() for a in split_top_level(stated, ",")]
    return len(args) < len(full) and all(
        _unscoped(a) == _unscoped(b) for a, b in zip(args, full)
    )


def _specializations(name: str) -> list[str]:
    """*name* and every specialization written inside its template arguments."""
    found = [name]
    for chain in _CHAIN.finditer(name):
        depth = 0
        for end in range(chain.end(), len(name)):
            depth += {"<": 1, ">": -1}.get(name[end], 0)
            if depth <= 0:
                break
        else:
            continue
        if end > chain.end() and chain.start() > 0:
            found.append(name[chain.start() : end + 1])
    return found


def _abbreviated(spelling: str, identity: str) -> str | None:
    """The one type in *identity* that *spelling* abbreviates.

    An identity states its slot's outer type, and *spelling* can be one of that
    type's arguments. A type whose own arguments hold another match is not the
    one meant: its default argument would have to name the type itself.
    """
    hits = {s for s in _specializations(identity) if _abbreviates(spelling, s)}
    inner = [h for h in hits if not hits & set(_specializations(h)[1:])]
    return inner[0] if len(inner) == 1 else None


def record_key(rec: RecordType) -> str:
    """The identity a record is walked under: its qualified name, else its name."""
    return rec.qualified_name or rec.name


class TypeResolver:
    """Spelling -> record key resolution over one snapshot's records."""

    def __init__(
        self, records: Iterable[RecordType], extra_names: Iterable[str] = ()
    ) -> None:
        self.records: dict[str, RecordType] = {}
        for rec in records:
            self.records.setdefault(record_key(rec), rec)
        self._normalized = {normalize_spelling(k): k for k in self.records}
        self._by_leaf: dict[str, list[str]] = {}
        # Every scope-qualified name a reference may name: each record's
        # component stems (`lib`, `lib::Wrap`), plus enums and typedefs, so a
        # template argument naming a non-record still qualifies.
        self._known: set[str] = set()
        for key in self.records:
            parts = split_components(key)
            if parts:
                self._by_leaf.setdefault(parts[-1], []).append(key)
            self._add_known(parts)
        # Every proper scope suffix of a record key (`B::C` of `a::B::C`): a
        # spelling that is a record key and in none of these cannot be shadowed
        # by lookup from any scope, so it names itself.
        self._shadowable: set[str] = set()
        for key in self.records:
            parts = split_components(key)
            for i in range(1, len(parts)):
                self._shadowable.add("::".join(parts[i:]))
        for name in extra_names:
            self._add_known(split_components(name))
        # Per-resolver memo: the walk asks about the same spellings from the
        # same scopes many times over one snapshot.
        self._memo: dict[tuple[str, str | None, tuple[str, ...]], str] = {}
        self._scopes: dict[str, tuple[list[str], list[str]]] = {}
        # Template head -> (argument-unscoped spelling, key), built on demand.
        self._by_head: dict[str, list[tuple[str, str]]] | None = None
        self._leaves: set[str] | None = None

    def _scope(self, scope: str) -> tuple[list[str], list[str]]:
        """*scope*'s enclosing scopes, normalized and innermost first, and its
        components' stems. A class's members all ask about the same scope."""
        found = self._scopes.get(scope)
        if found is None:
            parts = split_components(scope)
            enclosing = [
                normalize_spelling("::".join(parts[:depth]))
                for depth in range(len(parts), 0, -1)
            ]
            found = self._scopes[scope] = (enclosing, [_stem(c) for c in parts])
        return found

    def _add_known(self, parts: list[str]) -> None:
        stems = [_stem(c) for c in parts]
        for i in range(1, len(stems) + 1):
            self._known.add("::".join(stems[:i]))
            self._known.add(
                normalize_spelling("::".join([*parts[: i - 1], stems[i - 1]]))
            )

    def _lookup_chain(self, chain: str, scope: list[str]) -> str | None:
        chain = re.sub(r"\s+", "", chain)
        if chain.startswith("::"):
            chain = chain[2:]
            return chain if chain in self._known else None
        for depth in range(len(scope), -1, -1):
            candidate = "::".join([*scope[:depth], chain])
            if candidate in self._known:
                return candidate
        return None

    def _qualify(self, spelling: str, scope: list[str]) -> str:
        """Every name in *spelling* replaced by what C++ lookup from *scope* finds."""

        def sub(m: re.Match[str]) -> str:
            found = self._lookup_chain(m.group(0), scope)
            return found if found is not None else m.group(0)

        return _CHAIN.sub(sub, spelling)

    def qualify_in_scope(self, spelling: str, scope: str) -> str:
        """Expand names using lexical lookup, without unique-leaf fallbacks."""
        return self._qualify(spelling, split_components(normalize_spelling(scope)))

    def resolve(
        self,
        spelling: str,
        scope: str | None = None,
        identities: tuple[str, ...] = (),
    ) -> str:
        """The record key *spelling* names, or *spelling* when none is proven.

        *scope* is the qualified scope the spelling was written in (the
        referencing record, or a function's or variable's enclosing scope);
        *identities* is the slot's recorded ``type_identities_fact`` value.
        """
        if not spelling or (
            spelling in self.records
            and (not scope or (not identities and spelling not in self._shadowable))
        ):
            return spelling
        key = (spelling, scope, identities)
        found = self._memo.get(key)
        if found is None:
            found = self._memo[key] = self._resolve(spelling, scope, identities)
        return found

    def _resolve(
        self, spelling: str, scope: str | None, identities: tuple[str, ...]
    ) -> str:
        if spelling.isidentifier():
            # A bare name whose leaf one record owns: any lookup could only
            # find that record, and the unique-leaf fallback returns it anyway.
            owners = self._by_leaf.get(spelling, [])
            if len(owners) == 1:
                return owners[0]
        # A leading `::` names the global scope: lookup must not start from
        # the enclosing scopes, and no unique-leaf guess may override it.
        rooted = spelling.lstrip().startswith("::")
        norm = normalize_spelling(spelling.removeprefix("::"))
        leaf = split_components(norm)[-1] if norm else norm
        for ident in identities:
            if (
                ident in self.records
                and normalize_spelling(split_components(ident)[-1]) == leaf
            ):
                return ident
        if scope and not rooted:
            # C++ lookup: the innermost enclosing scope that declares the name
            # wins over an outer (or global) record of the same spelling. The
            # scope keeps its template arguments first (`Box<int>::Impl`).
            for enclosing in self._scope(scope)[0]:
                # Both halves are normalized and neither ends or starts with
                # whitespace, so the joined spelling is normalized too.
                found = self._normalized.get(f"{enclosing}::{norm}")
                if found is not None:
                    return found
        scope_parts = self._scope(scope)[1] if scope else []
        qualified = normalize_spelling(
            self._qualify("::" + norm if rooted else norm, scope_parts)
        )
        if qualified in self._normalized:
            return self._normalized[qualified]
        if norm in self._normalized:
            return self._normalized[norm]
        # Only now: the lookups above find an exactly spelled nested type.
        for ident in identities:
            meant = _abbreviated(norm, normalize_spelling(ident))
            if meant in self._normalized:
                return self._normalized[meant]
        if not rooted and len(split_components(norm)) == 1 and "<" not in norm:
            owners = self._by_leaf.get(norm, [])
            if len(owners) == 1:
                return owners[0]
        if "<" in qualified:
            found = self._unique_specialization(qualified)
            if found is not None:
                return found
        return spelling

    def _unique_specialization(self, qualified: str) -> str | None:
        """A specialization whose template head lookup resolved but whose
        arguments are spelled as written: newer clang prints an explicit
        instantiation's arguments scope-relative (``B<tag>``) where the record
        is canonical (``B<lib::task::tag>``). Matched with argument scopes
        dropped, and only when exactly one record of that template matches."""
        head, args = qualified.split("<", 1)
        if head not in self._known:
            return None
        # Every argument name must be one the snapshot declares (a leaf of a
        # known name): an argument naming nothing known is not matched.
        if self._leaves is None:
            self._leaves = {k.rsplit("::", 1)[-1] for k in self._known}
        leaves = self._leaves
        for m in _CHAIN.finditer(args):
            if re.sub(r"\s+", "", m.group(0)).rsplit("::", 1)[-1] not in leaves:
                return None
        if self._by_head is None:
            self._by_head = {}
            for norm_key, key in self._normalized.items():
                if "<" in norm_key:
                    self._by_head.setdefault(norm_key.split("<", 1)[0], []).append(
                        (_unscoped(norm_key), key)
                    )
        want = _unscoped(qualified)
        hits = [key for u, key in self._by_head.get(head, ()) if u == want]
        return hits[0] if len(hits) == 1 else None


def _unscoped(spelling: str) -> str:
    return re.sub(r"\b\w+::", "", spelling)


def scope_of(qualified: str) -> str:
    """``lib::Pub::get`` -> ``lib::Pub``; ``make`` -> ``""``."""
    parts = split_components(qualified)
    return "::".join(parts[:-1])
