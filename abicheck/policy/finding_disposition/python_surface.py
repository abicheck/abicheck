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

"""Scope a CPython extension's native findings to its Python-visible contract
(:class:`DemoteOffPythonSurface`)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...model import AbiSnapshot
from ...model.change import Change
from ...model.change_catalog.assembled import REGISTRY
from ...model.change_catalog.dimensions import ChangeEntity, ContractSubject
from ...model.change_catalog.kinds import ChangeKind
from ...model.change_catalog.registry import Verdict

if TYPE_CHECKING:
    from ..public_surface_index import PublicSurface
    from .run_state import PipelineContext

#: Entities that make up a module's native API content.
_API_CONTENT_ENTITIES = frozenset(
    {
        ChangeEntity.FUNCTION,
        ChangeEntity.VARIABLE,
        ChangeEntity.TYPE,
        ChangeEntity.ENUM,
    }
)
_BREAKS = frozenset({Verdict.BREAKING, Verdict.API_BREAK})


def _is_api_content(kind: ChangeKind) -> bool:
    """Whether *kind* is about a native declaration: one function, variable or
    type, which no ``import`` consumer can link or observe.

    Read from the catalog rather than from the kind's name, so a debug-info
    finding (``param_pointer_level_changed``, ``type_became_opaque``) is placed
    like the ``func_*``/``type_*`` one beside it. Whatever is not a declaration
    -- a dependency edge, a binary-wide or build fact -- affects whether the
    module loads, and never qualifies.
    """
    from ...surface import NEVER_FILTER_KIND_NAMES, TYPE_LEVEL_KIND_NAMES

    slug = kind.value
    # Authority: Python-level and CPython load-contract findings are the point,
    # and leak / constant findings are never scoped out (ADR-024 §D5.2).
    if slug.startswith("python_") or slug in NEVER_FILTER_KIND_NAMES:
        return False
    # A named consumer imports this symbol: that is contract, by evidence.
    if kind is ChangeKind.CONSUMER_REQUIRED_SYMBOL_REMOVED:
        return False
    # RTTI emission is a build switch in the catalog, but type-info is the same
    # internal machinery as the vtables beside it.
    if slug in TYPE_LEVEL_KIND_NAMES or kind is ChangeKind.RTTI_MODE_CHANGED:
        return True
    meta = REGISTRY.get(slug)
    if meta is None or meta.contract_subject is not ContractSubject.DECLARATION:
        return False
    # A symbol-table fact about one export (its type, its version node) is API
    # content when it breaks; export hygiene stays visible.
    return meta.entity in _API_CONTENT_ENTITIES or (
        meta.entity is ChangeEntity.BINARY and meta.default_verdict in _BREAKS
    )


def _is_off_python_surface(c: Change, init_symbols: frozenset[str]) -> bool:
    """True when *c* is a native API-content finding off an extension's contract."""
    # The module's own init export is its one real native public symbol.
    named = (c.symbol, c.old_value, c.new_value)
    if any(n and (n in init_symbols or "PyInit_" in n) for n in named):
        return False
    return _is_api_content(c.kind)


def _has_header_oracle(snap: AbiSnapshot | None, surf: PublicSurface | None) -> bool:
    """Whether *snap* carries (or was meant to carry) a C-header surface.

    ``surf.resolvable`` alone does not say so: debug info gives every exported
    declaration public visibility, which resolves a surface too, and says
    nothing about which declarations the project publishes. A run that was
    given headers and could not use them (``scope_fallback``) has an unread
    public surface, not an absent one, so it defers as well.
    """
    if snap is None:
        return False
    if snap.scope_fallback is not None:
        return True
    return snap.from_headers and surf is not None and surf.resolvable


class DemoteOffPythonSurface:
    """Demote native C/C++ churn that is off a CPython extension's real contract.

    A CPython extension module's consumer contract is (a) its **Python-visible
    API** — functions/classes/methods recovered from its ``.pyi`` and diffed by
    :mod:`abicheck.diff_python_api` — and (b) its **native load contract** —
    imported ``Py*`` symbols / ``abi3`` conformance, checked by
    :mod:`abicheck.diff_python`. The module exports only ``PyInit_<mod>``; its
    other exported C/C++ symbols and internal type layout are implementation
    detail no ``import`` consumer can link or observe. When abicheck is run on
    such a module with debug info (or headers absent), the native detectors
    surface that internal churn as breaking — a **false positive** for the
    extension's real consumers.

    This step uses the recovered Python surface as the authoritative
    public-contract oracle: when the new snapshot is a recognised extension with
    a ``python_api`` surface and there is **no** C-header surface to scope
    against (headers being the stronger oracle, deferred to when present; debug
    info is not one, see :func:`_has_header_oracle`), native API-content
    findings (:func:`_is_off_python_surface`) are demoted to the
    audit ledger (``ctx.out_of_surface``, ADR-024 §D4/D5) — never dropped.

    Authority rule (ADR-028 D3): ``python_api_*`` and
    ``python_stable_abi_*``/``abi3``/``gil`` findings are never demoted here, and
    load/linkage/leak kinds are kept, so this can only ever remove native
    internal noise — never hide a real Python-level or load-contract break.
    Opt-in with ``ctx.scope_to_public_surface`` (on by default), so
    ``--no-scope-public-headers`` keeps every native finding.
    """

    name = "demote_off_python_surface"

    def run(self, changes: list[Change], ctx: PipelineContext) -> list[Change]:
        if not ctx.scope_to_public_surface:
            return changes
        new_ext = ctx.new.python_ext
        if new_ext is None or not new_ext.is_extension:
            return changes
        init_symbols = {new_ext.init_symbol}
        # Both sides must be extensions. Otherwise a normal native library that
        # is *replaced by* an extension (v1 exports `foo`; v2 is an extension
        # dropping it) would have its real `func_removed` demoted, hiding a
        # genuine break for the old library's C/C++ consumers. Only when the old
        # artifact was itself an extension is its native symbol surface known to
        # be implementation detail rather than a public contract.
        # With no baseline (``compare --no-baseline``) there is no OLD
        # artifact whose consumers could be broken, so the "was the old
        # artifact itself an extension?" precondition below has nothing to
        # answer and the candidate's own recovered Python surface is the
        # only oracle there is.
        if ctx.old is not None:
            old_ext = ctx.old.python_ext
            if old_ext is None or not old_ext.is_extension:
                return changes
            init_symbols.add(old_ext.init_symbol)
        # Defer to the C-header oracle when a public header surface resolved on
        # *either* side (hybrid modules that ship a real public C API):
        # FilterNonPublicSurface already scoped it. Checking both sides matters
        # for a hybrid that removes its last C API function — the old side's
        # header proves the dropped symbol was public, so its `func_removed`
        # must not be demoted just because the new side no longer resolves.
        if _has_header_oracle(ctx.old, ctx.surf_old) or _has_header_oracle(
            ctx.new, ctx.surf_new
        ):
            return changes
        # No recovered Python surface ⇒ no oracle ⇒ keep everything (honest
        # degradation, same posture as header-scoping's no-surface fallback).
        if ctx.new.python_api is None:
            return changes
        from ...surface import REASON_OFF_PYTHON_SURFACE

        inits = frozenset(s for s in init_symbols if s)
        kept: list[Change] = []
        for c in changes:
            if _is_off_python_surface(c, inits):
                c.surface_exclusion_reason = REASON_OFF_PYTHON_SURFACE
                ctx.out_of_surface.append(c)
            else:
                kept.append(c)
        return kept
