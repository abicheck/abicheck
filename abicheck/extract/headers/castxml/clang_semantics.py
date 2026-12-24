# SPDX-License-Identifier: Apache-2.0
"""What a castxml root carries from its clang join, and how the parser reads it.

A leaf of :mod:`.clang_semantics_join` (which runs the clang parse): it does
not import the clang backend, so ``extract/header_ast_fields.py`` can read a
castxml root's concept and template-default tables without an import cycle through the backend
protocol. See the join module's docstring for what the facts are.
"""

from __future__ import annotations

import json
from typing import Any
from xml.etree.ElementTree import Element

from ....model import Fact
from ....model.callback_noexcept import CallableQualifier, valid_callable_qualifier
from ....model.inline_reach import InlineReach
from ....model.name_decoration.macho_underscore import is_darwin_target
from ....model.template_default_table import TemplateDefaults
from ..clang.concept_constraints import public_concept_constraints
from ..clang.deleted_comparisons import (
    DeletedDeclarationRows,
    decode_deleted_declaration_rows,
)
from ..clang.lambda_aliases import LambdaAliasRows, decode_lambda_alias_rows
from ..clang.literal_constant_probe import LiteralValue
from ..clang.template_default_entries import (
    TemplateDefaultEntry,
    public_template_defaults,
)
from ..using_enum import EnumUsingRows, valid_enum_using_rows
from .callable_alias_suffixes import (
    CallableAliasEvidence,
    decode_callable_alias_evidence,
)
from .preprocessed_text import PreprocessedText

__all__ = [
    "SEMANTICS_ATTR",
    "CastxmlClangSemantics",
    "castxml_concept_constraints",
    "castxml_template_defaults",
    "load_clang_semantics",
    "valid_semantics_sidecar",
    "valid_template_default_entries",
]

#: Root attribute carrying the joined facts. The parsed tree itself is never written.
SEMANTICS_ATTR = "abicheck-clang-semantics"


class CastxmlClangSemantics:
    """The joined facts as the castxml parser reads them."""

    __slots__ = (
        "callback_noexcept",
        "record_call_traits",
        "designator_orders",
        "deleted_declarations",
        "deduced_returns",
        "lambda_aliases",
        "callable_alias_suffixes",
        "nested_callable_alias_signatures",
        "concepts",
        "deduction_guides",
        "constexpr",
        "mention_files",
        "noexcept",
        "pack_index_values",
        "literal_values",
        "enum_using_rows",
        "template_defaults",
        "class_template_arities",
        "variable_alignment",
        "witnessed_base_members",
        "friend_template_grants",
        "conditional_explicit",
        "inline_reach",
        "source_names",
    )

    def __init__(
        self,
        noexcept: dict[str, bool] | None = None,
        mention_files: frozenset[str] = frozenset(),
        concepts: list[tuple[str, str, str]] | None = None,
        template_defaults: list[TemplateDefaultEntry] | None = None,
        variable_alignment: dict[str, int] | None = None,
        record_call_traits: dict[str, bool] | None = None,
        constexpr: dict[str, bool] | None = None,
        class_template_arities: list[tuple[str, int, str, bool]] | None = None,
        pack_index_values: dict[str, str] | None = None,
        enum_using_rows: EnumUsingRows | None = None,
        designator_orders: dict[str, list[str]] | None = None,
        deleted_declarations: DeletedDeclarationRows | None = None,
        lambda_aliases: LambdaAliasRows | None = None,
        literal_values: dict[str, int | str | list[int]] | None = None,
        deduced_returns: dict[str, str] | None = None,
        callable_alias_suffixes: dict[str, str] | None = None,
        nested_callable_alias_signatures: dict[str, str] | None = None,
        callback_noexcept: dict[str, CallableQualifier] | None = None,
        deduction_guides: list[tuple[str, str, str]] | None = None,
        witnessed_base_members: dict[str, tuple[str, ...]] | None = None,
        friend_template_grants: dict[str, tuple[str, ...]] | None = None,
        conditional_explicit: list[tuple[str, str, str]] | None = None,
        inline_reach: InlineReach | None = None,
        source_names: list[tuple[str, str, str]] | None = None,
    ) -> None:
        self.source_names = source_names
        self.witnessed_base_members = witnessed_base_members
        self.friend_template_grants = friend_template_grants or {}
        self.conditional_explicit = conditional_explicit
        self.inline_reach = inline_reach
        self.callable_alias_suffixes = callable_alias_suffixes or {}
        self.nested_callable_alias_signatures = nested_callable_alias_signatures or {}
        self.callback_noexcept = callback_noexcept or {}
        self.class_template_arities = class_template_arities
        self.constexpr = constexpr or {}
        self.deleted_declarations = deleted_declarations or []
        self.deduced_returns = deduced_returns or {}
        self.lambda_aliases = lambda_aliases
        self.record_call_traits = record_call_traits or {}
        self.designator_orders = {
            name: tuple(order) for name, order in (designator_orders or {}).items()
        }
        self.noexcept = noexcept
        self.mention_files = mention_files
        self.concepts = concepts
        self.deduction_guides = deduction_guides
        self.template_defaults = template_defaults
        self.variable_alignment = variable_alignment
        self.pack_index_values = pack_index_values or {}
        self.literal_values = literal_values or {}
        self.enum_using_rows = enum_using_rows

    def function_constexpr(
        self,
        el: Element,
        target: str | None,
        table: PreprocessedText | None,
        typed: str = "",
    ) -> Fact[bool] | None:
        name = el.get("mangled")
        if not name:
            return None
        value = self.constexpr.get(name)
        if value is None and is_darwin_target(target):
            value = self.constexpr.get("darwin:" + name)
        if value is None and typed:
            value = self.constexpr.get(typed)
        if value is not None:
            return Fact.present(value, producer="clang")
        # A free constexpr function must be inline. A successful preprocessor
        # pass without either specifier also rules it out for inline functions.
        if (
            el.tag in ("Function", "Method", "OperatorMethod", "Converter")
            and el.get("artificial") != "1"
            and (
                el.get("inline") != "1"
                or (table is not None and table.has_constexpr is False)
            )
        ):
            return Fact.present(False, producer="castxml")
        return None

    def declared_variable_alignment(self, names: tuple[str, ...]) -> int | None:
        """Alignment in bits confirmed by the declaration join. Without a
        match the CastXML reader assesses the type's natural value."""
        if self.variable_alignment is None:
            return None
        for name in names:
            if name and name in self.variable_alignment:
                return self.variable_alignment[name]
        return None

    def function_noexcept(
        self,
        names: tuple[str, ...],
        file_name: str,
        castxml_value: bool,
        *,
        artificial: bool = False,
        destructor: bool = False,
    ) -> bool | None:
        """``Function.is_noexcept`` for one castxml function, looked up by its
        candidate *names* (castxml's guessed mangling, the final one, then a
        constructor/destructor's :func:`special_member_key`): clang's reading
        when the join has one, ``None`` (unknown) when the declaring file can
        spell a specification the join did not read, else castxml's value.

        castxml spells no deduced specification, so the ``False`` it leaves is
        not a fact for a compiler-generated (``artificial``) member or for a
        *destructor*, whose specification is deduced even when declared
        ([except.spec]/8): without a spelled or joined one it is unknown."""
        if artificial:
            return castxml_value or None
        if self.noexcept is not None:
            for name in names:
                if name and name in self.noexcept:
                    return self.noexcept[name]
        if file_name in self.mention_files:
            return None
        return castxml_value or (None if destructor else False)


def load_clang_semantics(root: Element) -> CastxmlClangSemantics:
    """The facts :func:`join_clang_semantics` carried on *root* (none when absent)."""
    raw = root.get(SEMANTICS_ATTR)
    if not raw:
        return CastxmlClangSemantics()
    loaded = json.loads(raw)
    noexcept = loaded.get("noexcept")
    concepts = loaded.get("concepts")
    alignment = loaded.get("variable_alignment")
    return CastxmlClangSemantics(
        witnessed_base_members=_member_rows(loaded.get("witnessed_base_members")),
        friend_template_grants=_member_rows(
            loaded.get("friend_template_grants"), allow_empty=True
        ),
        callback_noexcept=loaded.get("callback_noexcept"),
        deduction_guides=_signature_entries(loaded.get("deduction_guides")),
        conditional_explicit=_signature_entries(loaded.get("conditional_explicit")),
        inline_reach=_inline_reach_or_none(loaded.get("inline_reach")),
        source_names=_signature_entries(loaded.get("source_names")),
        constexpr=loaded.get("constexpr"),
        designator_orders=loaded.get("designator_orders"),
        deleted_declarations=decode_deleted_declaration_rows(
            loaded.get("deleted_declarations")
        ),
        lambda_aliases=decode_lambda_alias_rows(loaded.get("lambda_aliases")),
        pack_index_values=loaded.get("pack_index_values"),
        literal_values=loaded.get("literal_values"),
        deduced_returns=loaded.get("deduced_returns"),
        callable_alias_suffixes=loaded.get("callable_alias_suffixes"),
        nested_callable_alias_signatures=loaded.get("nested_callable_alias_signatures"),
        enum_using_rows=loaded.get("enum_using_rows"),
        class_template_arities=loaded.get("class_template_arities"),
        record_call_traits=loaded.get("record_call_traits"),
        noexcept=None
        if noexcept is None
        else {str(k): bool(v) for k, v in noexcept.items()},
        mention_files=frozenset(str(f) for f in loaded.get("mention_files") or ()),
        concepts=None
        if concepts is None
        else [(str(e[0]), str(e[1]), str(e[2])) for e in concepts],
        template_defaults=valid_template_default_entries(
            loaded.get("template_defaults")
        ),
        variable_alignment=None
        if alignment is None
        else {str(k): int(v) for k, v in alignment.items()},
    )


def valid_template_default_entries(raw: Any) -> list[TemplateDefaultEntry] | None:
    """The ``template_defaults`` entries of a join sidecar or root attribute,
    or ``None`` when absent or malformed (not modelled)."""
    if not isinstance(raw, list):
        return None
    out: list[TemplateDefaultEntry] = []
    for entry in raw:
        if not (isinstance(entry, list) and len(entry) == 3):
            return None
        key, defaults, header = entry
        if not (isinstance(key, str) and isinstance(header, str)):
            return None
        if defaults is None:
            out.append((key, None, header))
            continue
        if not isinstance(defaults, list) or not all(
            d is None or isinstance(d, str) for d in defaults
        ):
            return None
        out.append((key, tuple(defaults), header))
    return out


def castxml_concept_constraints(
    root: object,
    pub_header_segs: list[tuple[str, ...]],
    pub_dir_segs: list[tuple[str, ...]],
    have_public_set: bool,
) -> dict[str, str] | None:
    """The public headers' concept/constraint table a castxml *root* carries
    from its clang join, filtered by the parse's public set; ``None`` when no
    join read them or no public set is declared (not modelled)."""
    if not isinstance(root, Element) or not have_public_set:
        return None
    entries = load_clang_semantics(root).concepts
    if entries is None:
        return None
    return public_concept_constraints(entries, pub_header_segs, pub_dir_segs)


def castxml_template_defaults(
    root: object,
    pub_header_segs: list[tuple[str, ...]],
    pub_dir_segs: list[tuple[str, ...]],
    have_public_set: bool,
) -> dict[str, TemplateDefaults] | None:
    """The public headers' template-default table a castxml *root* carries
    from its clang join; ``None`` when no join read it or no public set is
    declared (not modelled)."""
    if not isinstance(root, Element) or not have_public_set:
        return None
    entries = load_clang_semantics(root).template_defaults
    if entries is None:
        return None
    return public_template_defaults(entries, pub_header_segs, pub_dir_segs)


_Sidecar = tuple[
    dict[str, bool],
    list[tuple[str, str, str]],
    list[TemplateDefaultEntry],
    dict[str, int],
    dict[str, bool],
    dict[str, bool],
    list[tuple[str, int, str, bool]],
    dict[str, str],
    EnumUsingRows | None,
    dict[str, list[str]],
    DeletedDeclarationRows,
    LambdaAliasRows,
    dict[str, LiteralValue],
    dict[str, str],
    CallableAliasEvidence,
    dict[str, CallableQualifier],
    list[tuple[str, str, str]] | None,
    dict[str, tuple[str, ...]],
    dict[str, tuple[str, ...]],
    list[tuple[str, str, str]] | None,
    InlineReach | None,
    list[tuple[str, str, str]] | None,
]


def _inline_reach_or_none(value: object) -> InlineReach | None:
    return None if value is None else InlineReach.from_json(value)


def _member_rows(
    value: Any, *, allow_empty: bool = False
) -> dict[str, tuple[str, ...]] | None:
    if not isinstance(value, dict) or not all(
        isinstance(owner, str)
        and owner
        and isinstance(names, list)
        and (allow_empty or names)
        and all(isinstance(name, str) and name for name in names)
        for owner, names in value.items()
    ):
        return None
    return {owner: tuple(names) for owner, names in value.items()}


def _signature_entries(value: Any) -> list[tuple[str, str, str]] | None:
    if not isinstance(value, list) or not all(
        isinstance(row, list) and len(row) == 3 and all(isinstance(v, str) for v in row)
        for row in value
    ):
        return None
    return [(row[0], row[1], row[2]) for row in value]


def valid_semantics_sidecar(payload: Any) -> _Sidecar | None:
    if not isinstance(payload, dict):
        return None
    try:
        inline_reach = _inline_reach_or_none(payload.get("inline_reach"))
    except TypeError:
        return None
    base_members = _member_rows(payload.get("witnessed_base_members", {}))
    grants = _member_rows(payload.get("friend_template_grants", {}), allow_empty=True)
    if base_members is None or grants is None:
        return None
    callback_noexcept = payload.get("callback_noexcept")
    if not isinstance(callback_noexcept, dict) or not all(
        isinstance(k, str) and valid_callable_qualifier(v)
        for k, v in callback_noexcept.items()
    ):
        return None
    deduced_returns = payload.get("deduced_returns")
    alias_evidence = decode_callable_alias_evidence(payload)
    if alias_evidence is None:
        return None
    if not isinstance(deduced_returns, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in deduced_returns.items()
    ):
        return None
    literal_values = payload.get("literal_values")
    if not isinstance(literal_values, dict) or not all(
        isinstance(name, str)
        and (
            type(value) in (int, str)
            or (
                isinstance(value, list)
                and all(type(byte) is int and 0 <= byte <= 255 for byte in value)
            )
        )
        for name, value in literal_values.items()
    ):
        return None
    orders = payload.get("designator_orders")
    deleted = decode_deleted_declaration_rows(payload.get("deleted_declarations"))
    lambdas = decode_lambda_alias_rows(payload.get("lambda_aliases"))
    if deleted is None or lambdas is None:
        return None
    if not isinstance(orders, dict) or not all(
        isinstance(name, str)
        and isinstance(order, list)
        and all(isinstance(member, str) for member in order)
        for name, order in orders.items()
    ):
        return None
    enum_using = payload.get("enum_using_rows")
    if enum_using is not None and not valid_enum_using_rows(enum_using):
        return None
    pack_values = payload.get("pack_index_values", {})
    if not isinstance(pack_values, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in pack_values.items()
    ):
        return None
    arities = payload.get("class_template_arities")
    if not isinstance(arities, list) or not all(
        isinstance(row, list)
        and len(row) == 4
        and isinstance(row[0], str)
        and type(row[1]) is int
        and row[1] >= 0
        and isinstance(row[2], str)
        and type(row[3]) is bool
        for row in arities
    ):
        return None
    constexpr = payload.get("constexpr")
    if not isinstance(constexpr, dict) or not all(
        isinstance(k, str) and type(v) is bool for k, v in constexpr.items()
    ):
        return None
    traits = payload.get("record_call_traits")
    if not isinstance(traits, dict) or not all(
        isinstance(k, str) and type(v) is bool for k, v in traits.items()
    ):
        return None
    noexcept, concepts = payload.get("noexcept"), payload.get("concepts")
    # A sidecar written before the template defaults were joined is a miss.
    template_defaults = valid_template_default_entries(payload.get("template_defaults"))
    if template_defaults is None:
        return None
    # Likewise one written before the variable alignments were joined.
    alignment = payload.get("variable_alignment")
    if not isinstance(alignment, dict) or not all(
        isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)
        for k, v in alignment.items()
    ):
        return None
    if not isinstance(noexcept, dict) or not all(
        isinstance(k, str) and isinstance(v, bool) for k, v in noexcept.items()
    ):
        return None
    if not isinstance(concepts, list) or not all(
        isinstance(e, list) and len(e) == 3 and all(isinstance(x, str) for x in e)
        for e in concepts
    ):
        return None
    return (
        noexcept,
        [(e[0], e[1], e[2]) for e in concepts],
        template_defaults,
        alignment,
        traits,
        constexpr,
        arities,
        pack_values,
        enum_using,
        orders,
        deleted,
        lambdas,
        literal_values,
        deduced_returns,
        alias_evidence,
        callback_noexcept,
        _signature_entries(payload.get("deduction_guides")),
        base_members,
        grants,
        _signature_entries(payload.get("conditional_explicit")),
        inline_reach,
        _signature_entries(payload.get("source_names")),
    )
