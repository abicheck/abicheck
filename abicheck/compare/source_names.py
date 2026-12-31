# SPDX-License-Identifier: Apache-2.0
"""Compare the source-only names of two header snapshots.

Reads ``AbiSnapshot.cxx_source_names`` (``model/source_name_table``): what a
caller can spell that no function, type or typedef record carries. A side that
did not model the table (``None``) proves nothing, so nothing is reported.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Set
from functools import partial
from typing import TYPE_CHECKING

from ..demangle import demangle_batch
from ..detector_registry import registry
from ..model import castxml_source_contract as native_keys, source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.source_name_table import CONSTRUCTOR, Member, family_rows
from .aggregate_loss import aggregate_losses
from .class_template_changes import (
    class_template_changes,
    pattern_types,
    template_parameter_changes,
    without_stated_friends,
)
from .constant_variables import constant_expression_losses
from .declaration_equality import renamer, same_function
from .diagnostic_attributes import grade_lost_attributes
from .function_evaluation import evaluation_changes
from .inline_namespace_findings import unstated_short_name_changes
from .member_replacement import MemberReplacement
from .offered_names import predefined_operator
from .overload_ambiguity import callable_key
from .pattern_member_types import PatternAliases
from .rebuilt_selection import (
    added_function_specializations,
    added_template_list_constructors,
)
from .retargeted_template_use import (
    instance_unmatched,
    is_template_instance,
    unresolved_alias_use,
)
from .scope_names import finding, narrowed_member_classes, withdrawn_friends
from .source_name_side import SourceNameSide
from .special_members import lost_special_members
from .specialization_aliases import specialized_aliases
from .template_declarations import (
    body_changes,
    record_name,
    template_additions,
)
from .template_functions import (
    OverloadContext,
    Signature,
    template_function_changes,
)
from .template_heads import function_heads
from .template_layouts import template_pattern
from .template_overloads import template_overload_changes
from .typedef_attributes import typedef_attribute_changes

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function
    from ..model.change import Change


def _spelled(member: Member) -> str:
    _, owner, name, params, _, _ = member
    leaf = owner.rsplit("::", 1)[-1] if name == CONSTRUCTOR else name
    return f"{owner}::{leaf}{params}" if owner else f"{leaf}{params}"


def _listed(members: list[Member]) -> str:
    return ", ".join(_spelled(m) for m in members)


def _survives(member: Member, old: SourceNameSide, new: SourceNameSide) -> bool:
    """Whether the member itself is still declared (its own removal or
    signature change is another detector's finding)."""
    kind, owner, name, _, symbol, _ = member
    if kind == "function" and name != CONSTRUCTOR:
        pattern = f"{keys.TEMPLATE_FUNCTION}{owner}::{name}"
        return (
            not symbol
            or symbol in new.functions
            # The headers need not name an instance of a class template.
            or (pattern in old.table and old.table[pattern] == new.table.get(pattern))
        )
    return not owner or kind == "variable" or owner in new.types or kind == "type"


def _class_using_losses(
    name: str,
    value: str,
    old: SourceNameSide,
    new: SourceNameSide,
    replacement: MemberReplacement,
) -> list[Member]:
    """The members *name*'s using-declaration exposed that lookup no longer
    finds through the class."""
    owner, _, leaf = name.rpartition("::")
    kept = keys.decode_members(new.table.get(keys.USING + name))
    own = keys.decode_strings(new.table.get(keys.OWN + name))
    hidden = keys.decode_members(new.table.get(keys.HIDDEN + name))
    nonpublic = keys.decode_strings(new.table.get(keys.NONPUBLIC_BASES + owner))
    lost = []
    for member in sorted(keys.decode_members(value)):
        if any(m[:4] == member[:4] for m in kept) or not _survives(member, old, new):
            continue
        served = replacement.serves(name, member)
        if served:
            continue
        if member[0] == "function" and member[3] in own:
            if served is False:
                lost.append(member)
            continue
        if new.left_base(owner, member[1]):
            # Neither the declaration nor inheritance finds the member now.
            lost.append(member)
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
        # A using-declaration of another class's function with these parameters
        # replaces it, which ``MemberReplacement`` judges.
        own = {m[3] for m in known if m[0] == "function"} | set(
            keys.decode_strings(old.table.get(keys.OWN + name))
        )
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


def _using_declarations(
    old: SourceNameSide, new: SourceNameSide, replacement: MemberReplacement
) -> Iterator[Change]:
    after = new.rows(keys.USING)
    for name, value in sorted(old.rows(keys.USING).items()):
        owner, _, leaf = name.rpartition("::")
        if owner in old.types:
            if owner not in new.types:
                continue
            lost = _class_using_losses(name, value, old, new, replacement)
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
        owner, _, leaf = name.rpartition("::")
        if not old.callables.get(name) and not (
            owner in old.types
            and predefined_operator(leaf, signature.removeprefix(name))
        ):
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


def _nodiscard_types(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    """One finding for each type, not for each function that returns it."""
    if any(
        keys.NODISCARD_TYPES_MODELLED not in keys.attribute_vocabulary(side.table)
        for side in (old, new)
    ):
        return
    before, after = (side.rows(keys.NODISCARD_TYPE).keys() for side in (old, new))
    for name in sorted(before ^ after):
        if not all(
            side.declares(name)
            or name in side.enums
            or keys.TEMPLATE_CLASS + name in side.table
            for side in (old, new)
        ):
            continue
        gained = name in after
        verb, effect = (
            ("became", "a caller that drops one it is given gets a warning")
            if gained
            else ("is no longer", "a dropped one gets no warning")
        )
        change = finding(
            ChangeKind.FUNC_CONTRACT_ATTRIBUTE_ADDED
            if gained
            else ChangeKind.FUNC_CONTRACT_ATTRIBUTE_REMOVED,
            name,
            f"{name} {verb} [[nodiscard]]: {effect}",
            None if gained else "nodiscard",
            "nodiscard" if gained else None,
        )
        yield change if gained else grade_lost_attributes(change, {"nodiscard"})


def _read(side: SourceNameSide, name: str, signature: Signature) -> Signature:
    """*signature* of the function *name*, the aliases of *side* read through."""
    owner = name.rpartition("::")[0]
    return Signature(
        side.aliases.result(signature.result, owner),
        tuple(side.aliases.parameter(p, owner) for p in signature.parameters),
        signature.qualifiers,
    )


def _inherited(name: str, family: str, new: SourceNameSide) -> bool:
    """Whether a class template's member moved to one of its bases."""
    owner, _, leaf = name.rpartition("::")
    if leaf == CONSTRUCTOR:
        return False
    # A base has only its template's name here, so ``Pack<T, Ts...>``, which
    # derives from ``Pack<Ts...>``, leads back to itself.
    queued = [owner]
    seen = {owner}
    while queued:
        owner = queued.pop()
        raw = new.table.get(keys.TEMPLATE_CLASS + owner)
        if raw is None:
            continue
        scope = owner.rpartition("::")[0]
        for spelled in template_pattern(raw)[0]:
            base = spelled.partition("<")[0]
            for candidate in {base, f"{scope}::{base}" if scope else base} - seen:
                member = f"{candidate}::{leaf}"
                if family + member in new.table or new.declares(member):
                    return True
                seen.add(candidate)
                queued.append(candidate)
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


def _still_named(name: str, new: SourceNameSide) -> bool:
    """Whether a class template's name has another declaration.

    A using-declaration is none: ``compare/retained_names`` decides whether the
    template it reaches is the same one, and grades the removal by that."""
    return (
        name in new.typedefs
        or name in new.callables
        or keys.TEMPLATE_ALIAS + name in new.table
        or _inherited(name, keys.TEMPLATE_CLASS, new)
        or _inherited(name, keys.TEMPLATE_ALIAS, new)
    )


def _plain_overloads(side: SourceNameSide, name: str) -> list[Signature]:
    """The functions called *name* that are no templates."""
    return [
        Signature(
            f.return_type,
            tuple(p.type + ("=" if p.default is not None else "") for p in f.params),
            "",
        )
        for f in side.functions.values()
        if callable_key(f) == name and not is_template_instance(f)
    ]


def _alias_targets(
    old: SourceNameSide, new: SourceNameSide, gone: Set[str]
) -> Iterator[tuple[str, str, str | None]]:
    """``(name, old target, new target or None)`` of each changed alias."""
    aliases = new.rows(keys.TEMPLATE_ALIAS)
    for name, target in sorted(old.rows(keys.TEMPLATE_ALIAS).items()):
        current = aliases.get(name)
        scope = name.rpartition("::")[0]
        if scope in gone or (
            current is not None
            and pattern_types(old).same(target, pattern_types(new), current, scope)
        ):
            continue
        if current is None and (
            new.declares(name) or _inherited(name, keys.TEMPLATE_ALIAS, new)
        ):
            continue
        yield name, target, current
    yield from specialized_aliases(old.table, new.table)


def _template_aliases(
    old: SourceNameSide, new: SourceNameSide, gone: Set[str]
) -> Iterator[Change]:
    for name, target, current in _alias_targets(old, new, gone):
        if current is None:
            yield finding(
                ChangeKind.TYPEDEF_REMOVED,
                name,
                f"Alias {name} was removed",
                target,
                None,
            )
            continue
        change = finding(
            ChangeKind.TYPEDEF_BASE_CHANGED,
            name,
            f"Alias {name} changed its target: {target} -> {current}",
            target,
            current,
        )
        if (use := unresolved_alias_use(old, new, name)) is None:
            change.effective_verdict = Verdict.API_BREAK
            change.modulation_rule = "typedef_base_changed.template_pattern"
            change.modulation_reason = (
                "An alias of a template is no part of a binary, and no "
                "declaration of the library leaves a use of it unresolved."
            )
        else:
            change.description += f"; {use} is declared with it"
        yield change


def _templates(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    if any(keys.TEMPLATES_MODELLED not in side.table for side in (old, new)):
        return
    definitions = list(
        class_template_changes(old, new, lambda name: _still_named(name, new))
    )
    yield from definitions
    rest = without_stated_friends(definitions, old.table)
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
        current = functions.get(name)
        yield from template_function_changes(
            name,
            rest(name, value),
            None if current is None else rest(name, current),
            OverloadContext(
                (old.template_defaults, new.template_defaults),
                (
                    function_heads(old.table.get(keys.TEMPLATE_HEAD + name)),
                    function_heads(new.table.get(keys.TEMPLATE_HEAD + name)),
                ),
                partial(instance_unmatched, old, new, name),
                partial(_plain_overloads, old, name),
                (partial(_read, old, name), partial(_read, new, name)),
            ),
        )
    recorded = frozenset(map(record_name, new.functions.values()))
    yield from template_parameter_changes(old, new, recorded)
    yield from _template_aliases(old, new, gone)
    yield from template_additions(old, new)
    if all(keys.SPECIALIZATIONS_MODELLED in side.table for side in (old, new)):
        yield from body_changes(old, new)
        yield from added_function_specializations(old.table, new.table)
        yield from added_template_list_constructors(old.table, new.table)


def _special_members(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    listed = old.implicit_members or new.implicit_members
    if not listed:
        for family in (keys.SPECIAL_MEMBERS, keys.HANDED_OUT_MEMBERS):
            yield from lost_special_members(
                old.rows(family), new.rows(family), new.table
            )
    # Where a backend lists implicit members, an instance shows what it lost.
    shown = {name.partition("<")[0] for name in old.types if "<" in name and listed}
    before, after = (side.rows(keys.TEMPLATE_SPECIAL_MEMBERS) for side in (old, new))
    yield from lost_special_members(
        {name: row for name, row in before.items() if name not in shown},
        after,
        new.table,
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
        template_defaults=snapshot.cxx_template_defaults,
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
        *_using_declarations(before, after, MemberReplacement(old, new)),
        *_gained_overloads(before, after),
        *unstated_short_name_changes(old, new),
        *withdrawn_friends(before, after),
        *narrowed_member_classes(before, after),
        *_namespace_aliases(before, after),
        *_hidden_members(before, after),
        *_deleted_overloads(before, after),
        *_thread_locals(before, after),
        *_attributes(before, after),
        *_nodiscard_types(before, after),
        *typedef_attribute_changes(before, after),
        *_templates(before, after),
        *template_overload_changes(before.table, after.table),
        *_variable_templates(before, after),
        *_special_members(before, after),
        *aggregate_losses(before.table, after.table, after.types),
        *evaluation_changes(old, new),
        *constant_expression_losses(
            before.rows(keys.CONSTANT_VARIABLE),
            after.rows(keys.CONSTANT_VARIABLE),
            {e.qualified_name or e.name for e in new.declarations.enums},
        ),
    ]
