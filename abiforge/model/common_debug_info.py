"""Which common edits a comparison without headers cannot decide, and why.

Debug info describes the library's object code. It says nothing about a header
declaration that code never uses, and not whether a header shows a type to
clients. The symbol table says less still. The tables state the consequences:

* ``UNRECORDED``: a breaking edit after which debug info and symbols are the same
  as before. Checked against ``readelf`` for every breaking edit, both ways.
* ``SYMBOLS_KEPT``: a breaking edit that debug info shows and the symbol table does
  not: every name, binding and object size stays. Checked against ``nm``.
* ``MAY_BE_HARMLESS``: a breaking edit whose debug info a harmless edit gives too.
* ``MAY_BE_IMPORTED``: a source break whose debug info a binary break gives too.
* ``MAY_BREAK``: a harmless edit whose debug info a breaking edit gives too.

A source break that is recorded still ends at ``COMPATIBLE_WITH_RISK`` at least:
without headers, whether clients saw the old declaration is unknown.
"""

from __future__ import annotations

from collections.abc import Mapping
from fnmatch import fnmatchcase

from abiforge.model.common_edits import Step
from abiforge.model.config import Config
from abiforge.model.expect import Rule
from abiforge.model.finding import EntityClaim

__all__ = [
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
    "c_variable_alignment_record_raised": "the address of the old object allows 64 "
    "bytes, and GCC records no alignment that only a definition states",
    "cxx_version_namespace_left_a_name_behind": "the new version may declare the "
    "name as an uncalled inline function, which is left out",
    "c_variable_became_accessor_*": "the variable may have been private already",
    "cxx_reach_template_argument_grown": "GCC 14 only declares an instance that no "
    "code completes, and leaves out its argument; GCC 13 records both",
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


def headerless_rules(
    step: Step, forbidden: tuple[EntityClaim, ...] = ()
) -> tuple[Rule, ...]:
    """What a comparison without headers owes for *step*, narrowest evidence first.

    Evidence that cannot decide the edit excuses silence, not a false cause: the
    *forbidden* claims stand in every lane.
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
    if step.bounds[0] == "API_BREAK":
        risk: dict[str, object] = {"verdict_min": "COMPATIBLE_WITH_RISK"}
        if matching(MAY_BE_IMPORTED, step.name):
            risk["verdict_max"] = None
        rules += (Rule(_headerless, risk, "without headers a source break is a risk"),)
    return rules
