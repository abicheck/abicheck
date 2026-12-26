# SPDX-License-Identifier: Apache-2.0
"""Compare the source-only names of two header snapshots.

Reads ``AbiSnapshot.cxx_source_names`` (``model/source_name_table``): what a
caller can spell that no function, type or typedef record carries. A side that
did not model the table (``None``) proves nothing, so nothing is reported.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model import castxml_source_contract as native_keys, source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.source_contract_evidence import public_reachability
from ..model.source_name_table import CONSTRUCTOR, Member, family_rows
from .aggregate_loss import aggregate_losses
from .constant_variables import constant_expression_losses
from .function_evaluation import evaluation_changes
from .member_replacement import MemberReplacement
from .offered_names import predefined_operator
from .overload_ambiguity import callable_key
from .pattern_types import PatternTypes
from .special_members import lost_special_members
from .template_class_patterns import (
    PatternSide,
    class_pattern_changes,
    pattern_bases,
)
from .template_head_losses import template_head_changes
from .template_signature import (
    TemplateSignature as Signature,
    accepts_every_call,
    decode_signatures,
)

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.change import Change
    from ..model.declarations import Function, Variable
    from ..model.entities import RecordType


@dataclass(frozen=True)
class _Side:
    """One snapshot's table with the declarations it is read against."""

    table: Mapping[str, str]
    functions: Mapping[str, Function]
    types: Mapping[str, RecordType]
    variables: list[Variable]
    typedefs: Mapping[str, str]
    callables: Mapping[str, bool]
    exports: frozenset[str]
    contracts: Mapping[str, str]
    #: Whether the backend recorded implicit members as functions.
    implicit_members: bool
    #: Names ``using std::X;`` declares; ``None`` when the side did not model them.
    std_reexports: frozenset[str] | None = None

    @property
    def aliases(self) -> PatternTypes:
        return PatternTypes(self.typedefs, self.types.keys(), self.table)

    def rows(self, family: str) -> dict[str, str]:
        return family_rows(self.table, family)

    def declares(self, name: str) -> bool:
        """Whether the headers declare *name* as an entity of its own."""
        return name in self.types or name in self.typedefs or name in self.callables

    def derives(self, derived: str, base: str) -> bool:
        """Whether *derived* reaches *base* through its base-class records."""
        return self._reaches(derived, base)[0]

    def left_base(self, derived: str, base: str) -> bool:
        """Whether *derived* provably no longer has *base*: every class on the
        way up is recorded and none is it."""
        reached, unknown = self._reaches(derived, base)
        return not reached and not unknown

    def _reaches(self, derived: str, base: str) -> tuple[bool, bool]:
        """Whether *base* was found, and whether a class above has no record."""
        leaf = base.partition("<")[0].rsplit("::", 1)[-1]
        seen: set[str] = set()
        pending, unknown = [derived], False
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            record = self.types.get(name)
            if record is None:
                scope = derived.rpartition("::")[0]
                record = self.types.get(f"{scope}::{name}" if scope else name)
            if record is None:
                unknown = True
                continue
            facts = (record.bases_fact, record.virtual_bases_fact)
            unknown |= any(f is None or not f.is_present for f in facts)
            for spelled in [b for f in facts if f is not None for b in f.value or ()]:
                bare = spelled.partition("<")[0]
                if bare.rsplit("::", 1)[-1] == leaf:
                    return True, unknown
                pending.append(spelled)
        return False, unknown


def _finding(
    kind: ChangeKind, symbol: str, description: str, old: str | None, new: str | None
) -> Change:
    return make_change(
        kind,
        symbol=symbol,
        name=symbol,
        description=description,
        old_value=old,
        new_value=new,
        **public_reachability(True),
    )


def _spelled(member: Member) -> str:
    _, owner, name, params, _, _ = member
    leaf = owner.rsplit("::", 1)[-1] if name == CONSTRUCTOR else name
    return f"{owner}::{leaf}{params}" if owner else f"{leaf}{params}"


def _listed(members: list[Member]) -> str:
    return ", ".join(_spelled(m) for m in members)


def _survives(member: Member, old: _Side, new: _Side) -> bool:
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
    name: str, value: str, old: _Side, new: _Side, replacement: MemberReplacement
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


def _using_declarations(
    old: _Side, new: _Side, replacement: MemberReplacement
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
        yield _finding(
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
        yield _finding(
            ChangeKind.USING_DECLARATION_REMOVED,
            scope,
            f"Names of {target} can no longer be spelled through {scope}: its "
            "using-directive was removed",
            f"using namespace {target}",
            None,
        )


def _module_exports(old: _Side, new: _Side) -> Iterator[Change]:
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
        yield _finding(
            ChangeKind.MODULE_EXPORT_REMOVED,
            name,
            f"Module {module} no longer exports {name}"
            + (f": module {current} does" if still else ""),
            module,
            current if still else None,
        )


def _namespace_aliases(old: _Side, new: _Side) -> Iterator[Change]:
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
        yield _finding(
            ChangeKind.NAMESPACE_ALIAS_CHANGED,
            alias,
            f"Namespace alias {alias} "
            + ("was removed" if current is None else f"now names {current}"),
            target,
            current,
        )


def _hidden_members(old: _Side, new: _Side) -> Iterator[Change]:
    before = old.rows(keys.HIDDEN)
    for name, value in sorted(new.rows(keys.HIDDEN).items()):
        owner = name.rpartition("::")[0]
        if owner not in old.types or owner not in new.types:
            continue
        if keys.USING + name in old.table and keys.USING + name not in new.table:
            continue  # reported as the removed using-declaration
        known = {m[:4] for m in keys.decode_members(before.get(name))}
        own = keys.decode_strings(old.table.get(keys.OWN + name))
        lost = [
            m
            for m in sorted(keys.decode_members(value))
            if m[0] == "function"
            and m[:4] not in known
            and m[3] not in own
            and m[4] in old.functions
            and old.derives(owner, m[1])
        ]
        if lost:
            yield _finding(
                ChangeKind.BASE_MEMBER_HIDDEN,
                name,
                f"{name} now hides {_listed(lost)}: a call that resolved to the "
                "base member no longer finds it",
                _listed(lost),
                None,
            )


def _deleted_overloads(old: _Side, new: _Side) -> Iterator[Change]:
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
        yield _finding(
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


def _thread_locals(old: _Side, new: _Side) -> Iterator[Change]:
    after = new.rows(keys.PLAIN_TLS)
    for symbol in sorted(old.rows(keys.CONSTINIT_TLS).keys() & after.keys()):
        if _tls_wrapper(symbol) in new.exports:
            yield _finding(
                ChangeKind.TLS_CONSTANT_INITIALIZATION_LOST,
                symbol,
                f"thread_local {symbol} lost constinit and now needs the dynamic "
                f"initializer {_tls_wrapper(symbol)}, which callers compiled "
                "against the constinit declaration never run",
                "constinit",
                "dynamic initialization",
            )


def _attributes(old: _Side, new: _Side) -> Iterator[Change]:
    before, after = old.rows(keys.ATTRIBUTES), new.rows(keys.ATTRIBUTES)
    for symbol in sorted(before.keys() | after.keys()):
        f_old, f_new = old.functions.get(symbol), new.functions.get(symbol)
        if f_old is None or f_new is None:
            continue
        # What the function records already carry is compared from them.
        carried = {
            *(f_old.contract_attributes or ()),
            *(f_new.contract_attributes or ()),
        }
        tokens_old = set(filter(None, before.get(symbol, "").split(","))) - carried
        tokens_new = set(filter(None, after.get(symbol, "").split(","))) - carried
        for kind, tokens, verb in (
            (
                ChangeKind.FUNC_CONTRACT_ATTRIBUTE_ADDED,
                tokens_new - tokens_old,
                "gained",
            ),
            (
                ChangeKind.FUNC_CONTRACT_ATTRIBUTE_REMOVED,
                tokens_old - tokens_new,
                "lost",
            ),
        ):
            if not tokens:
                continue
            text = ", ".join(sorted(tokens))
            gained = verb == "gained"
            yield _finding(
                kind,
                symbol,
                f"{f_new.name} {verb} contract attribute(s): {text}",
                None if gained else text,
                text if gained else None,
            )


def _signature_text(name: str, signature: Signature) -> str:
    result, params, qualifiers = signature
    text = f"{name}({', '.join(p.removesuffix('=') for p in params)})"
    return " ".join(filter(None, (result, text, qualifiers)))


def _template_function(
    name: str, before: str, after: str | None, same: Callable[[str, str], bool]
) -> Change | None:
    old_set, new_set = decode_signatures(before), decode_signatures(after or "[]")
    lost = [
        s for s in old_set if not any(accepts_every_call(s, n, same) for n in new_set)
    ]
    if not lost:
        return None
    gained = [
        n for n in new_set if not any(accepts_every_call(s, n, same) for s in old_set)
    ] or [n for n in new_set if n not in old_set]
    display = (
        name.replace(f"::{CONSTRUCTOR}", f"::{name.split('::')[-2]}")
        if (name.endswith(CONSTRUCTOR))
        else name
    )
    was = "; ".join(_signature_text(display, s) for s in lost)
    if not gained:
        return _finding(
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
        change = _finding(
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
    return _finding(
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        display,
        f"Template function signature changed: {was} -> {now}",
        was,
        now,
    )


def _inherited(name: str, family: str, new: _Side) -> bool:
    """Whether a class template's member moved to one of its bases."""
    owner, _, leaf = name.rpartition("::")
    raw = new.table.get(keys.TEMPLATE_CLASS + owner)
    if raw is None or leaf == CONSTRUCTOR:
        return False
    scope = owner.rpartition("::")[0]
    for spelled in pattern_bases(raw):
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


def _selected_patterns(side: _Side, name: str) -> dict[str, str]:
    """CastXML's own record of the pattern each instance of *name* selects."""
    contracts = side.contracts
    prefix = f"{native_keys.SPECIALIZATION_PATTERN}{name}<"
    return {k: v for k, v in contracts.items() if k.startswith(prefix)}


def _reported_natively(old: _Side, new: _Side, name: str) -> bool:
    """Whether ``castxml_source_contracts`` already reports a changed pattern."""
    before, after = (_selected_patterns(side, name) for side in (old, new))
    return any(before[key] != after[key] for key in before.keys() & after.keys())


def _variable_templates(old: _Side, new: _Side) -> Iterator[Change]:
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
            yield _finding(
                ChangeKind.VARIABLE_TEMPLATE_PATTERN_CHANGED,
                f"{name}<{arguments}>",
                f"Specialization of variable template {name} for <{arguments}> changed",
                was.get(arguments),
                now.get(arguments),
            )


def _still_named(name: str, new: _Side) -> bool:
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


def _templates(old: _Side, new: _Side) -> Iterator[Change]:
    if any(keys.TEMPLATES_MODELLED not in side.table for side in (old, new)):
        return
    before, after = (
        PatternSide(side.table, side.types, side.declares, side.aliases, side.exports)
        for side in (old, new)
    )

    def same_in(scope: str) -> Callable[[str, str], bool]:
        return lambda was, now: old.aliases.same(was, new.aliases, now, scope)

    yield from class_pattern_changes(
        before, after, lambda name: _still_named(name, new)
    )
    same = same_in("")
    yield from template_head_changes(
        old.table, new.table, lambda was, now: accepts_every_call(was, now, same)
    )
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
                new.declares(name)
                or _inherited(name, keys.TEMPLATE_FUNCTION, new)
                # A closure that is gone is a change of its variable.
                or any(v.name == owner for v in old.variables)
            )
        ):
            continue
        change = _template_function(name, value, functions.get(name), same_in(owner))
        if change is not None:
            yield change
    aliases = new.rows(keys.TEMPLATE_ALIAS)
    for name, target in sorted(old.rows(keys.TEMPLATE_ALIAS).items()):
        current = aliases.get(name)
        owner = name.rpartition("::")[0]
        if owner in gone:
            continue
        if current is not None and same_in(owner)(target, current):
            continue
        if current is None:
            if new.declares(name) or _inherited(name, keys.TEMPLATE_ALIAS, new):
                continue
            yield _finding(
                ChangeKind.TYPEDEF_REMOVED,
                name,
                f"Alias {name} was removed",
                target,
                None,
            )
        else:
            yield _finding(
                ChangeKind.TYPEDEF_BASE_CHANGED,
                name,
                f"Alias {name} changed its target: {target} -> {current}",
                target,
                current,
            )


def _special_members(old: _Side, new: _Side) -> Iterator[Change]:
    if old.implicit_members or new.implicit_members:
        return iter(())
    return lost_special_members(
        *(side.rows(keys.SPECIAL_MEMBERS) for side in (old, new))
    )


def _side(snapshot: AbiSnapshot, table: Mapping[str, str]) -> _Side:
    callables: dict[str, bool] = {}
    for function in snapshot.declarations.functions:
        if (name := callable_key(function)) is not None:
            callables[name] = callables.get(name, False) or not function.is_deleted
    elf = snapshot.elf
    return _Side(
        table=table,
        functions=snapshot.function_map,
        types={
            t.qualified_name or t.name: t for t in snapshot.declarations.types if t.name
        },
        variables=snapshot.declarations.variables,
        typedefs=snapshot.declarations.typedefs_qualified,
        callables=callables,
        exports=frozenset(s.name for s in elf.symbols) if elf else frozenset(),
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
        *_using_declarations(before, after, MemberReplacement(old, new)),
        *_namespace_aliases(before, after),
        *_hidden_members(before, after),
        *_deleted_overloads(before, after),
        *_thread_locals(before, after),
        *_attributes(before, after),
        *_templates(before, after),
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
