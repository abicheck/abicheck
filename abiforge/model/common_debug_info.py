"""Which common edits a comparison without headers cannot decide, and why.

Debug info describes the library's object code. It says nothing about a header
declaration that code never uses, and not whether a header shows a type to
clients. The symbol table says less still. The tables state the consequences:

* ``UNRECORDED``: a breaking edit after which debug info and symbols are the same
  as before. Checked against ``readelf`` for every breaking edit, both ways.
* ``SYMBOLS_KEPT``: a breaking edit that debug info shows and the symbol table does
  not: every name, binding and object size stays. Checked against ``nm``, both
  ways, for every edit with an expected kind that symbols alone can show.
* ``INLINE_COPY``: the same, once the compiler inlines the emitted copy.
* ``CLANG_UNRECORDED``: the same as ``UNRECORDED``, for Clang alone.
* ``GCC_UNDECIDED``: what only GCC leaves open.
* ``MAY_BE_HARMLESS``: a breaking edit whose debug info a harmless edit gives too.
* ``MAY_BE_IMPORTED``: a source break whose debug info a binary break gives too.
* ``MAY_BREAK``: a harmless edit whose debug info a breaking edit gives too.

A source break that is recorded still ends at ``COMPATIBLE_WITH_RISK`` at least:
without headers, whether clients saw the old declaration is unknown.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from fnmatch import fnmatchcase

from abiforge.model.common_edits import Step
from abiforge.model.config import Config
from abiforge.model.expect import Rule
from abiforge.model.finding import EntityClaim

__all__ = [
    "CLANG_UNRECORDED",
    "GCC_UNDECIDED",
    "INLINE_COPY",
    "MAY_BE_HARMLESS",
    "MAY_BE_IMPORTED",
    "MAY_BREAK",
    "SYMBOLS_KEPT",
    "UNRECORDED",
    "excuse",
    "headerless_rules",
    "matching",
]

UNRECORDED: Mapping[str, str] = {
    "c_macro_*": "macros are not in default debug info",
    "c_unnamed_enum_constant_removed": "an enum no code uses is left out",
    "c_constant_enumerator_to_other_value": "an enum no code uses is left out",
    "c_constant_macro_to_other_value": "macros are not in default debug info",
    "cxx_public_nested_enum_renumbered": "an enum no code uses is left out",
    "cxx_nested_*_became_*": "GCC records no access on a nested type",
    "c_attribute_const_removed": "GCC records noreturn only",
    "c_attribute_pure_removed": "GCC records noreturn only",
    "c_callback_convention_dropped": "GCC records no convention on a function type",
    "c_alias_alignment_raised": "an unused alias is left out",
    "c_variable_left_header_export_kept": "the header changes, the library does not",
    "cxx_moved_function_name_gone": "an uncalled inline function is left out",
    "cxx_moved_*_template_name_gone": "a template is recorded per instance",
    "cxx_constant_*_changed": "the library does not use the constant",
    "cxx_helper_removed": "an uncalled inline function is left out",
    "cxx_inline_*": "an uncalled inline function is left out",
    "cxx_*_became_consteval": "an uncalled function is left out",
    "cxx_*constexpr_dropped": "debug info does not record constexpr",
    "cxx_move_*_lost_noexcept": "debug info does not record noexcept",
    "cxx_secondary_base_override_*": "a class no code uses is left out",
    "cxx_enable_if_tightened": "a template is recorded per instance",
    "cxx_head_*": "a template is recorded per instance",
    "cxx_pattern_*": "a template is recorded per instance",
    "cxx_function_template_*": "a template is recorded per instance",
}

SYMBOLS_KEPT: Mapping[str, str] = {
    "c*_included_result_retyped": "C and Itanium names omit a function's result",
    "cxx_spell_*_result_other_scope": "an Itanium name omits a function's result",
    "cxx_spell_field_other_scope": "no symbol names a field's type",
    "cxx_c_function_left_namespace": "the name of an extern C function omits its scope",
    "cxx_default_argument_*_changed": "an Itanium name omits a function's result",
    "c_alias_of_*_retargeted": "C names omit the parameter types",
    "cxx_member_alias_of_*_result_other_type": "an Itanium name omits a function's "
    "result",
    "cxx_member_alias_of_*_field_other_type": "no symbol names a field's type",
    "cxx_member_alias_of_*_variable_other_type": "an Itanium name omits a "
    "variable's type, and both types have one size",
}

INLINE_COPY: Mapping[str, str] = {
    "cxx_functor_call_removed": "no copy of an inlined member function is exported",
}

#: Edits whose false cause the symbol table alone cannot tell from the true one.
CAUSE_UNSEEN: Mapping[str, str] = {
    "cxx_result_became_std_string": "the symbol table shows a new ABI tag and not "
    "the result type it comes from",
}

CLANG_UNRECORDED: Mapping[str, str] = {
    "c_array_bound_dropped": "Clang folds the header's declaration into the "
    "definition, which keeps the bound",
    "c_definition_withdrawn": "Clang leaves out a declaration no code uses",
    "cxx_copies_deleted": "Clang records no deleted copy of a class it only declares",
    "cxx_copies_deleted_behind_reference": "Clang records no deleted copy of a class it only declares",
    "cxx_data_base*": "Clang only declares a class whose definition no code needs",
    "cxx_c_function_left_namespace": "Clang omits the scope of an extern C function",
    "cxx_reach_base_*grown": "Clang only declares a class whose definition no code "
    "needs, and leaves out its bases",
}

_OPAQUE = "a header that defines the type for clients gives the same debug info"
_LOCAL = "a constant private to a source file gives the same debug info"
_UNUSED = "the type may only have gone out of use in the library"

MAY_BE_HARMLESS: Mapping[str, str] = {
    "c_floating_constant_to_other_macro": "an object of one file is not public there",
    "c_string_constant_to_other_macro": "an object of one file is not public there",
    "c_tag_re*": _UNUSED,
    "cxx_empty_base_added_to_aggregate": "a class that no header defines for clients "
    "gives the same debug info",
    "cxx_moved_*_name_gone": _UNUSED,
    "c_constant_*": _LOCAL,
    "c*_version_string_grew": _LOCAL,
    "cxx_version_string_became_pointer": _LOCAL,
    "cxx_helper_became_function_object": "an uncalled inline function is left out, "
    "and the object looks like an added constant",
    "cxx_constant_retyped": _LOCAL,
    "cxx_member_constant_*_other_value": "an enum no code uses is left out",
    "cxx_public_static_constant_retyped": "GCC records no access on a constexpr member",
    "cxx_version_namespace_left_a_name_behind": "the new version may declare the "
    "name as an uncalled inline function, which is left out",
    "c_variable_became_accessor_*": "the variable may have been private already",
    "cxx_reach_template_argument_grown": "GCC 14 only declares an instance that no "
    "code completes, and leaves out its argument; GCC 13 records both",
}

GCC_UNDECIDED: Mapping[str, str] = {
    "c_variable_alignment_*_raised": "the address of the old object may allow 64 "
    "bytes by chance, and GCC records no alignment that only a definition states",
}

MAY_BE_IMPORTED: Mapping[str, str] = {
    "cxx_functor_call_removed": "debug info does not record whether a header gives "
    "clients the body",
}

MAY_BREAK: Mapping[str, str] = {
    "c*_rec_opaque_*": _OPAQUE,
    "cxx_rec_private_nested_*": _OPAQUE,
    "c_system_typedef_last_use_gone": _UNUSED,
    "cxx_virtual_appended_to_final": "debug info does not record a final class",
}


def matching(table: Mapping[str, str], name: str) -> str:
    """The reason *table* gives for the edit *name*, or an empty string."""
    return next((why for glob, why in table.items() if fnmatchcase(name, glob)), "")


def excuse(step: Step) -> str:
    """Why debug info alone cannot decide *step*, or an empty string."""
    if step.compatible:
        return matching(MAY_BREAK, step.name)
    return matching({**UNRECORDED, **MAY_BE_HARMLESS}, step.name)


def _headerless(config: Config) -> bool:
    return "H" not in config.evidence_set.atoms


def _symbols_only(config: Config) -> bool:
    return not {"H", "D"} & config.evidence_set.atoms


def _headerless_by(family: str) -> Callable[[Config], bool]:
    return lambda config: _headerless(config) and config.producer.family == family


def _inlined(config: Config) -> bool:
    return _symbols_only(config) and config.flags.opt != "O0"


def headerless_rules(
    step: Step, forbidden: tuple[EntityClaim, ...] = ()
) -> tuple[Rule, ...]:
    """What a comparison without headers owes for *step*, narrowest evidence first.

    Evidence that cannot decide the edit excuses silence, not a false cause: the
    *forbidden* claims stand in every lane that shows the true one.
    """
    nothing: dict[str, object] = {
        "expected": frozenset(),
        "any_of": (),
        "claims": forbidden,
        "verdict_min": "NO_CHANGE",
    }
    if step.compatible:
        if why := excuse(step):
            # Either answer is honest here, so no verdict is a false positive.
            undecided = {**nothing, "verdict_max": None, "undecided": why}
            return (Rule(_headerless, undecided, why),)
        return ()
    unseen = {**nothing, "observable": False}
    if why := excuse(step):
        return (Rule(_headerless, unseen, why),)
    rules: tuple[Rule, ...] = ()
    if why := matching(SYMBOLS_KEPT, step.name):
        rules = (Rule(_symbols_only, unseen, why),)
    if why := matching(CAUSE_UNSEEN, step.name):
        rules += (Rule(_symbols_only, {"claims": ()}, why),)
    if why := matching(INLINE_COPY, step.name):
        rules += (Rule(_inlined, unseen, why),)
    for family, table in (("clang", CLANG_UNRECORDED), ("gcc", GCC_UNDECIDED)):
        if why := matching(table, step.name):
            rules += (Rule(_headerless_by(family), unseen, why),)
    if step.bounds[0] == "API_BREAK":
        risk: dict[str, object] = {"verdict_min": "COMPATIBLE_WITH_RISK"}
        if matching(MAY_BE_IMPORTED, step.name):
            risk["verdict_max"] = None
        rules += (Rule(_headerless, risk, "without headers a source break is a risk"),)
    return rules
