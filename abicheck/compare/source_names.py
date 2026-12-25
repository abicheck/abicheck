# SPDX-License-Identifier: Apache-2.0
"""Compare the source-only names of two header snapshots.

Reads ``AbiSnapshot.cxx_source_names`` (``model/source_name_table``): what a
caller can spell that no function, type or typedef record carries. A side that
did not model the table (``None``) proves nothing, so nothing is reported.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING

from ..demangle import demangle_batch
from ..detector_registry import registry
from ..model import castxml_source_contract as native_keys, source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.source_name_table import CONSTRUCTOR, Member, family_rows
from .declaration_equality import renamer, same_function
from .diagnostic_attributes import grade_lost_attributes
from .overload_ambiguity import callable_key
from .pattern_member_types import PatternAliases, unqualified
from .scope_names import finding, narrowed_member_classes, withdrawn_friends
from .short_names import short_name_changes
from .source_name_side import SourceNameSide
from .special_members import lost_special_members
from .template_declarations import (
    body_changes,
    incomparable_classes,
    parameter_changes,
    specialization_changes,
    template_additions,
)

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function
    from ..model.change import Change


def _spelled(member: Member) -> str:
    _, owner, name, params, _, _ = member
    leaf = owner.rsplit("::", 1)[-1] if name == CONSTRUCTOR else name
    return f"{owner}::{leaf}{params}" if owner else f"{leaf}{params}"


def _listed(members: list[Member]) -> str:
    return ", ".join(_spelled(m) for m in members)


def _survives(member: Member, new: SourceNameSide) -> bool:
    """Whether the member itself is still declared (its own removal or
    signature change is another detector's finding)."""
    kind, owner, name, _, symbol, _ = member
    if kind == "function" and name != CONSTRUCTOR:
        return not symbol or symbol in new.functions
    return not owner or kind == "variable" or owner in new.types or kind == "type"


def _class_using_losses(name: str, value: str, new: SourceNameSide) -> list[Member]:
    """The members *name*'s using-declaration exposed that lookup no longer
    finds through the class."""
    owner, _, leaf = name.rpartition("::")
    kept = keys.decode_members(new.table.get(keys.USING + name))
    own = keys.decode_strings(new.table.get(keys.OWN + name))
    hidden = keys.decode_members(new.table.get(keys.HIDDEN + name))
    nonpublic = keys.decode_strings(new.table.get(keys.NONPUBLIC_BASES + owner))
    lost = []
    for member in sorted(keys.decode_members(value)):
        if member in kept or not _survives(member, new):
            continue
        if member[0] == "function" and member[3] in own:
            continue
        if any(m[:4] == member[:4] for m in kept):
            continue
        if (
            leaf == CONSTRUCTOR
            or member in hidden
            or member[5] != "public"
            or any(
                new.derives(base, member[1]) or base == member[1] for base in nonpublic
            )
        ):
            lost.append(member)
    return lost


def _gained_overloads(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    """Functions a new using-declaration adds to a name that already found
    others: a call can now select one of them."""
    before = old.rows(keys.USING)
    for name, value in sorted(new.rows(keys.USING).items()):
        offered = old.callables.get(name) and new.callables.get(name)
        if not (offered or name in before):
            continue
        known = {m[:4] for m in keys.decode_members(before.get(name))}
        own = keys.decode_strings(old.table.get(keys.OWN + name))
        gained = [
            m
            for m in sorted(keys.decode_members(value))
            if m[0] == "function"
            and m[:4] not in known
            and m[3] not in own
            # Another overload of a function's own scope is reported there.
            and (offered or m[1] not in {k[1] for k in known})
        ]
        if gained:
            yield finding(
                ChangeKind.OVERLOAD_ADDED,
                name,
                f"{name} gained the overloads {_listed(gained)} through a "
                "using-declaration: a call can select one of them",
                None,
                _listed(gained),
            )


def _using_declarations(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    after = new.rows(keys.USING)
    for name, value in sorted(old.rows(keys.USING).items()):
        owner, _, leaf = name.rpartition("::")
        if owner in old.types:
            if owner not in new.types:
                continue
            lost = _class_using_losses(name, value, new)
        else:
            if new.declares(name):
                continue
            # ``std_reexport_removed`` owns these. The member's own owner does
            # not tell: ``std::abs`` is the C library's ``::abs``.
            if new.std_reexports is not None and name in (old.std_reexports or ()):
                continue
            named = {m[:3] for m in keys.decode_members(after.get(name))}
            lost = [
                m
                for m in sorted(keys.decode_members(value))
                # ``using std::X;`` is ``std_reexport_removed``'s.
                if m[:3] not in named and m[1].split("::")[0] != "std"
            ]
        if not lost:
            continue
        symbol = (
            f"{owner}::{owner.rsplit('::', 1)[-1]}" if leaf == CONSTRUCTOR else name
        )
        yield finding(
            ChangeKind.USING_DECLARATION_REMOVED,
            symbol,
            f"{symbol} no longer names {_listed(lost)}: the using-declaration "
            "that introduced it was removed",
            _listed(lost),
            None,
        )
    directives = new.rows(keys.USING_DIRECTIVE)
    for row in sorted(old.rows(keys.USING_DIRECTIVE).keys() - directives.keys()):
        scope, _, target = row.partition(" ")
        yield finding(
            ChangeKind.USING_DECLARATION_REMOVED,
            scope,
            f"Names of {target} can no longer be spelled through {scope}: its "
            "using-directive was removed",
            f"using namespace {target}",
            None,
        )


def _module_exports(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    """Names an importer could use that the module no longer exports.

    A name the interface no longer declares at all is another detector's
    removal."""
    after = new.rows(keys.MODULE_EXPORT)
    for name, value in sorted(old.rows(keys.MODULE_EXPORT).items()):
        module, exported = keys.module_export_state(value)
        if not exported or name not in after:
            continue
        current, still = keys.module_export_state(after[name])
        if still and current == module:
            continue
        yield finding(
            ChangeKind.MODULE_EXPORT_REMOVED,
            name,
            f"Module {module} no longer exports {name}"
            + (f": module {current} does" if still else ""),
            module,
            current if still else None,
        )


def _namespace_aliases(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    after = new.rows(keys.NAMESPACE_ALIAS)
    for alias, target in sorted(old.rows(keys.NAMESPACE_ALIAS).items()):
        current = after.get(alias)
        if current == target:
            continue
        prefix = f"{alias}::"
        if current is None and any(
            name.startswith(prefix)
            for names in (new.types, new.typedefs, new.callables)
            for name in names
        ):
            continue  # a real namespace took the alias's name
        yield finding(
            ChangeKind.NAMESPACE_ALIAS_CHANGED,
            alias,
            f"Namespace alias {alias} "
            + ("was removed" if current is None else f"now names {current}"),
            target,
            current,
        )


def _hidden_members(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    before = old.rows(keys.HIDDEN)
    for name, value in sorted(new.rows(keys.HIDDEN).items()):
        owner = name.rpartition("::")[0]
        if owner not in old.types or owner not in new.types:
            continue
        if keys.USING + name in old.table and keys.USING + name not in new.table:
            continue  # reported as the removed using-declaration
        if keys.SCOPES_MODELLED not in old.table and keys.OWN + name in old.table:
            continue  # that table left out the members hidden like for like
        known = {m[:4] for m in keys.decode_members(before.get(name))}
        own = keys.decode_strings(old.table.get(keys.OWN + name))
        offered = keys.decode_strings(new.table.get(keys.OWN + name))
        lost: list[Member] = []
        replaced: list[Member] = []
        for m in sorted(keys.decode_members(value)):
            if (
                m[0] != "function"
                or m[:4] in known
                or m[3] in own
                or m[4] not in old.functions
                or not old.derives(owner, m[1])
            ):
                continue
            base = old.functions[m[4]]
            if m[3] not in offered:
                lost.append(m)
            elif not base.is_virtual:
                served = _serves(name, base, old, new)
                (replaced if served else lost).append(m)
        if lost:
            yield finding(
                ChangeKind.BASE_MEMBER_HIDDEN,
                name,
                f"{name} now hides {_listed(lost)}: a call that resolved to the "
                "base member does not find it, or a function declared alike",
                _listed(lost),
                None,
            )
        elif replaced:
            yield _replaced_members(name, replaced)


def _serves(
    name: str, base: Function, old: SourceNameSide, new: SourceNameSide
) -> bool:
    """Whether the function *name* declares for itself takes every call that
    reached *base*: one with another result, a deleted one or one without a
    default argument does not."""
    known = callable_key(base)
    if known is None:
        return False
    candidates = [f for f in new.functions.values() if callable_key(f) == name]
    spelled = demangle_batch([base.mangled, *(f.mangled for f in candidates)])
    wanted = spelled.get(base.mangled, "").replace(f"{known}(", f"{name}(", 1)
    plain = renamer({})
    return any(
        spelled.get(f.mangled) == wanted
        and same_function(
            base, f, (old.table, new.table), plain, plain, any_dispatch=True
        )
        for f in candidates
    )


def _replaced_members(name: str, replaced: list[Member]) -> Change:
    change = finding(
        ChangeKind.BASE_MEMBER_HIDDEN,
        name,
        f"{name} now hides {_listed(replaced)} with the same parameters: a "
        "recompiled caller runs the derived function, an existing one the base's",
        _listed(replaced),
        name,
    )
    change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
    change.modulation_rule = "base_member_hidden.same_parameters"
    change.modulation_reason = (
        "Every call still compiles and every existing caller still links; only "
        "which of the two functions runs depends on the caller's build."
    )
    return change


def _deleted_overloads(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    before = old.rows(keys.DELETED)
    for signature, value in sorted(new.rows(keys.DELETED).items()):
        name, _, symbol = value.partition("\n")
        # A signature that was callable before is ``func_deleted``'s.
        if signature in before or symbol in old.functions:
            continue
        if not old.callables.get(name):
            continue
        yield finding(
            ChangeKind.DELETED_OVERLOAD_ADDED,
            signature.replace(f"::{CONSTRUCTOR}", ""),
            f"Deleted overload {signature} was added to {name}: a call that "
            "converted its arguments to another overload no longer compiles",
            None,
            f"{signature} = delete",
        )


def _tls_wrapper(symbol: str) -> str:
    encoded = symbol[2:] if symbol.startswith("_Z") else f"{len(symbol)}{symbol}"
    return f"_ZTH{encoded}"


def _thread_locals(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    after = new.rows(keys.PLAIN_TLS)
    for symbol in sorted(old.rows(keys.CONSTINIT_TLS).keys() & after.keys()):
        if _tls_wrapper(symbol) in new.exports:
            yield finding(
                ChangeKind.TLS_CONSTANT_INITIALIZATION_LOST,
                symbol,
                f"thread_local {symbol} lost constinit and now needs the dynamic "
                f"initializer {_tls_wrapper(symbol)}, which callers compiled "
                "against the constinit declaration never run",
                "constinit",
                "dynamic initialization",
            )


def _attributes(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    before, after = old.rows(keys.ATTRIBUTES), new.rows(keys.ATTRIBUTES)
    comparable = keys.attribute_vocabulary(old.table) & keys.attribute_vocabulary(
        new.table
    )
    for symbol in sorted(before.keys() | after.keys()):
        f_old, f_new = old.functions.get(symbol), new.functions.get(symbol)
        if f_old is None or f_new is None:
            continue
        # What the function records already carry is compared from them.
        compared = comparable - {
            attribute.partition("(")[0]
            for function in (f_old, f_new)
            for attribute in function.contract_attributes or ()
        }
        was, now = (
            compared.intersection(rows.get(symbol, "").split(","))
            for rows in (before, after)
        )
        for kind, tokens, verb in (
            (ChangeKind.FUNC_CONTRACT_ATTRIBUTE_ADDED, now - was, "gained"),
            (ChangeKind.FUNC_CONTRACT_ATTRIBUTE_REMOVED, was - now, "lost"),
        ):
            if not tokens:
                continue
            text = ", ".join(sorted(tokens))
            gained = verb == "gained"
            change = finding(
                kind,
                symbol,
                f"{f_new.name} {verb} contract attribute(s): {text}",
                None if gained else text,
                text if gained else None,
            )
            yield change if gained else grade_lost_attributes(change, tokens)


Signature = tuple[str, tuple[str, ...], str]


def _signatures(value: str) -> list[Signature]:
    return [(str(r), tuple(map(str, p)), str(q)) for r, p, q in json.loads(value)]


def _unpacked(old: tuple[str, ...], new: tuple[str, ...]) -> tuple[str, ...] | None:
    """*new* with its trailing pack expanded to take the arguments of *old*.

    A pack of ``P(T)...`` deduces each element by itself, so it takes any
    argument a parameter of the same form took. ``None`` when it does not.
    """
    if not new or not (last := keys.decode_parameter(new[-1])).pack:
        return new
    head, pack = new[:-1], new[-1]
    taken = old[len(head) :]
    forms = {(p.shape, p.pack) for p in map(keys.decode_parameter, taken)}
    if any(p != pack for p in taken) and forms != {(last.shape, False)}:
        return None
    return head + taken


def _accepts(old: Signature, new: Signature) -> bool:
    """Whether every call of *old* is still a call of *new*: the same types,
    with only defaulted parameters, a trailing pack or a wider qualifier added,
    or a result that is no longer ``const`` itself."""
    params = _unpacked(old[1], new[1])
    if (
        new[0] not in (old[0], unqualified(old[0]))
        or old[2] not in ("", new[2])
        or params is None
        or len(params) < len(old[1])
    ):
        return False
    return all(
        after.removesuffix("=") == before.removesuffix("=")
        and (after.endswith("=") or not before.endswith("="))
        for before, after in zip(old[1], params, strict=False)
    ) and all(extra.endswith("=") for extra in params[len(old[1]) :])


def _signature_text(name: str, signature: Signature) -> str:
    result, params, qualifiers = signature
    text = f"{name}({', '.join(p.removesuffix('=') for p in params)})"
    return " ".join(filter(None, (result, text, qualifiers)))


def _template_overload(
    name: str, old_set: list[Signature], new_set: list[Signature], constructor: bool
) -> Change | None:
    """An overload that extends no old one: it can take over an old call."""
    gained = [n for n in new_set if not any(_accepts(s, n) for s in old_set)]
    if not gained:
        return None
    text = "; ".join(_signature_text(name, s) for s in gained)
    # The address of a name with one declaration was unambiguous before.
    single = len(old_set) == 1 and not constructor
    return finding(
        ChangeKind.OVERLOAD_ADDED if single else ChangeKind.FUNC_ADDED,
        name,
        f"Template overload added to {name}: {text}",
        "; ".join(_signature_text(name, s) for s in old_set),
        text,
    )


def _read(
    signatures: list[Signature], name: str, side: SourceNameSide
) -> list[Signature]:
    """*signatures* with the aliases that *side* declares read through."""
    owner = name.rpartition("::")[0]
    return [
        (
            side.aliases.result(result, owner),
            tuple(side.aliases.parameter(p, owner) for p in params),
            qualifiers,
        )
        for result, params, qualifiers in signatures
    ]


def _template_function(
    name: str, before: str, after: str | None, old: SourceNameSide, new: SourceNameSide
) -> Change | None:
    old_set, new_set = _signatures(before), _signatures(after or "[]")
    lost = [s for s in old_set if not any(_accepts(s, n) for n in new_set)]
    if lost and new_set:
        read = _read(new_set, name, new)
        lost = [
            s
            for s, r in zip(lost, _read(lost, name, old), strict=True)
            if not any(_accepts(r, n) for n in read)
        ]
        if not lost:
            # Only the spelling differs: compare what the aliases name.
            old_set, new_set = _read(old_set, name, old), read
    display = (
        name.replace(f"::{CONSTRUCTOR}", f"::{name.split('::')[-2]}")
        if (name.endswith(CONSTRUCTOR))
        else name
    )
    if not lost:
        return _template_overload(display, old_set, new_set, name != display)
    gained = [n for n in new_set if n not in old_set]
    was = "; ".join(_signature_text(display, s) for s in lost)
    if not gained:
        return finding(
            ChangeKind.INLINE_FUNCTION_REMOVED,
            display,
            f"Template function {was} was removed",
            was,
            None,
        )
    now = "; ".join(_signature_text(display, s) for s in gained)
    if {s[1:] for s in lost} <= {n[1:] for n in gained}:
        # Every call still matches; only what it returns differs. The pattern
        # has no symbol of its own, so a client meets this when it compiles.
        change = finding(
            ChangeKind.FUNC_RETURN_CHANGED,
            display,
            f"Template function return type changed: {was} -> {now}",
            was,
            now,
        )
        change.effective_verdict = Verdict.API_BREAK
        change.modulation_rule = "func_return_changed.template_pattern"
        change.modulation_reason = (
            "The template itself has no library export; an exported "
            "instantiation is compared by its own symbol."
        )
        return change
    return finding(
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        display,
        f"Template function signature changed: {was} -> {now}",
        was,
        now,
    )


def _pattern(value: str) -> tuple[list[str], list[list[str]]]:
    bases, fields = json.loads(value)
    return bases, fields


def _template_layouts(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    """Pattern layouts no compared record shows: neither side holds an
    instantiation (or the pattern itself), so no layout finding exists."""
    seen = {
        (record.qualified_name or record.name).partition("<")[0]
        for side in (old, new)
        for record in side.types.values()
        if "<" in (record.qualified_name or record.name) or record.is_template_pattern
    }
    seen |= incomparable_classes(old.table, new.table)
    after = new.rows(keys.TEMPLATE_CLASS)
    for name, value in sorted(old.rows(keys.TEMPLATE_CLASS).items()):
        if name in seen or value == after.get(name):
            continue
        if name not in after:
            yield finding(
                ChangeKind.TYPE_REMOVED,
                name,
                f"Class template {name} was removed",
                name,
                None,
            )
            continue
        (old_bases, old_fields), (new_bases, new_fields) = (
            _pattern(value),
            _pattern(after[name]),
        )
        if old_bases != new_bases:
            yield finding(
                ChangeKind.TYPE_BASE_CHANGED,
                name,
                f"Base classes of class template {name} changed",
                ", ".join(old_bases) or None,
                ", ".join(new_bases) or None,
            )
        if old_fields == new_fields:
            continue
        before_types, after_types = dict(old_fields), dict(new_fields)
        kind = (
            ChangeKind.TYPE_FIELD_REMOVED
            if before_types.keys() - after_types.keys()
            else ChangeKind.TYPE_FIELD_ADDED
            if after_types.keys() - before_types.keys()
            else ChangeKind.TYPE_FIELD_TYPE_CHANGED
            if before_types != after_types
            else ChangeKind.TYPE_FIELD_OFFSET_CHANGED
        )
        yield finding(
            kind,
            name,
            f"Data members of class template {name} changed, so every "
            "specialization a caller instantiates has a new layout",
            "; ".join(f"{t} {f}" for f, t in old_fields),
            "; ".join(f"{t} {f}" for f, t in new_fields),
        )


def _inherited(name: str, family: str, new: SourceNameSide) -> bool:
    """Whether a class template's member moved to one of its bases."""
    owner, _, leaf = name.rpartition("::")
    raw = new.table.get(keys.TEMPLATE_CLASS + owner)
    if raw is None or leaf == CONSTRUCTOR:
        return False
    scope = owner.rpartition("::")[0]
    for spelled in _pattern(raw)[0]:
        base = spelled.partition("<")[0]
        for candidate in {base, f"{scope}::{base}" if scope else base}:
            member = f"{candidate}::{leaf}"
            if (
                family + member in new.table
                or new.declares(member)
                or _inherited(member, family, new)
            ):
                return True
    return False


def _selected_patterns(side: SourceNameSide, name: str) -> dict[str, str]:
    """CastXML's own record of the pattern each instance of *name* selects."""
    contracts = side.contracts
    prefix = f"{native_keys.SPECIALIZATION_PATTERN}{name}<"
    return {k: v for k, v in contracts.items() if k.startswith(prefix)}


def _reported_natively(old: SourceNameSide, new: SourceNameSide, name: str) -> bool:
    """Whether ``castxml_source_contracts`` already reports a changed pattern."""
    before, after = (_selected_patterns(side, name) for side in (old, new))
    return any(before[key] != after[key] for key in before.keys() & after.keys())


def _variable_templates(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    """The written specializations of a variable template both sides declare."""
    before, after = (side.rows(keys.TEMPLATE_VARIABLE) for side in (old, new))
    for name in sorted(before.keys() | after.keys()):
        if not all(any(v.name == name for v in side.variables) for side in (old, new)):
            continue
        if _reported_natively(old, new, name):
            continue
        was, now = (keys.decode_mapping(rows.get(name)) for rows in (before, after))
        for arguments in sorted(was.keys() | now.keys()):
            if was.get(arguments) == now.get(arguments):
                continue
            yield finding(
                ChangeKind.VARIABLE_TEMPLATE_PATTERN_CHANGED,
                f"{name}<{arguments}>",
                f"Specialization of variable template {name} for <{arguments}> changed",
                was.get(arguments),
                now.get(arguments),
            )


def _templates(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    if any(keys.TEMPLATES_MODELLED not in side.table for side in (old, new)):
        return
    yield from _template_layouts(old, new)
    old_classes, new_classes = (
        side.rows(keys.TEMPLATE_CLASS).keys() for side in (old, new)
    )
    gone = old_classes - new_classes
    functions = new.rows(keys.TEMPLATE_FUNCTION)
    for name, value in sorted(old.rows(keys.TEMPLATE_FUNCTION).items()):
        owner = name.rpartition("::")[0]
        if owner in gone or (
            name not in functions
            and (
                # An ordinary function of the name does not replace the template:
                # ``f<int>(3)`` and a call with another type are gone.
                name in new.types
                or name in new.typedefs
                or _inherited(name, keys.TEMPLATE_FUNCTION, new)
                # A closure that is gone is a change of its variable.
                or any(v.name == owner for v in old.variables)
            )
        ):
            continue
        change = _template_function(name, value, functions.get(name), old, new)
        if change is not None:
            yield change
    aliases = new.rows(keys.TEMPLATE_ALIAS)
    for name, target in sorted(old.rows(keys.TEMPLATE_ALIAS).items()):
        current = aliases.get(name)
        if current == target or name.rpartition("::")[0] in gone:
            continue
        if current is None:
            if new.declares(name) or _inherited(name, keys.TEMPLATE_ALIAS, new):
                continue
            yield finding(
                ChangeKind.TYPEDEF_REMOVED,
                name,
                f"Alias {name} was removed",
                target,
                None,
            )
        else:
            change = finding(
                ChangeKind.TYPEDEF_BASE_CHANGED,
                name,
                f"Alias {name} changed its target: {target} -> {current}",
                target,
                current,
            )
            change.effective_verdict = Verdict.API_BREAK
            change.modulation_rule = "typedef_base_changed.template_pattern"
            change.modulation_reason = (
                "An alias of a template is no part of a binary: a symbol and a "
                "record member are compared with its target substituted."
            )
            yield change
    yield from template_additions(old, new)
    if all(keys.SPECIALIZATIONS_MODELLED in side.table for side in (old, new)):
        yield from body_changes(old, new)
        yield from parameter_changes(old, new)
        yield from specialization_changes(old, new)


def _special_members(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    if old.implicit_members or new.implicit_members:
        return iter(())
    return lost_special_members(
        *(side.rows(keys.SPECIAL_MEMBERS) for side in (old, new))
    )


def _side(snapshot: AbiSnapshot, table: Mapping[str, str]) -> SourceNameSide:
    callables: dict[str, bool] = {}
    for function in snapshot.declarations.functions:
        if (name := callable_key(function)) is not None:
            callables[name] = callables.get(name, False) or not function.is_deleted
    elf = snapshot.elf
    types = {
        t.qualified_name or t.name: t for t in snapshot.declarations.types if t.name
    }
    enums = frozenset(e.qualified_name or e.name for e in snapshot.declarations.enums)
    return SourceNameSide(
        table=table,
        functions=snapshot.function_map,
        types=types,
        variables=snapshot.declarations.variables,
        enums=enums,
        declared=frozenset(
            {
                *callables,
                *types,
                *snapshot.declarations.typedefs_qualified,
                *(v.name for v in snapshot.declarations.variables),
                *enums,
                *family_rows(table, keys.TEMPLATE_CLASS),
                *family_rows(table, keys.TEMPLATE_FUNCTION),
                *family_rows(table, keys.TEMPLATE_ALIAS),
            }
        ),
        typedefs=snapshot.declarations.typedefs_qualified,
        callables=callables,
        exports=frozenset(s.name for s in elf.symbols) if elf else frozenset(),
        aliases=PatternAliases(
            snapshot.declarations.typedefs_qualified,
            table,
            [
                *(t.qualified_name or t.name for t in snapshot.declarations.types),
                *(e.qualified_name or e.name for e in snapshot.declarations.enums),
            ],
            snapshot.cxx_template_defaults,
        ),
        contracts=snapshot.castxml_source_contracts or {},
        implicit_members=any(
            f.is_compiler_generated is True for f in snapshot.declarations.functions
        ),
        std_reexports=(
            None
            if snapshot.std_reexports is None
            else frozenset(snapshot.std_reexports)
        ),
    )


@registry.detector("source_names")
def diff_source_names(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    if old.cxx_source_names is None or new.cxx_source_names is None:
        return []
    if old.cxx_source_names == new.cxx_source_names:
        return []
    before, after = _side(old, old.cxx_source_names), _side(new, new.cxx_source_names)
    return [
        *_module_exports(before, after),
        *_using_declarations(before, after),
        *_gained_overloads(before, after),
        *short_name_changes(old, new),
        *withdrawn_friends(before, after),
        *narrowed_member_classes(before, after),
        *_namespace_aliases(before, after),
        *_hidden_members(before, after),
        *_deleted_overloads(before, after),
        *_thread_locals(before, after),
        *_attributes(before, after),
        *_templates(before, after),
        *_variable_templates(before, after),
        *_special_members(before, after),
    ]
