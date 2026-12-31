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

"""The generic, payload-exclusion-aware dataclass string walk
``storage.closure_identity.renumber_anonymous_closure_identities`` builds on.

Split out of ``qualified_name_segments.py`` (mechanical extraction, unchanged
function bodies) once that module crossed the AI-readiness ``file-size``
gate's 800-line production cap -- the same "move responsibility instead of
raising the baseline" discipline ``fact_field_readers_scope.py``/
``fact_detector_misuse_scope.py`` already establish elsewhere in this
codebase. Leaf module (stdlib only), same as its former home.

Classified `storage` (ADR-061 gap B) via ``legacy_paths`` -- its only real
caller is ``storage/closure_identity.py``, the real owner behind the flat
``qualified_name_segments`` facade's closure-renumbering half.
"""

from __future__ import annotations

import dataclasses as _dataclasses
from collections.abc import Callable as _Callable, Mapping as _Mapping
from enum import Enum as _Enum

__all__ = [
    "_PAYLOAD_FIELD_EXCLUSIONS",
    "_collect_strings",
    "_legacy_sibling_is_payload_excluded",
    "_walk_rewrite_strings",
]

#: Dataclass field names that carry free-text/expression payload, never a
#: type/name spelling -- so a coincidental substring matching the closure
#: marker syntax must not be collected as (fabricated) identity evidence or
#: rewritten as if it were one (Codex review: a ``RecordType.deprecated``
#: message like ``"avoid (lambda:x.h:10:2)"`` was silently corrupted to
#: ``"avoid (lambda:x.h#1)"``). Shared across every declaration dataclass in
#: ``model.py`` that has a field of this name (``Function``/``Variable``/
#: ``TypeField``/``RecordType``/``EnumType``/``EnumMember`` all document
#: ``deprecated`` as "see Function.deprecated for the message-string
#: convention"; ``Param.default``/``TypeField.default`` are documented
#: "verbatim, value not preserved"), matched by name alone rather than
#: per-dataclass, since the walk in ``_collect_strings``/
#: ``_walk_rewrite_strings`` is itself dataclass-agnostic. ``Variable.value``
#: (its compile-time constant initializer, "if known", model.py's own
#: docstring) is the identical payload shape -- added after the same
#: reachable-corruption pattern was found on it too (Codex review, fresh
#: evidence). ``source_location``/``source_header`` (ADR-015 provenance --
#: a filesystem path, optionally with ``:line:col`` appended, never a C++
#: type/name spelling) are the same shape again: a legal path containing
#: marker-shaped text of its own (``/tmp/(lambda:a.h:1:2)``) was rewritten
#: even for a snapshot with no real closure at all, corrupting persisted
#: declaration provenance and, transitively, any later header-origin/
#: dependency-scoping decision that reads it (Codex review, fresh evidence).
_PAYLOAD_FIELD_EXCLUSIONS: frozenset[str] = frozenset(
    {
        "deprecated",
        "default",
        "value",
        "source_location",
        "source_header",
        # T9 (duplication-and-convergence-assessment Phase 6 item 4):
        # `model.fact.Fact[T]`'s own `producer` field names a backend
        # (``"pdb"``/``"dwarf"``/``"castxml"``/...), never identity-bearing
        # C++ spelling or a filesystem path -- the same shape as
        # `deprecated`/`default` above, not the `value` field this walk
        # exists to rewrite for a `Fact[str]` sibling. Excluded here, same
        # as those, so a producer string coincidentally shaped like a
        # closure marker is never rewritten (Codex review, PR #1075: this
        # field's addition made both structural `Fact` recognizers below
        # stop matching at all until their own field-name sets were
        # updated too).
        "producer",
    }
)


#: Per-type answer to "which fields does :func:`_collect_strings` visit on
#: an instance of this type": a tuple of field names for a dataclass type,
#: ``None`` for any other type. Every input to that answer -- the type's own
#: dataclass fields, :data:`_PAYLOAD_FIELD_EXCLUSIONS`, the ``Fact`` shape --
#: is fixed per type, so it is computed once rather than on every one of the
#: (up to millions of) instances a real snapshot walk reaches. A ``dict``
#: keyed by the type, not an ``lru_cache``: an unbounded cache is right for a
#: key set that is exactly the program's dataclass types, and a hit is one
#: dict lookup.
_COLLECT_PLAN: dict[type, tuple[str, ...] | None] = {}


def _collect_plan(tp: type) -> tuple[str, ...] | None:
    plan = _COLLECT_PLAN.get(tp, _MISSING)
    if plan is not _MISSING:
        return plan  # type: ignore[return-value]
    if not _dataclasses.is_dataclass(tp):
        _COLLECT_PLAN[tp] = None
        return None
    fields = _dataclasses.fields(tp)
    # ADR-063 Phase 5: a `model.fact.Fact[T]`'s own `status` field is a
    # plain `enum.Enum`, structurally never a string, and skipping it is
    # what keeps this walk's "cheap no-op" common case cheap (real PR #982
    # perf-gate regression, ~2x on the serialize scenario, without it).
    # Recognized structurally (this module is import-free): a class
    # literally named "Fact" with exactly this field shape.
    is_fact = tp.__name__ == "Fact" and {f.name for f in fields} == {
        "status",
        "value",
        "diagnostics",
        "producer",
    }
    computed = tuple(
        f.name
        for f in fields
        if f.name not in _PAYLOAD_FIELD_EXCLUSIONS
        and not _legacy_sibling_is_payload_excluded(f.name)
        and not (is_fact and f.name == "status")
    )
    _COLLECT_PLAN[tp] = computed
    return computed


_MISSING = object()


def _collect_strings(value: object, out: list[str]) -> None:
    """Append every ``str`` reachable from *value* to *out*, recursing
    through dataclasses, lists/tuples, and dicts (keys and values) --
    except a field named in :data:`_PAYLOAD_FIELD_EXCLUSIONS`.

    A ``(str, Enum)`` member (e.g. a ``BuildMode`` enum -- this codebase's
    own established shape, see ``serialization.py``) is excluded from the
    plain-``str`` case even though ``isinstance(x, str)`` is true for one:
    treating it as ordinary text here is harmless for *collection*, but the
    identical check in :func:`_walk_rewrite_strings` below must not, so both
    stay symmetric rather than silently diverging on what counts as a string.

    Which fields a dataclass contributes is decided once per type
    (:func:`_collect_plan`); the checks per node are otherwise unchanged. A
    ``type`` object itself is never walked as an instance -- the plan is
    looked up on ``type(value)``, and a class's metaclass is not a
    dataclass.
    """
    tp = type(value)
    if tp is str:
        out.append(value)  # type: ignore[arg-type]
        return
    if isinstance(value, str):
        if not isinstance(value, _Enum):
            out.append(value)
        return
    plan = _collect_plan(tp)
    if plan is not None:
        for name in plan:
            _collect_strings(getattr(value, name), out)
    elif tp is list or tp is tuple or isinstance(value, (list, tuple)):
        for item in value:  # type: ignore[attr-defined]
            _collect_strings(item, out)
    elif isinstance(value, _Mapping):
        for k, v in value.items():
            if isinstance(k, str) and not isinstance(k, _Enum):
                out.append(k)
            elif _dataclasses.is_dataclass(k) and not isinstance(k, type):
                # ADR-063 Phase 6 (second slice, Codex review): a dict key
                # can itself be a dataclass carrying identity-bearing text
                # (`SemanticIR.occurrences`'s `OccurrenceId` key wraps an
                # `EntityId` whose `leaf_name`/`extra` can embed the exact
                # same closure/anonymous-marker spelling `types`/`enums`
                # carry as plain field values) -- recursing here is what
                # lets the cheap "does anything embed a marker at all"
                # check below actually see a marker that lives only in a
                # key, not any reachable value.
                _collect_strings(k, out)
            _collect_strings(v, out)


def _legacy_sibling_is_payload_excluded(field_name: str | None) -> bool:
    """Whether *field_name* (a ``<x>_fact`` sibling) describes the same
    payload its own legacy field ``<x>`` does, and that legacy field is
    itself listed in :data:`_PAYLOAD_FIELD_EXCLUSIONS`.

    ``source_header_fact`` must be excluded exactly like ``source_header``
    is -- a filesystem path, never identity-bearing text -- while
    ``qualified_name_fact`` must not be, matching ``qualified_name``'s own
    non-exclusion (Codex review, fresh evidence: a real closure marker and
    a legal source-header path can coincidentally embed the identical
    normalized marker text, e.g. a type spelling ``(lambda:x.h:5:1)``
    alongside a path ``/tmp/(lambda:x.h:5:1)/api.h`` -- without this check,
    the earlier ``is_fact_value_field`` override rewrote every reachable
    ``Fact[...]``'s ``value`` unconditionally, including
    ``source_header_fact``, corrupting real provenance the legacy
    ``source_header`` field itself was correctly left untouched).
    """
    if field_name is None or not field_name.endswith("_fact"):
        return False
    return field_name[: -len("_fact")] in _PAYLOAD_FIELD_EXCLUSIONS


#: Exact leaf types that can hold no string -- checked by identity before
#: any plan lookup, since they are most of the nodes a snapshot walk visits.
_SCALAR_TYPES = frozenset({int, float, bool, type(None)})

#: Per-type answer to "how does :func:`_walk_rewrite_strings` treat a
#: dataclass of this type": ``(frozen, Fact-shaped, ((field, excluded,
#: init), ...))``. Every input is fixed per type, and computing it per
#: *instance* (``dataclasses.fields`` plus a set build) was most of the
#: walk's own cost on a real snapshot.
_WALK_PLAN: dict[type, tuple[bool, bool, tuple[tuple[str, bool, bool], ...]]] = {}


def _walk_plan(tp: type) -> tuple[bool, bool, tuple[tuple[str, bool, bool], ...]]:
    plan = _WALK_PLAN.get(tp)
    if plan is None:
        params = getattr(tp, "__dataclass_params__", None)
        is_frozen = bool(getattr(params, "frozen", False))
        fields = _dataclasses.fields(tp)
        is_fact_shape = (
            tp.__name__ == "Fact"
            and is_frozen
            and {f.name for f in fields}
            == {"status", "value", "diagnostics", "producer"}
        )
        plan = (
            is_frozen,
            is_fact_shape,
            tuple(
                (f.name, f.name in _PAYLOAD_FIELD_EXCLUSIONS, f.init) for f in fields
            ),
        )
        _WALK_PLAN[tp] = plan
    return plan


def _walk_rewrite_strings(
    value: object, rewrite: _Callable[[str], str], *, field_name: str | None = None
) -> object:
    """Rewrite every ``str`` reachable from *value* via ``rewrite(s)``,
    mutating dataclasses/lists/dicts in place where possible -- except a
    field named in :data:`_PAYLOAD_FIELD_EXCLUSIONS`. Returns the (possibly
    new) value -- a bare ``str`` can't be mutated in place.

    ``field_name`` is the dataclass field name this call is processing the
    value *of* (``None`` for a call with no single owning field -- the
    top-level call, or a list/dict element one level removed from its own
    field) -- propagated through container recursion so a ``Fact[...]``
    reached via a payload-excluded ``<x>_fact`` sibling (e.g.
    ``source_header_fact``) is recognized as such once inside it; see
    :func:`_legacy_sibling_is_payload_excluded`.

    A **frozen** dataclass is rebuilt via ``dataclasses.replace`` rather
    than mutated: ``setattr`` on one raises ``FrozenInstanceError``
    outright, so this walk would crash the whole dump the moment any
    reachable model field held one. That is not hypothetical -- ADR-063
    Phase 2's ``entity_id`` carrier (a frozen ``model.identity.EntityId``,
    itself holding a tuple of frozen scope segments) is reachable from
    ``functions``/``variables``/``types``/``enums``, all four of which
    ``qualified_name_segments._LAMBDA_IDENTITY_FIELDS`` walks. Rebuilding is
    also the right *behaviour*, not merely a way to avoid the exception: a
    closure marker that survives unrewritten inside an identity carrier
    would leave that carrier keyed on the raw ``:line:col`` spelling this
    whole function exists to remove, i.e. path/line-tainted identity next to
    a normalized one. Only ``init=True`` fields can be handed to
    ``replace``; a changed ``init=False`` field on a frozen dataclass is
    instead applied via ``object.__setattr__`` -- the same escape hatch a
    frozen dataclass's own ``__post_init__`` uses to set a derived field,
    and the established convention elsewhere in this codebase for the
    identical need (see ``compatibility_evaluation_config.py``) -- applied
    AFTER ``replace`` rebuilds the ``init=True`` fields, onto the
    freshly-rebuilt object rather than the original, so a rewrite touching
    both kinds of field in one dataclass lands on the object this function
    actually returns (Codex review, PR #943): a reachable ``init=False``
    field can itself hold a closure marker (e.g. one populated from a
    rewritten ``init=True`` field inside ``__post_init__``), and silently
    discarding its rewrite would leave that field pointing at stale,
    path/line-tainted content even though the dataclass it belongs to was
    otherwise correctly rebuilt.
    """
    if type(value) in _SCALAR_TYPES:
        return value
    if isinstance(value, str) and not isinstance(value, _Enum):
        return rewrite(value)
    if _dataclasses.is_dataclass(value) and not isinstance(value, type):
        is_frozen, is_fact_shape, plan = _walk_plan(type(value))
        # ADR-063 Phase 5 (Codex review): `_PAYLOAD_FIELD_EXCLUSIONS`'s
        # "value" entry exists for `Variable.value` (a compile-time
        # constant, not identity-bearing text) — but `model.fact.Fact[T]`'s
        # own payload field is *also* named `value`, and a `Fact[str]`
        # sibling (`qualified_name_fact`/`source_header_fact`) legitimately
        # wraps the exact identity spelling this walk exists to renumber.
        # Recognized structurally, not by importing `Fact` (this module is
        # deliberately import-free) -- a class literally named "Fact" with
        # this shape is close enough that a false positive would need a
        # coincidentally-identical, unrelated type. Without this, a
        # closure-marker-embedded qualified_name/source_header gets
        # renumbered on the legacy field but left stale inside its own
        # Fact sibling, persisting two conflicting spellings.
        is_fact_value_field = is_fact_shape and not _legacy_sibling_is_payload_excluded(
            field_name
        )
        replacements: dict[str, object] = {}
        frozen_field_updates: dict[str, object] = {}
        for name, excluded, init in plan:
            if excluded and not (is_fact_value_field and name == "value"):
                continue
            old = getattr(value, name)
            new = _walk_rewrite_strings(old, rewrite, field_name=name)
            if new is old:
                continue
            if not is_frozen:
                setattr(value, name, new)
            elif init:
                replacements[name] = new
            else:
                frozen_field_updates[name] = new
        if replacements or frozen_field_updates:
            value = _dataclasses.replace(value, **replacements)
        for name, new in frozen_field_updates.items():
            object.__setattr__(value, name, new)
        return value
    if isinstance(value, list):
        for i, item in enumerate(value):
            new_item = _walk_rewrite_strings(item, rewrite, field_name=field_name)
            if new_item is not item:
                value[i] = new_item
        return value
    if isinstance(value, tuple):
        rewritten_items = tuple(
            _walk_rewrite_strings(item, rewrite, field_name=field_name)
            for item in value
        )
        # Named tuples such as DirectBase carry a typed interface.
        if hasattr(value, "_make"):
            return value._make(rewritten_items)
        return rewritten_items
    if isinstance(value, dict):
        rewritten: dict[object, object] = {}
        changed = False
        for k, v in value.items():
            if isinstance(k, str) and not isinstance(k, _Enum):
                new_k: object = rewrite(k)
            elif _dataclasses.is_dataclass(k) and not isinstance(k, type):
                # See the identical branch in `_collect_strings` above: a
                # dataclass key (e.g. `SemanticIR.occurrences`'s
                # `OccurrenceId`) can carry the same marker text a plain
                # field value does, and must be rebuilt the same way a
                # frozen dataclass reached via a value position already is
                # -- never left stale while its own paired value gets
                # rewritten underneath it (Codex review: exactly this gap,
                # for `semantic_ir`'s own occurrence keys).
                new_k = _walk_rewrite_strings(k, rewrite, field_name=field_name)
            else:
                new_k = k
            new_v = _walk_rewrite_strings(v, rewrite, field_name=field_name)
            rewritten[new_k] = new_v
            if new_k != k or new_v is not v:
                changed = True
        if changed:
            value.clear()
            value.update(rewritten)
        return value
    if isinstance(value, _Mapping):
        return {
            _walk_rewrite_strings(
                k, rewrite, field_name=field_name
            ): _walk_rewrite_strings(v, rewrite, field_name=field_name)
            for k, v in value.items()
        }
    return value


#: Per-type field plan for :func:`subtree_may_hold_text` -- a *superset* of
#: the fields :func:`_walk_rewrite_strings` can visit on an instance of that
#: type. Unlike :func:`_collect_plan` it keeps a ``<x>_fact`` sibling of a
#: payload-excluded field (the walk descends into it and rewrites its
#: ``diagnostics``/``producer``) and a ``Fact``'s own ``value`` (the walk
#: rewrites it for every non-excluded sibling).
_REWRITE_PLAN: dict[type, tuple[str, ...] | None] = {}


def _rewrite_plan(tp: type) -> tuple[str, ...] | None:
    plan = _REWRITE_PLAN.get(tp, _MISSING)
    if plan is not _MISSING:
        return plan  # type: ignore[return-value]
    if not _dataclasses.is_dataclass(tp):
        _REWRITE_PLAN[tp] = None
        return None
    fields = _dataclasses.fields(tp)
    is_fact = tp.__name__ == "Fact" and {f.name for f in fields} == {
        "status",
        "value",
        "diagnostics",
        "producer",
    }
    computed = tuple(
        f.name
        for f in fields
        if (f.name not in _PAYLOAD_FIELD_EXCLUSIONS or (is_fact and f.name == "value"))
        and not (is_fact and f.name == "status")
    )
    _REWRITE_PLAN[tp] = computed
    return computed


#: Per-type ``((field, also_collected), ...)`` for :func:`collect_and_flag`:
#: the :func:`_rewrite_plan` fields, each marked with whether
#: :func:`_collect_plan` visits it too. ``None`` for a non-dataclass type.
_FLAG_PLAN: dict[type, tuple[tuple[str, bool], ...] | None] = {}


def _flag_plan(tp: type) -> tuple[tuple[str, bool], ...] | None:
    plan = _FLAG_PLAN.get(tp, _MISSING)
    if plan is _MISSING:
        rewrite = _rewrite_plan(tp)
        collected = set(_collect_plan(tp) or ())
        plan = (
            None
            if rewrite is None
            else tuple((name, name in collected) for name in rewrite)
        )
        _FLAG_PLAN[tp] = plan
    return plan  # type: ignore[return-value]


def collect_and_flag(
    value: object, out: list[str], pred: _Callable[[str], bool], *, collect: bool = True
) -> bool:
    """:func:`_collect_strings` and a rewrite prefilter in one traversal.

    Appends to *out* exactly what ``_collect_strings(value, out)`` would
    (nothing when *collect* is false), and returns whether any string
    :func:`_walk_rewrite_strings` could hand its ``rewrite`` callback under
    *value* satisfies *pred*. The second answer is conservative -- it visits
    a superset of the walk's strings (:func:`_rewrite_plan`), which is wider
    than the collection's -- so ``False`` proves the walk would leave
    *value* unchanged for any ``rewrite`` that is the identity on strings
    failing *pred*. One traversal instead of two because on a real snapshot
    each walk is millions of nodes.
    """
    tp = type(value)
    if tp is str:
        if collect:
            out.append(value)  # type: ignore[arg-type]
        return pred(value)  # type: ignore[arg-type]
    if tp in _SCALAR_TYPES:
        return False
    if isinstance(value, str):
        if isinstance(value, _Enum):
            return False
        if collect:
            out.append(value)
        return pred(value)
    fields = _FLAG_PLAN.get(tp, _MISSING)
    if fields is _MISSING:
        fields = _flag_plan(tp)
    if fields is not None:
        return _flag_fields(value, fields, out, pred, collect)  # type: ignore[arg-type]
    hit = False
    if tp is list or tp is tuple or isinstance(value, (list, tuple)):
        for item in value:  # type: ignore[attr-defined]
            if collect_and_flag(item, out, pred, collect=collect):
                hit = True
    elif isinstance(value, _Mapping):
        for k, v in value.items():
            key_collected = collect and (
                (isinstance(k, str) and not isinstance(k, _Enum))
                or (_dataclasses.is_dataclass(k) and not isinstance(k, type))
            )
            if collect_and_flag(k, out, pred, collect=key_collected):
                hit = True
            if collect_and_flag(v, out, pred, collect=collect):
                hit = True
    return hit


#: Per-type node classification for :func:`_flag_fields`: ``_STR`` for an
#: exact ``str``, ``_LEAF`` for a type :func:`collect_and_flag` always
#: answers ``False`` for without collecting anything (a scalar, or an enum
#: that is not itself a dataclass/sequence/mapping -- a ``(str, Enum)``
#: member included, which it deliberately does not treat as text),
#: ``_OTHER`` otherwise. All truthy, so a lookup can fall back with ``or``.
_STR, _LEAF, _OTHER = 1, 2, 3
_NODE_KIND: dict[type, int] = {str: _STR}
_BUILTIN_CONTAINERS = frozenset({tuple, list, dict})


def _node_kind(tp: type) -> int:
    leaf = tp in _SCALAR_TYPES or (
        issubclass(tp, _Enum)
        and _flag_plan(tp) is None
        and not issubclass(tp, (list, tuple, _Mapping))
    )
    kind = _NODE_KIND[tp] = _LEAF if leaf else _OTHER
    return kind


def _flag_fields(
    value: object,
    fields: tuple[tuple[str, bool], ...],
    out: list[str],
    pred: _Callable[[str], bool],
    collect: bool,
    hit: bool = False,
    expand: bool = True,
) -> bool:
    """:func:`collect_and_flag` over a dataclass instance's *fields*,
    returning *hit* or'ed with its own flag.

    Identical result (same strings, same order, same flag) with fewer calls:
    a leaf field is answered inline, and -- one level deep, *expand* -- so
    is each field of a nested dataclass (a ``Fact`` is the bulk of a real
    snapshot's nodes, ~42 per function) rather than each costing a
    recursive :func:`collect_and_flag` call. Anything else recurses exactly
    as before.
    """
    for name, collected in fields:
        keep = collect and collected
        child = getattr(value, name)
        ctp = type(child)
        kind = _NODE_KIND.get(ctp) or _node_kind(ctp)
        if kind == _STR:
            if keep:
                out.append(child)
            if not hit and pred(child):
                hit = True
            continue
        # An empty built-in container (a ``Fact``'s ``diagnostics``, on nearly
        # every node) holds nothing to collect or to flag.
        if kind == _LEAF or (ctp in _BUILTIN_CONTAINERS and not child):
            continue
        sub = _FLAG_PLAN.get(ctp, _MISSING) if expand else None
        if sub is _MISSING:
            sub = _flag_plan(ctp)
        if sub is not None:
            hit = _flag_fields(child, sub, out, pred, keep, hit, expand=False)  # type: ignore[arg-type]
        elif collect_and_flag(child, out, pred, collect=keep):
            hit = True
    return hit
