"""The inventory of common library edits and what generates each.

    python -m abiforge.model.common_patterns --write

writes ``abiforge/COMMON_EDITS.md``. A pattern lists the reported checker errors
it groups (``cases``, with how common the edit is, 5 most), the step families
(``Step.pattern``) that generate it, the operator that came closest before and
why the errors passed it, the Lean rule that covers it, and what stays open.
Operators, siblings and oracles are read from the steps, so the table cannot
name one that does not exist; ``tests/test_abiforge_common_patterns.py`` checks
the rest.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from abiforge.model.common_debug_info import excuse
from abiforge.model.common_edits import Step
from abiforge.model.common_seeds import COMMON_SEEDS, STEPS

TABLE = Path(__file__).resolve().parents[1] / "COMMON_EDITS.md"

#: Why an error passed the generator although a near operator existed.
ESCAPES = {
    "context": "missing context",
    "sibling": "missing sibling",
    "lane": "missing lane",
    "expectation": "expectation too weak",
    "edit": "no such edit",
}


@dataclass(frozen=True)
class Case:
    """One reported checker error on a common edit."""

    id: str
    commonness: int
    edit: str


@dataclass(frozen=True)
class Pattern:
    title: str
    cases: tuple[Case, ...]
    families: tuple[str, ...]
    escaped: str
    why: str
    #: Operators that were there before and come closest.
    existing: tuple[str, ...] = ()
    #: ``Module.theorem`` in ``formal/lean/AbiLean``.
    lean: tuple[str, ...] = ()
    #: What of the pattern no operator generates.
    missing: str = ""

    @property
    def commonness(self) -> int:
        return max(c.commonness for c in self.cases)

    @property
    def steps(self) -> tuple[Step, ...]:
        return tuple(s for _, s in STEPS.values() if s.pattern in self.families)

    @property
    def status(self) -> str:
        if not self.families:
            return "already-covered" if self.existing else "not-covered"
        return "partly" if self.missing else "added"


def _c(id: str, commonness: int, edit: str) -> Case:
    return Case(id, commonness, edit)


PATTERNS: tuple[Pattern, ...] = (
    Pattern(
        "A record edit behind each way to reach the record",
        (
            _c("CT-1", 4, "tagged-union event record with unnamed members"),
            _c("CT-2", 4, "member edit inside an unnamed struct of an unnamed union"),
            _c("CT-3", 4, "unnamed struct as array element, pointee, flexible tail"),
            _c("CT-6", 3, "typedef of a pointer to an unnamed struct"),
            _c("PROP-2", 4, "record reached through a namespace or class alias"),
        ),
        ("record_edit_in_context",),
        "context",
        "the member edits ran on tagged records only",
        ("field_inserted_at_head", "field_retyped_same_layout", "struct_append_field"),
        (
            "UnnamedRecords.wrapped_in_place_iff",
            "UnnamedRecords.tail_padding_moves_next",
            "ByValueReach.reach_is_exact",
        ),
    ),
    Pattern(
        "A declaration in a header the public one includes",
        (_c("CFG-1", 5, "exported declaration edited in an included project header"),),
        ("declaration_in_included_header",),
        "context",
        "included headers held private declarations only",
    ),
    Pattern(
        "Reserved space put into use or retired",
        (
            _c("CT-4", 5, "reserved array, padding bytes, pointer, callback slot used"),
            _c("cxx-classes-10", 2, "unused member renamed to reserved"),
        ),
        ("reserved_space_used",),
        "context",
        "one exact rename of one reserved int; no array, no overrun, no reverse",
        ("reserved_field_used",),
        (
            "ReservedSpace.region_kept_iff",
            "ReservedSpace.size_kept",
            "ReservedSpace.overrun_moves_next",
            "ReservedSpace.passing_kept",
        ),
        "a bit-field reserve (`unsigned reserved : 30`) split into flags",
    ),
    Pattern(
        "One type under another spelling",
        (
            _c(
                "CFD-02",
                5,
                "fixed-width typedef behind a pointer, in a field, a callback",
            ),
            _c("cxx-classes-01", 5, "a type name qualified more or less"),
            _c("cxx-classes-02", 4, "pointer, reference and array members respelled"),
            _c(
                "cxx-templates-01",
                5,
                "template-id through an alias or an equal constant",
            ),
            _c("STD-1", 5, "alias of a standard type in parameters and fields"),
            _c("PROP-3", 4, "scope qualification, `::`, using-declaration"),
            _c("PROP-4", 4, "one more alias in a chain, `size_t` for `unsigned long`"),
        ),
        ("respelled_type",),
        "sibling",
        "a typedef became a using; no slot changed its own spelling, and no edit "
        "had to stay silent",
        ("typedef_respelled_as_alias",),
        (
            "TypeSpelling.respelling_changes_nothing",
            "TypeSpelling.symbol_eq_iff",
            "TypeSpelling.retargeted_alias_is_another_type",
        ),
    ),
    Pattern(
        "Two types with one last name",
        (_c("STD-2", 3, "a slot moves from `A::T` to `B::T`"),),
        ("same_leaf_other_type",),
        "sibling",
        "retargets changed one typedef, never the slot",
        (),
        ("TypeSpelling.same_last_component_differs",),
    ),
    Pattern(
        "A system or standard type the header stops naming",
        (
            _c("CFD-03", 5, "last use of uint8_t or size_t is respelled"),
            _c("STD-7", 4, "last use of a standard container's member type"),
            _c("cxx-templates-12", 3, "private signature drops a container"),
        ),
        ("system_typedef_unmentioned", "standard_type_unmentioned"),
        "context",
        "only typedefs the library owns were removed",
    ),
    Pattern(
        "Public macro values",
        (
            _c(
                "CFD-01", 5, "error code, limit, path or version macro changed, removed"
            ),
            _c("CFG-2", 5, "shifted, suffixed, negative, cast and computed values"),
        ),
        ("public_macro_value",),
        "context",
        "one macro with one small decimal value, judged from source evidence only",
        ("src_macro_value_changed", "src_macro_removed"),
        missing="function-like macros and macros defined in several headers",
    ),
    Pattern(
        "A constant changes its form, not its value",
        (
            _c("CFG-7", 3, "enumerator, const object and macro exchanged"),
            _c("cxx-classes-09", 3, "`4` to `2*2`; member enum to static constexpr"),
            _c("cxxfn-3", 4, "`16` to `1 << 4`; a constexpr body behind a constant"),
        ),
        ("constant_form", "constant_respelled"),
        "sibling",
        "constants changed value only; none had to stay equal",
        ("header_constant_changed",),
    ),
    Pattern(
        "A header constant changes its type",
        (
            _c("CFD-05", 4, 'version string "1.0" to "1.10"; int limit to long'),
            _c("cxxfn-1", 5, "constexpr string or table grows; int to unsigned long"),
        ),
        ("constant_retyped",),
        "context",
        "variables were retyped as exported objects only",
        ("header_constant_changed",),
    ),
    Pattern(
        "A header helper changes linkage",
        (
            _c("CFD-04", 4, "static inline helper becomes an exported function"),
            _c("cxxfn-4", 4, "static inline to inline and back"),
        ),
        ("helper_linkage",),
        "sibling",
        "one direction, C++ inline to plain",
        ("inline_function_outlined",),
    ),
    Pattern(
        "A function attribute that promises something is dropped",
        (_c("CFD-06", 3, "an abort handler stops being noreturn"),),
        ("function_contract_attribute",),
        "context",
        "nonnull and returns_nonnull only",
    ),
    Pattern(
        "Const behind a pointer in an indirect slot",
        (
            _c("CFD-07", 4, "callback parameter, exported pointer, field pointee"),
            _c("CT-10", 3, "callback member's `char *` to `const char *`; enum fields"),
        ),
        ("const_behind_pointer", "enum_and_its_integer"),
        "context",
        "const was added to direct parameters and results only",
        (),
        (
            "PointerConversion.cpp_parameter",
            "PointerConversion.cpp_result",
            "PointerConversion.symbol_follows_the_type",
        ),
    ),
    Pattern(
        "A trailing array is written another way",
        (_c("CFG-3", 4, "`char d[0]` to `char d[]` and back"),),
        ("flexible_array_respelled",),
        "sibling",
        "the element type changed; the bound's spelling never did",
        ("flexible_array_member",),
    ),
    Pattern(
        "A tag or a name for an unnamed type",
        (
            _c("CT-5", 4, "typedef of an unnamed struct gains a tag"),
            _c("CT-8", 3, "unnamed enum gains a tag or an alias"),
        ),
        ("tag_or_name_of_unnamed_type",),
        "edit",
        "no operator named an unnamed type",
        ("tag_type_renamed",),
    ),
    Pattern(
        "An unnamed enum inside a record",
        (_c("CT-7", 3, "enumerator inserted into a member's unnamed enum"),),
        ("unnamed_enum_of_member",),
        "context",
        "enumerators were edited in named enums only",
        ("fixed_enum_enumerator_inserted",),
    ),
    Pattern(
        "A member of a union is renamed",
        (_c("CT-9", 3, "`float f` to `float g`"),),
        ("member_of_union_renamed",),
        "context",
        "members were renamed in structs only",
        ("field_renamed",),
    ),
    Pattern(
        "A definition is published or withdrawn",
        (_c("CT-11", 2, "opaque type gets its definition in the header"),),
        ("opaque_definition",),
        "sibling",
        "one direction for structs",
        (),
        ("ByValueReach.publishing_a_definition",),
    ),
    Pattern(
        "A variable leaves the header and stays exported",
        (_c("CFD-08", 3, "extern declaration dropped or behind an accessor macro"),),
        ("variable_declaration_removed",),
        "sibling",
        "declaration and symbol were removed together",
    ),
    Pattern(
        "Symbol versions",
        (_c("CFD-09", 3, "old version kept beside a new default version"),),
        ("retained_symbol_version",),
        "context",
        "versions moved without a signature change",
        (),
        (
            "SymbolBinding.new_default_version_is_safe",
            "SymbolBinding.rebound_version",
            "SymbolBinding.dropped_version",
        ),
    ),
    Pattern(
        "Assembler names",
        (
            _c("CFD-11", 2, "a declaration gains an asm label"),
            _c("CFG-5", 2, "redirecting header: the old symbol goes"),
        ),
        ("asm_label",),
        "edit",
        "asm labels were fixture plumbing, never the edit",
        (),
        ("SymbolBinding.safe_iff", "SymbolBinding.swapped_labels"),
    ),
    Pattern(
        "An array declared without its bound",
        (_c("CFD-10", 3, "`extern T tab[]` gains or drops the bound"),),
        ("incomplete_array",),
        "context",
        "no seed declared an incomplete array",
        (),
        ("DataObjects.copy_serves_both_iff", "DataObjects.grown_table"),
    ),
    Pattern(
        "Alignment that only one side states",
        (
            _c("CFD-12", 2, "exported array gains aligned(64)"),
            _c("CFG-4", 3, "the attribute belongs to the typedef"),
        ),
        ("alignment_of_variable", "alignment_of_alias"),
        "context",
        "both sides always stated a value, on variables only",
        ("var_alignment_raised",),
        ("DataObjects.alias_alignment_exact", "DataObjects.raised_and_lowered"),
    ),
    Pattern(
        "A calling convention behind a macro",
        (_c("CFG-6", 2, "ms_abi through a macro in a callback typedef"),),
        ("convention_through_macro",),
        "context",
        "conventions were written out in every fixture",
    ),
    Pattern(
        "A union becomes transparent",
        (_c("CFG-8", 1, "the typedef gains transparent_union"),),
        ("transparent_union",),
        "lane",
        "a calling-convention family, not judged from debug info",
    ),
    Pattern(
        "The function affected by a type change is named",
        (
            _c(
                "PROP-1",
                5,
                "typedef with another tag, enclosing record, pointer member, base",
            ),
        ),
        ("affected_functions_named",),
        "expectation",
        "an expectation could not ask which functions a finding lists",
        (),
        ("ByValueReach.unreached_layout", "ByValueReach.behind_pointer"),
    ),
    Pattern(
        "Access to a nested type",
        (_c("cxx-classes-03", 3, "public struct, enum or typedef becomes private"),),
        ("nested_type_access",),
        "context",
        "access changed on methods, fields and bases, never on a type",
        ("method_access_narrowed", "field_access_narrowed"),
    ),
    Pattern(
        "Edits below private",
        (_c("cxx-classes-04", 4, "private nested type, inline method, constant"),),
        ("private_member_edit",),
        "sibling",
        "no edit of a private member had to stay silent",
    ),
    Pattern(
        "Edits of members no symbol carries",
        (_c("cxx-classes-05", 4, "header-only method becomes const or static"),),
        ("unexported_member_edit",),
        "context",
        "the same edits ran on exported methods only",
        ("method_const_drop",),
        missing="a ref-qualifier on an inline method",
    ),
    Pattern(
        "Triviality and how a value is passed",
        (
            _c("cxx-classes-06", 3, "copy assignment alone is user-provided"),
            _c("PROP-5", 3, "copy assignment on a type passed by value"),
            _c("cxxv-6", 3, "move-only handle; destructor added below a base"),
        ),
        ("triviality_and_passing",),
        "sibling",
        "one copy constructor on one record without a base",
        ("record_lost_trivially_copyable",),
    ),
    Pattern(
        "Aggregate initialization",
        (_c("cxx-classes-07", 4, "a constructor ends `W w{1, 2}`"),),
        ("aggregate_status",),
        "edit",
        "no operator changed aggregate status",
    ),
    Pattern(
        "Rule of zero",
        (
            _c("cxxv-1", 5, "a defaulted or empty special member is dropped"),
            _c("cxxv-7", 5, "defaulted copies dropped, moves come back"),
        ),
        ("rule_of_zero",),
        "edit",
        "no operator removed a user-declared special member",
        missing="an exported out-of-line destructor replaced by the implicit one",
    ),
    Pattern(
        "First use of an implicit member",
        (
            _c("cxxv-2", 4, "new inline code default-constructs an old class"),
            _c("cxx-templates-02", 5, "an inline factory for an old aggregate"),
            _c("STD-8", 3, "a functor is used in a container for the first time"),
        ),
        ("first_use_of_implicit_member",),
        "edit",
        "additions never used an existing type",
    ),
    Pattern(
        "First use of a standard specialization",
        (_c("STD-3", 4, "an added function completes `optional<int>`"),),
        ("first_use_of_standard_type",),
        "edit",
        "additions never instantiated an existing specialization",
    ),
    Pattern(
        "A result becomes a standard type",
        (_c("STD-4", 5, "`const char *` to `std::string`"),),
        ("standard_result_type",),
        "context",
        "std::string was added as a parameter, never returned, and no expectation "
        "forbade a false cause beside the right verdict",
        missing="`optional` to `expected`; a static data member of a standard type",
    ),
    Pattern(
        "Standard types in the implementation only",
        (
            _c("STD-5", 5, "the source starts to use std::map"),
            _c("STD-6", 4, "the source changes which containers it uses"),
        ),
        ("standard_type_in_implementation",),
        "sibling",
        "no implementation-only edit changed the weak template symbols",
    ),
    Pattern(
        "Base list edits that keep the layout",
        (
            _c("cxxv-3", 4, "empty base, mixin, intermediate class"),
            _c("cxxv-9", 2, "`class A : X` corrected to public"),
        ),
        ("base_list_same_layout", "base_access_widened"),
        "sibling",
        "every added base had data or virtuals, and access only narrowed",
        ("base_class_add", "bases_reordered", "base_access_narrowed"),
    ),
    Pattern(
        "An inline method moves to a base",
        (_c("cxxv-4", 4, "duplicated method pulled up"),),
        ("inline_method_moved",),
        "edit",
        "no pull-up edit",
    ),
    Pattern(
        "Virtual functions beyond one open class",
        (
            _c("cxxv-5", 3, "a second base's virtual is overridden"),
            _c("cxxv-8", 2, "trailing return type on a virtual"),
            _c("cxxv-10", 2, "a final class gains a virtual at the end"),
            _c("STD-9", 3, "a pure virtual returns another type"),
        ),
        (
            "override_of_secondary_base",
            "virtual_added_to_final_class",
            "virtual_result_respelled",
        ),
        "context",
        "one primary base and one open class",
        ("override_added", "virtual_appended_after_last_slot"),
    ),
    Pattern(
        "A declaration moves and its old name stays",
        (
            _c("cxxfn-2", 4, "type moved, `using` left behind"),
            _c("cxx-templates-08", 4, "template moved and re-exported"),
            _c("cxxfn-10", 3, "struct enters an inline namespace"),
        ),
        ("moved_and_reexported",),
        "sibling",
        "using-declarations were dropped, never left behind",
        ("using_declaration_dropped", "using_directive_dropped"),
    ),
    Pattern(
        "Version namespaces",
        (_c("cxxfn-5", 3, "v1 kept, inline v2 added beside it"),),
        ("version_namespace",),
        "sibling",
        "v1 was replaced, never kept",
        ("inline_namespace_bumped",),
    ),
    Pattern(
        "A C function leaves a namespace",
        (_c("cxxfn-12", 2, 'extern "C" in a namespace'),),
        ("c_function_in_namespace",),
        "context",
        'no extern "C" function stood in a namespace',
    ),
    Pattern(
        "A void function starts to return a status",
        (_c("cxxfn-6", 4, "`void f(int)` to `int f(int)`"),),
        ("void_result_became_status",),
        "context",
        "results changed between values, with named parameters",
        ("func_return_type_change",),
    ),
    Pattern(
        "Literal operators",
        (_c("cxxfn-7", 3, "result type or name changes"),),
        ("literal_operator",),
        "context",
        "one inline operator renamed",
    ),
    Pattern(
        "Results named by decltype",
        (_c("cxxfn-8", 2, "the operand's type changes, the text does not"),),
        ("decltype_result",),
        "edit",
        "decltype was in fixtures, never in the edit",
    ),
    Pattern(
        "Immediate functions",
        (_c("cxxfn-9", 2, "constexpr or inline to consteval"),),
        ("immediate_function",),
        "edit",
        "consteval was in fixtures, never in the edit",
        missing="a constructor that becomes consteval",
    ),
    Pattern(
        "Sign of an enum's underlying type",
        (
            _c("cxxfn-11", 2, "`enum E : int` to `: unsigned`"),
            _c("PROP-6", 2, "`enum class E : int` to `: unsigned`"),
        ),
        ("enum_signedness",),
        "lane",
        "size changes only; the sign was never judged from debug info",
        ("enum_underlying_narrow",),
    ),
    Pattern(
        "noexcept on a move constructor",
        (_c("STD-10", 3, "vectors copy instead of moving"),),
        ("constructor_noexcept",),
        "context",
        "noexcept changed on functions and callable types only",
        ("member_noexcept_removed",),
    ),
    Pattern(
        "Template parameter lists",
        (
            _c("cxx-classes-08", 3, "a member template gains a parameter"),
            _c("cxx-templates-03", 4, "kind, type or number of parameters"),
            _c("cxx-templates-13", 3, "a parameter is renamed"),
        ),
        ("template_head",),
        "context",
        "every edited class template was used by an exported function",
        ("mandatory_template_param_added", "template_param_removed"),
        missing="heads of variable templates and template template parameters",
    ),
    Pattern(
        "Default template arguments",
        (
            _c("cxx-templates-06", 3, "the default changes behind an equal spelling"),
            _c("cxx-templates-10", 3, "`8` to `4 * 2`, `int` to an alias"),
        ),
        ("default_template_argument",),
        "sibling",
        "defaults changed value only; none had to stay equal",
        ("template_default_arg_change",),
    ),
    Pattern(
        "Constraints written with enable_if",
        (_c("cxx-templates-04", 4, "the accepted set shrinks"),),
        ("sfinae_constraint",),
        "edit",
        "no operator tightened a constraint",
        missing="a constraint in the result type",
    ),
    Pattern(
        "Members of a template nobody instantiated",
        (
            _c("cxx-templates-07", 4, "final, pure virtual, static member, constant"),
            _c("cxx-templates-09", 3, "constexpr dropped or made consteval"),
        ),
        ("uninstantiated_template_member",),
        "context",
        "the edits ran on classes and on instantiated templates",
        ("constexpr_dropped",),
    ),
    Pattern(
        "Result of a function template",
        (_c("cxx-templates-11", 3, "`Bx<T>` to `Bx<const T>`"),),
        ("template_result",),
        "edit",
        "a result was dropped, never given other arguments",
        ("function_template_return_dropped",),
    ),
    Pattern(
        "Template arguments at a use",
        (_c("cxx-templates-05", 4, "`Vec<int, 4>` to `Vec<int, 8>`"),),
        ("template_use",),
        "sibling",
        "the template changed, never its use",
        ("mandatory_template_param_added",),
    ),
)

_ORACLES = {
    "binary": "old program",
    "source": "recompile",
}


def oracles(pattern: Pattern) -> str:
    """How the pattern's outcomes are measured, read from its steps."""
    found = {_ORACLES[s.breaks] for s in pattern.steps if s.breaks != "none"}
    if any(s.silent for s in pattern.steps):
        found.add("measured change the old client does not show")
    return ", ".join(sorted(found))


def lanes(pattern: Pattern) -> str:
    """Whether debug info alone decides the pattern's edits as headers do."""
    open_ = sum(bool(excuse(step)) for step in pattern.steps)
    if not open_:
        return "all three"
    if open_ == len(pattern.steps):
        return "headers"
    return f"headers; debug info {len(pattern.steps) - open_} of {len(pattern.steps)}"


def sibling_example(pattern: Pattern) -> tuple[Step, Step]:
    """A step that breaks nothing and its sibling, or the nearest there is."""
    for step in pattern.steps:
        if step.breaks == "none":
            return step, STEPS[step.sibling][1]
    first = pattern.steps[0]
    return first, STEPS[first.sibling][1]


def _row(p: Pattern) -> str:
    kept, broken = sibling_example(p)
    if kept.breaks != "none":
        kept, broken = broken, kept
    near = ", ".join(f"`{o}`" for o in p.existing) or "none"
    cells = (
        str(p.commonness),
        p.title,
        ", ".join(c.id for c in p.cases),
        p.status,
        f"{len(p.steps)}: `{kept.name}`",
        f"`{broken.name}`",
        oracles(p),
        lanes(p),
        ", ".join(f"`{t}`" for t in p.lean) or "none",
        f"{near}; {ESCAPES[p.escaped]}: {p.why}",
    )
    return "| " + " | ".join(cells) + " |"


def render() -> str:
    ordered = sorted(PATTERNS, key=lambda p: (-p.commonness, p.title))
    count = sum(len(p.cases) for p in PATTERNS)
    lines = [
        "# Common library edits",
        "",
        "Generated by `python -m abiforge.model.common_patterns --write`. Do not edit.",
        "",
        f"{count} reported checker errors on common edits, grouped into "
        f"{len(PATTERNS)} patterns, most common first (5 is most common). "
        f"{len(STEPS)} edits on {len(COMMON_SEEDS)} seeds generate them. Every edit runs in three "
        "lanes: a stripped binary with headers read by CastXML, the same read by "
        "Clang, and debug info alone (`abiforge/run/common_lanes.py`). Its outcome is "
        "measured without a checker by `abiforge/run/common_oracle.py`. Debug info "
        "leaves some edits open; `abiforge/model/common_debug_info.py` says which and "
        "why, and `readelf` and `nm` check it. In each lane the old side is a snapshot "
        "written to disk and read back.",
        "",
        "`Status` is about the generator: whether an operator makes the edit and an "
        "oracle knows its outcome. It does not say that the checker answers it "
        "correctly. `tests/test_abi_edit_corpus_common.py::test_each_lane_answers` "
        "says that, and it fails on a tree without the matching checker fixes.",
        "",
        "| Common | Pattern | Cases | Status | Edits, one that breaks nothing "
        "| Its breaking sibling | Oracle | Decided in | Lean rule | Nearest operator before, and "
        "why the errors passed |",
        "|---|---|---|---|---|---|---|---|---|---|",
        *(_row(p) for p in ordered),
        "",
        "## Not covered",
        "",
        *(f"- {p.title}: {p.missing}." for p in ordered if p.missing),
        "",
        "## Cases",
        "",
        "| Case | Common | Edit |",
        "|---|---|---|",
        *(
            f"| {c.id} | {c.commonness} | {c.edit} |"
            for c in sorted(
                (c for p in PATTERNS for c in p.cases),
                key=lambda c: (-c.commonness, c.id),
            )
        ),
    ]
    return "\n".join(lines) + "\n"


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(None if argv is None else list(argv))
    if args.write:
        TABLE.write_text(render(), encoding="utf-8")
        return 0
    if not TABLE.is_file() or TABLE.read_text(encoding="utf-8") != render():
        print(
            f"{TABLE.name} is stale: run python -m abiforge.model.common_patterns --write"
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
