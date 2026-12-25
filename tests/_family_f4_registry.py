# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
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

"""The H4 heuristic registry: oracle cells and non-heuristic exemptions.

Since design-hardening Phase 5 the *runtime* registry
(``abicheck.model.name_heuristics``, catalogued by
``abicheck.policy.name_heuristics``) is the registration point. Every key
produced by :func:`_family_f4_inventory.heuristic_site_inventory` is either

* resolved by :func:`_family_f4_resolve.resolve_site` to a registered
  heuristic (derived from the live registry -- no row here), or
* an exemption row in :data:`HEURISTICS` naming a category from
  :data:`EXEMPTION_REASONS`: a spelling check that is *not* a naming
  convention (a mangling grammar, a C++ type spelling, abicheck's own key
  format, a user-written rule, a format sniff, a platform-defined name).

There is no "uncategorized"/``convention`` category any more: a site that
decides from a naming convention must be registered at runtime with its
effect, and a severity-raising one with its structural fact.
:data:`COVERED` holds the FP/FN/control cells per registered heuristic id.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Covered:
    """FP/FN/control oracle cells for one registered heuristic."""

    fp_cells: tuple[str, ...]
    fn_cells: tuple[str, ...]
    control_cells: tuple[str, ...]
    bugs: tuple[int, ...] = ()


#: Keyed by runtime heuristic id. Every severity-raising heuristic must be here.
COVERED: dict[str, Covered] = {
    "release_number_macro": Covered(
        fp_cells=(
            "release_macro.fp.no_release_beside_it",
            "release_macro.fp.an_earlier_release",
        ),
        fn_cells=("release_macro.fn.contract_of_the_same_stem",),
        control_cells=("release_macro.control.later_release",),
    ),
    "typedef_respelling": Covered(
        fp_cells=("respell.fp.typedef_to_its_encoded_type",),
        fn_cells=("respell.fn.typedef_to_a_different_type",),
        control_cells=("respell.control.builtin_change",),
        bugs=(1519,),
    ),
    "enum_sentinel": Covered(
        fp_cells=("sentinel.fp.mid_list_max_name",),
        fn_cells=(
            "sentinel.fn.near_miss_MAXIMUM_SIZE",
            "sentinel.fn.near_miss_BACKEND",
            "sentinel.fn.near_miss_BLAST",
        ),
        control_cells=("sentinel.control.true_sentinel",),
        bugs=(1411,),
    ),
    "serialization_tag": Covered(
        fp_cells=("tag.fp.format_tag_lookalike",),
        fn_cells=("tag.fn.untagged_value_swap",),
        control_cells=("tag.control.registry_swap",),
        bugs=(1411,),
    ),
    "experimental_namespace": Covered(
        fp_cells=("experimental.fp.promotion_signature_mismatch",),
        fn_cells=(
            "experimental.fn.segment_near_miss_suffix",
            "experimental.fn.segment_near_miss_camel",
        ),
        control_cells=("experimental.control.promotion",),
        bugs=(1411,),
    ),
    "internal_namespace": Covered(
        fp_cells=(
            "internal_ns.fp.reached_by_pointer_detail",
            "internal_ns.fp.reached_by_pointer_impl",
        ),
        fn_cells=("internal_ns.fn.segment_near_miss",),
        control_cells=("internal_ns.control.header_seed_vetoed",),
        bugs=(1231,),
    ),
    "internal_type_leak": Covered(
        fp_cells=("internal_leak.fp.unreachable",),
        fn_cells=("internal_leak.fn.segment_near_miss",),
        control_cells=("internal_leak.control.reached_by_value",),
    ),
    "internal_template_leak": Covered(
        fp_cells=("internal_template.fp.instantiation_added",),
        fn_cells=("internal_template.fn.segment_near_miss",),
        control_cells=("internal_template.control.instantiation_removed",),
    ),
    "pimpl_renamed_member": Covered(
        fp_cells=(
            "pimpl.fp.no_inline_accessor",
            "pimpl.fp.longer_identifier",
            "pimpl.fp.unrelated_namespace",
        ),
        fn_cells=("pimpl.fn.segment_near_miss",),
        control_cells=("pimpl.control.inline_accessor",),
    ),
    "experimental_removal": Covered(
        fp_cells=("experimental.control.promotion",),
        fn_cells=(
            "experimental.fn.segment_near_miss_suffix",
            "experimental.fn.segment_near_miss_camel",
        ),
        control_cells=("experimental.fp.promotion_signature_mismatch",),
    ),
    "prefix_rename": Covered(
        fp_cells=("prefix_rename.fp.old_names_kept",),
        fn_cells=("prefix_rename.fn.suffixed",),
        control_cells=("prefix_rename.control.prefixed",),
    ),
    "sycl_overload_removal": Covered(
        fp_cells=("sycl.fp.family_kept",),
        fn_cells=("sycl.fn.near_miss_queue",),
        control_cells=("sycl.control.family_removed",),
    ),
    "bundle_soname_cohort": Covered(
        fp_cells=("bundle.fp.soname_unread",),
        fn_cells=("bundle.fn.lockstep_bump",),
        control_cells=("bundle.control.skew",),
    ),
    "inline_namespace_move": Covered(
        fp_cells=("inline_ns.fp.added_beside_old",),
        fn_cells=("inline_ns.fn.segment_near_miss",),
        control_cells=("inline_ns.control.moved",),
    ),
}

EXEMPTION_REASONS: dict[str, str] = {
    "grammar": (
        "parses a documented symbol-encoding grammar (Itanium/MSVC mangling, "
        "Mach-O underscore, ELF decoration, GCC [abi:] tags); the spelling is "
        "the representation, not a naming convention -- F3 owns its identity cells"
    ),
    "spelling": (
        "tokenizes or canonicalizes a C/C++ spelling (cv-qualifiers, "
        "declarators, operators, template arguments, auto/lambda/decltype); the "
        "decision is made on the canonical form, not on a name's shape"
    ),
    "own_format": (
        "parses abicheck's own serialized key/schema/field-name format (graph "
        "node ids, change keys, {ctor}/{dtor} placeholders, report fields)"
    ),
    "user_rule": (
        "a user-stated selector/glob/prefix from a policy, suppression file or "
        "caller argument; the rule is the contract the user asked for"
    ),
    "sniff": (
        "input-format sniffing (file extension/JSON shape) that selects a "
        "loader and decides no finding"
    ),
    "platform": (
        "a toolchain/platform naming contract (GLIBC_ version nodes, $ORIGIN, "
        "kABI _GPL, cxx11 ABI tag, the std:: namespace) where the name *is* "
        "the documented interface"
    ),
}

#: One row per inventoried site that is NOT a registered heuristic, naming its
#: exemption category (maintained by hand -- the completeness test says what
#: to add or drop).
HEURISTICS: dict[str, str] = {
    # Special members, source-name rows and the `operator delete[]` encoding.
    "abicheck.compare.array_cookie::<module>::re:'_ZN.+daE(?P<parameters>.+)'": "grammar",
    "abicheck.compare.implicit_member_surface::<module>::re:'<.*>'": "spelling",
    "abicheck.compare.implicit_member_surface::_operation_owner::affix.endswith:'E'": "grammar",
    "abicheck.compare.implicit_member_surface::_operation_owner::affix.startswith:leaf.lstrip('~') + 'I'": "grammar",
    "abicheck.compare.implicit_member_surface::_special_operation::affix.endswith:'&&'": "spelling",
    "abicheck.compare.implicit_member_surface::_special_operation::affix.endswith:'&'": "spelling",
    "abicheck.compare.declaration_equality::<module>::re:'\\\\b_Z\\\\w+'": "grammar",
    "abicheck.compare.declaration_equality::renamer::re:'(?<!\\\\w)(?<!\\\\w::)(?:' + '|'.join((re.escape(n) for n in sorted(name...": "spelling",
    "abicheck.compare.declaration_equality::same_class_rows.rows::re:f'{re.escape(name)}(?!\\\\w)'": "spelling",
    "abicheck.compare.declaration_equality::same_class_rows::affix.startswith:keys.SPECIAL_MEMBERS": "own_format",
    "abicheck.compare.inline_namespace_move::inline_namespace_moves::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.reexported_names::_moved::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.reexported_names::enumerators_offered::affix.endswith:f'{target}::{member.name}'": "spelling",
    "abicheck.compare.reexported_names::reexported_names::affix.startswith:(prefix := f'{target}::')": "spelling",
    "abicheck.compare.scope_names::_declares_a_use::re:f\"(?<!\\\\w){re.escape(name.rpartition('::')[2])}(?!\\\\w)\"": "spelling",
    "abicheck.compare.scope_names::_in_library::re:f'_Z(?:N[rVKRO]*{encoded}|T[VSIT]{nested}{encoded})'": "grammar",
    "abicheck.compare.scope_lookup::ScopeLookup._functions::affix.endswith:'operator'": "spelling",
    "abicheck.compare.scope_lookup::ScopeLookup._functions::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.short_names::_boundary_changes::affix.startswith:f'{home}::'": "spelling",
    "abicheck.compare.short_names::_boundary_changes::affix.startswith:f'{parent}::'": "spelling",
    "abicheck.compare.short_names::_spelled::re:f\"(?<!\\\\w)(?<!::)(?:{'|'.join(map(re.escape, names))})(?!\\\\w)\"": "spelling",
    "abicheck.compare.short_names::_slots::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.type_identity_changes::_function_changes::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.type_identity_changes::identity_change::re:f'(?:\\\\w+::)*{re.escape(leaf)}(?!\\\\w)'": "spelling",
    "abicheck.compare.template_functions::_paired::affix.endswith:CONSTRUCTOR": "own_format",
    "abicheck.compare.source_names::_namespace_aliases::affix.startswith:prefix": "spelling",
    "abicheck.compare.source_names::_selected_patterns::affix.startswith:prefix": "own_format",
    "abicheck.compare.source_names::_tls_wrapper::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.template_pattern_rows::_row_key::affix.startswith:f'~{scope[-1]}'": "spelling",
    "abicheck.compare.template_pattern_rows::_symbol::affix.endswith:f'::{CONSTRUCTOR}'": "own_format",
    "abicheck.diff_cxx_rules::virtual_signature_key::affix.startswith:'~'": "spelling",
    # Delimiters, tags and literal bounds in C declarators are C type spelling.
    "abicheck.compare.typedef_type_identity::<module>::re:'\\\\s*(\\\\.\\\\.\\\\.|[A-Za-z_]\\\\w*|\\\\d+|[*()\\\\[\\\\],])'": "spelling",
    "abicheck.compare.callable_pointee_cv::<module>::re:'(\\\\(\\\\s*(?:[\\\\w:<>, ]*::\\\\s*)?[*&^][^()]*)\\\\(\\\\)\\\\s*\\\\)'": "spelling",
    "abicheck.compare.callable_pointee_cv::<module>::re:'::\\\\s*\\\\*|\\\\*|&&|&|\\\\^|const\\\\b|volatile\\\\b'": "spelling",
    "abicheck.compare.callable_pointee_cv::<module>::re:'\\\\(\\\\s*(?P<group>(?:[\\\\w:<>, ]*::\\\\s*)?[*&^](?:[*&^\\\\s]|const\\\\b|vol...": "spelling",
    "abicheck.compare.callable_pointee_cv::callable_pointer_levels.shape::re:'\\\\s+|const\\\\b|volatile\\\\b'": "spelling",
    "abicheck.compare.alias_meaning::<module>::re:'(?:::)?[A-Za-z_]\\\\w*(?:::[A-Za-z_]\\\\w*)*'": "spelling",
    "abicheck.compare.alias_meaning::<module>::re:'[({@$?]|\\\\b(?:lambda|unnamed|anonymous)\\\\b'": "spelling",
    "abicheck.compare.alias_meaning::<module>::re:'\\\\b(?:auto|decltype|typeof|__typeof__)\\\\b'": "spelling",
    "abicheck.compare.alias_meaning::AliasMeanings._reported::affix.removeprefix:'::'": "spelling",
    "abicheck.compare.covariant_return::_record::affix.removeprefix:'::'": "spelling",
    "abicheck.compare.covariant_return::_records_named::affix.endswith:f'::{name}'": "spelling",
    "abicheck.compare.overload_exact_match::tie_of::affix.startswith:'_Z'": "grammar",
    "abicheck.policy.export_surface_changes::_LibraryFriends.defines::affix.removeprefix:FRIEND_CLASS": "own_format",
    "abicheck.policy.export_surface_changes::_LibraryFriends.defines::affix.startswith:FRIEND_CLASS": "own_format",
    "abicheck.compare.cxx_type_identity::<module>::re:'(0|[1-9]\\\\d*|0[xX][0-9a-fA-F]+)[uUlLzZ]*'": "spelling",
    "abicheck.compare.cxx_type_identity::<module>::re:'\\\\s*(\\\\.\\\\.\\\\.|::|&&|[A-Za-z_]\\\\w*|\\\\d\\\\w*|[-*&()\\\\[\\\\],<>])'": "spelling",
    "abicheck.compare.cxx_type_identity::<module>::re:'__param_(\\\\d+)'": "own_format",
    "abicheck.compare.cxx_type_identity::<module>::re:'type-param-(\\\\d+)(?![-\\\\d])'": "own_format",
    "abicheck.compare.cxx_type_identity::CxxTypeNames.__init__::affix.startswith:(USING, USING_DIRECTIVE)": "own_format",
    "abicheck.compare.cxx_type_identity::CxxTypeNames._candidates::affix.endswith:'::' + bare": "spelling",
    "abicheck.compare.cxx_type_identity::CxxTypeNames._candidates::affix.removeprefix:'::'": "spelling",
    "abicheck.compare.cxx_type_identity::CxxTypeNames._enclosing::affix.startswith:'::'": "spelling",
    "abicheck.compare.cxx_type_identity::CxxTypeNames._named::affix.removeprefix:'::'": "spelling",
    "abicheck.compare.cxx_type_identity::CxxTypeNames._named::affix.removeprefix:'std::'": "spelling",
    "abicheck.compare.cxx_type_identity::CxxTypeNames._own::affix.startswith:'::'": "spelling",
    "abicheck.compare.cxx_type_identity::CxxTypeNames._read_declaration::affix.removeprefix:'std::'": "spelling",
    "abicheck.compare.cxx_type_identity::_template_base::affix.endswith:'>'": "spelling",
    "abicheck.compare.cxx_type_identity::scope_of::re:'\\\\)[^)]*$'": "own_format",
    "abicheck.compare.pattern_member_types::<module>::re:'(?:(?<=[\\\\w>])\\\\s+|(?<=\\\\*)\\\\s*)(?:const|volatile)$'": "spelling",
    "abicheck.compare.pattern_member_types::<module>::re:'(?:::)?[A-Za-z_][\\\\w:]*(?: [a-z]+)*'": "spelling",
    "abicheck.compare.pattern_member_types::<module>::re:'(?<![\\\\w:$-])(?:struct|class|union|enum)\\\\s+([A-Za-z_:][\\\\w:]*)'": "spelling",
    "abicheck.compare.pattern_member_types::<module>::re:'(?<![\\\\w:$-])(?<!struct )(?<!enum )(?:::)?[A-Za-z_]\\\\w*(?:::[A-Za-z_...": "spelling",
    "abicheck.compare.pattern_member_types::<module>::re:'^(?:const|volatile)\\\\s+'": "spelling",
    "abicheck.compare.pattern_member_types::<module>::re:'type-param-(\\\\d+)(?![-\\\\d])'": "own_format",
    "abicheck.compare.pattern_member_types::<module>::re:f'(?<![\\\\w:]){_WORD}(?: {_WORD})+(?![\\\\w:])'": "spelling",
    "abicheck.compare.pattern_member_types::PatternAliases._named::affix.removesuffix:'<'": "spelling",
    "abicheck.compare.pattern_member_types::PatternAliases.parameter::affix.removesuffix:'='": "own_format",
    "abicheck.compare.pattern_member_types::_ends::affix.endswith:f'::{name}'": "spelling",
    "abicheck.compare.pattern_member_types::_ends::affix.removeprefix:'::'": "spelling",
    "abicheck.compare.pattern_parameter_defaults::with_pattern_defaults::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.slot_types::SlotTypes._scope::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.typedef_type_identity::_written_name::affix.removeprefix:'? '": "own_format",
    "abicheck.compare.typedef_type_identity::_written_name::affix.removeprefix:'record '": "own_format",
    "abicheck.policy.export_surface_changes::<module>::re:'(?<![~\\\\w])[A-Za-z_]\\\\w*$'": "spelling",
    "abicheck.policy.export_surface_changes::<module>::re:'[A-Za-z_]\\\\w*'": "spelling",
    "abicheck.policy.export_surface_changes::_library_only_private_methods::affix.startswith:'<'": "spelling",
    "abicheck.policy.export_surface_changes::_library_only_private_methods::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.abi_equivalent_retype::_c_record_field_target::affix.removeprefix:'struct '": "spelling",
    "abicheck.compare.abi_equivalent_retype::_c_record_field_target::affix.removeprefix:'union '": "spelling",
    "abicheck.compare.c_fixed_array_spelling::_complex_array::re:'\\\\[\\\\s*([0-9]+)\\\\s*\\\\]'": "spelling",
    "abicheck.compare.c_value_slots::_callback_slots::affix.startswith:'('": "spelling",
    "abicheck.compare.c_value_slots::_callback_slots::re:'\\\\(\\\\s*\\\\*'": "spelling",
    "abicheck.compare.c_value_slots::has_nested_c_value_type::affix.endswith:'*'": "spelling",
    "abicheck.compare.c_vla_parameters::<module>::re:'[a-zA-Z0-9_()+*\\\\- /%\\\\t]+'": "spelling",
    "abicheck.compare.c_vla_parameters::<module>::re:'\\\\[([^\\\\[\\\\]]+)\\\\]'": "spelling",
    "abicheck.compare.c_vla_parameters::<module>::re:_ELEMENT + '\\\\s*\\\\(\\\\s*' + _POINTER + '\\\\)\\\\s*' + _BOUNDS": "spelling",
    "abicheck.compare.c_vla_parameters::<module>::re:_ELEMENT + _BOUNDS + '\\\\s*' + _POINTER": "spelling",
    "abicheck.compare.variables::<module>::re:'(?:\\\\[[1-9][0-9]*\\\\])+'": "spelling",
    "abicheck.compare.vector_calling_convention::_aggregate_vector_bytes::affix.endswith:'[1]'": "spelling",
    "abicheck.compare.vector_calling_convention::_record::affix.startswith:('struct ', 'union ')": "spelling",
    # An enumeration constant as a template argument, by value.
    "abicheck.compare.uninstantiated_records::<module>::re:'(?<=[<,])(?:[A-Za-z_][\\\\w:]*\\\\((-?\\\\d+)\\\\)|\\\\([A-Za-z_][\\\\w:]*\\\\)(-?...": "spelling",
    # The type name and the scopes of a by-value slot, and C++ mangling.
    "abicheck.compare.enum_conversion::<module>::re:'[A-Za-z_]\\\\w*(?:\\\\s*::\\\\s*[A-Za-z_]\\\\w*)*'": "spelling",
    "abicheck.compare.enum_conversion::_named::re:'[^\\\\w\\\\s:]'": "spelling",
    "abicheck.compare.enum_conversion::_named::re:'\\\\s'": "spelling",
    "abicheck.compare.enum_conversion::_aliased::affix.endswith:f'::{name}'": "spelling",
    "abicheck.compare.enum_conversion::_c_interface::affix.startswith:('_Z', '?')": "grammar",
    # llvm.* is reserved by the LLVM IR language for compiler intrinsics.
    "abicheck.compare.llvm_bitcode::_global_import_changes::affix.startswith:'llvm.'": "grammar",
    "abicheck.compare.llvm_bitcode::_import_changes::affix.startswith:'llvm.'": "grammar",
    # C++ global qualification and SPIR-V signature attributes are grammar.
    "abicheck.compare.debug_type_scope::_public_partial_specializations::affix.removeprefix:'::'": "grammar",
    "abicheck.compare.sycl_linkage::<module>::re:' (?:zeroext|signext)(?=,|\\\\))'": "grammar",
    # A qualified C++ standard-library container type spelling.
    "abicheck.compare.constant_initializers::<module>::re:'(?:const\\\\s+)?(?P<scope>std::(?:(?:__\\\\w+)::)?)?(?:unordered_)?(?:mu...": "spelling",
    # A kernel name a consumer cannot spell: an Itanium local entity (_ZTSZ)
    # or the DPC++ runtime's sycl::_V1::detail namespace (compare/sycl_kernels).
    "abicheck.compare.sycl_kernels::_nameable::affix.startswith:_UNNAMEABLE": "grammar",
    # The DPC++ runtime's own namespace and SONAME (compare/sycl_runtime_objects).
    "abicheck.compare.sycl_runtime_objects::_is_sycl_runtime::affix.startswith:'libsycl'": "platform",
    "abicheck.compare.sycl_runtime_objects::is_sycl_runtime_header_object::affix.startswith:_PREFIXES": "platform",
    # Itanium mangling grammar (nested-name 'N', std:: 'St', the '_Z' prefix,
    # a local entity's '_ZZ'), read structurally to pair instantiations and
    # to judge an exported instantiation's template (ADR-049 2026-12-06).
    "abicheck.compare.instantiation_replacement::_name_end::affix.startswith:'N'": "grammar",
    "abicheck.compare.instantiation_replacement::_name_end::affix.startswith:'St'": "grammar",
    "abicheck.compare.instantiation_replacement::instantiation_signature::affix.startswith:'_Z'": "grammar",
    "abicheck.policy.finding_disposition.python_surface::_is_api_content::affix.startswith:'python_'": "own_format",
    "abicheck.policy.public_template_instantiations::public_template_instantiation::affix.startswith:'_ZZ'": "grammar",
    # Itanium special names (vtable/typeinfo/VTT ``_ZT[VIST]``, thunks
    # ``_ZTh``/``_ZTv``/``_ZTc``, construction vtable ``_ZTC``): grammar the
    # class-artifact subject is read from.
    "abicheck.policy.public_template_instantiations::<module>::vocab:_CLASS_METADATA_PREFIXES": "grammar",
    "abicheck.policy.public_template_instantiations::artifact_subject::affix.startswith:'_ZTC'": "grammar",
    "abicheck.policy.public_template_instantiations::artifact_subject::affix.startswith:('_ZTh', '_ZTv', '_ZTc')": "grammar",
    "abicheck.policy.public_template_instantiations::artifact_subject::affix.startswith:_CLASS_METADATA_PREFIXES": "grammar",
    "abicheck.policy.public_template_instantiations::_msvc_instantiation::affix.startswith:'{'": "grammar",
    "abicheck.policy.public_template_instantiations::public_template_instantiation::affix.startswith:'?'": "grammar",
    "abicheck.policy.public_template_instantiations::public_template_instantiation::affix.startswith:'__Z'": "grammar",
    # entity_name_components' own '{ctor}'/'{op:...}' placeholder components.
    "abicheck.policy.public_template_instantiations::_matched_template::affix.startswith:'{'": "own_format",
    "abicheck.policy.public_template_instantiations::public_template_instantiation::affix.startswith:'{'": "own_format",
    # A demangled C++ function name's parameter list, trailing qualifiers,
    # operator names and own template argument list: C++ declarator spelling.
    "abicheck.compare.trivial_copy_use::<module>::re:'[\\\\w:]+'": "spelling",
    "abicheck.compare.trivial_copy_use::_Uses.__init__::re:f'(?<!\\\\w){re.escape(record.name)}(?!\\\\w|::)(\\\\s*(?:const\\\\s*)?[*&])?'": "spelling",
    "abicheck.compare.trivial_copy_use::_class_spelling::re:'\\\\[[^\\\\]]*\\\\]'": "spelling",
    # C++ spelling of a scalar type and of a conversion-function template, and
    # the mangled scope of a template instance (`BoxIiE`).
    "abicheck.compare.operator_operands::<module>::re:'\\\\w+'": "spelling",
    "abicheck.compare.operator_operands::<module>::re:'(?P<owner>.+)::operator (?!new\\\\b|delete\\\\b|co_await\\\\b)[^(]'": "spelling",
    "abicheck.compare.operator_operands::_mangled_as::affix.startswith:f'{leaf}I'": "grammar",
    # CastXML writes a destructor's key as `~ns::T`.
    "abicheck.compare.trivial_copy_use::_destroyed_class::affix.startswith:'~'": "own_format",
    # C++ type spellings: a list constructor's element type, a value-initialized
    # default argument and an unsigned integer.
    "abicheck.compare.aggregate_initialization::<module>::re:'\\\\binitializer_list<(?P<type>.*)>'": "spelling",
    "abicheck.compare.aggregate_initialization::_defaults_like::affix.endswith:('{}', '()')": "spelling",
    "abicheck.compare.aggregate_initialization::_takes::affix.startswith:'u'": "spelling",
    # The names in a member's type, and the scopes a bare one may be in.
    "abicheck.compare.member_types::<module>::re:'[A-Za-z_]\\\\w*(?:::[A-Za-z_]\\\\w*)*'": "spelling",
    "abicheck.compare.member_types::_Side.meanings::affix.endswith:f'::{name}'": "spelling",
    "abicheck.compare.overload_set_key::_without_own_arguments::affix.endswith:'>'": "spelling",
    "abicheck.compare.overload_set_key::_without_parameters::affix.endswith:')'": "spelling",
    "abicheck.compare.overload_set_key::<module>::re:'(?:\\\\)|&|\\\\bconst|\\\\bvolatile|\\\\s)$'": "spelling",
    "abicheck.compare.overload_set_key::<module>::re:'(?:^|::)operator(?!\\\\w)'": "spelling",
    "abicheck.compare.overload_set_key::_declarator::affix.endswith:')'": "spelling",
    "abicheck.compare.overload_set_key::_operator_without_arguments::affix.endswith:'>'": "spelling",
    "abicheck.compare.overload_set_key::_operator_without_arguments::affix.startswith:' '": "spelling",
    "abicheck.compare.instantiation_replacement::<module>::re:'S[0-9A-Z]*_'": "grammar",
    "abicheck.compare.instantiation_replacement::<module>::re:'[a-z]|D[a-z]'": "grammar",
    "abicheck.compare.instantiation_replacement::_name_key::affix.startswith:'_Z'": "grammar",
    "abicheck.policy.public_template_instantiations::<module>::re:'[A-Za-z_]\\\\w*(?:::[A-Za-z_]\\\\w*)*'": "spelling",
    "abicheck.policy.public_template_instantiations::_arguments_are_public::affix.startswith:'std::'": "spelling",
    "abicheck.compare.overload_set_key::_without_parameters::affix.endswith:'operator' + qual": "spelling",
    "abicheck.compare.overload_set_key::_without_parameters::affix.endswith:'operator()'": "spelling",
    "abicheck.compare.overload_set_key::_without_parameters::affix.endswith:qual": "spelling",
    "abicheck.diff_build_config::detect_consumer_probe_rejected::affix.startswith:prefix": "own_format",
    "abicheck.diff_build_config::detect_consumer_probe_rejected::re:':\\\\d+(?::\\\\d+)?: error:'": "platform",
    # A member function's Itanium scope, naming the record whose members
    # still exist (compare/live_member_scopes): mangling grammar.
    "abicheck.compare.live_member_scopes::live_member_scopes::affix.startswith:'_Z'": "grammar",
    # An array bound's spacing ("char [8]" vs "char[8]"): C++ type spelling.
    "abicheck.diff_helpers::_normalize_type_spelling::re:'\\\\s*\\\\[\\\\s*'": "spelling",
    "abicheck.diff_helpers::_normalize_type_spelling::re:'\\\\s*\\\\]'": "spelling",
    # The vector-math library selection flags (-mveclibabi=, -fveclib=) in a
    # DW_AT_producer flag set: the compiler's own flag spelling.
    "abicheck.compare.toolchain_flags::advanced_change_grade::affix.startswith:_CALLEE_LIBRARY_VECTOR_FLAGS": "platform",
    # A SPELLING_MIGRATIONS row's retired function-name prefixes (castxml's
    # compiler-declared __builtin_*, reserved to the implementation) between
    # operands that straddle the retiring generation (policy/retired_function_drift).
    "abicheck.policy.retired_function_drift::demote_retired_function_drift::affix.startswith:retired_prefixes": "platform",
    # The dual-ABI pairing key canonicalizes libstdc++'s basic_string
    # spellings (and whitespace) in a demangled C++ name: a type spelling.
    "abicheck.compare.glibcxx_dual_abi::<module>::re:'std::basic_string<\\\\s*(?P<ch>' + '|'.join(_CHAR_TYPES) + ')\\\\s*,\\\\s*...": "spelling",
    "abicheck.compare.glibcxx_dual_abi::<module>::re:'std::basic_string<\\\\s*(?P<ch>' + '|'.join(_CHAR_TYPES) + ')\\\\s*>'": "spelling",
    "abicheck.compare.glibcxx_dual_abi::normalize_dual_abi_spelling::re:'\\\\s+'": "spelling",
    "abicheck.diff_bit_int::<module>::re:'\\\\b_BitInt\\\\s*(?:\\\\(\\\\s*(\\\\d+)\\\\s*\\\\)|\\\\[\\\\s*(\\\\d+)-bit storage\\\\s*\\...": "spelling",
    "abicheck.checker::compare::affix.startswith:'rename:'": "own_format",
    "abicheck.model.change::<module>::re:'^[A-Za-z0-9][A-Za-z0-9._-]*@[A-Za-z0-9][A-Za-z0-9._-]*#[A-Za-z0-9][A...": "own_format",
    'abicheck.classify::AbiJsonClassifier::re:\'(?=[\\\\s\\\\S]*"schema_version"\\\\s*:\\\\s*\\\\d+)(?=[\\\\s\\\\S]*"(?:sections|s...': "sniff",
    "abicheck.classify::AbiJsonClassifier::re:'(^|[,{])\\\\s*\"library\"\\\\s*:'": "sniff",
    "abicheck.classify::BinaryExtensionClassifier::re:'\\\\.(?:so(?:\\\\.\\\\d+)*|dll|dylib|pyd)$'": "sniff",
    "abicheck.classify::DebugCompanionClassifier::re:'\\\\.(?:debug|dsym)$'": "sniff",
    "abicheck.classify::FallbackSniffClassifier.accepts::affix.startswith:'{'": "sniff",
    "abicheck.compare.edge_query::<module>::re:'Z(?:T[VISTFH]|Th[n0-9_]*|Tv[n0-9_]*|Tc[hv0-9n_]*|GV)?N?[KVr]*(?:S[ta...": "own_format",
    "abicheck.compare.edge_query::EdgeEvidence._resolve_debug::affix.startswith:DEBUG_TYPE_PREFIX": "own_format",
    "abicheck.compare.edge_query::EdgeEvidence._resolve_exports::affix.startswith:BINARY_SYMBOL_PREFIX": "own_format",
    "abicheck.compare.edge_query::EdgeEvidence._resolve_header_edge::affix.startswith:'header://'": "own_format",
    "abicheck.compare.edge_query::EdgeEvidence._resolve_linker_name::affix.startswith:'symbol://'": "own_format",
    "abicheck.compare.export_owner_resolution::_placeholder_owner::affix.startswith:_CTOR_PLACEHOLDER_PREFIX": "own_format",
    "abicheck.compare.export_owner_resolution::_placeholder_owner::affix.startswith:_DTOR_PLACEHOLDER_PREFIX": "own_format",
    "abicheck.compare.manifest_tu_scope::manifest_tu_scope_field._rel::affix.startswith:_base_dir_prefix": "own_format",
    "abicheck.compare.manifest_tu_scope::manifest_tu_scope_field::affix.endswith:os.sep": "own_format",
    "abicheck.compare.namespace_move::_declaring_entity::affix.endswith:suffix": "spelling",
    "abicheck.compare.namespace_shape_detectors::_batch_demangle_public.compute::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.namespace_shape_detectors::_qualified_function_name::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.naming_conventions::_strip_param_decorators::re:'\\\\bconst\\\\b|\\\\bvolatile\\\\b'": "spelling",
    "abicheck.compare.parameter_spellings::<module>::re:'(?P<prefix>(?:(?:enum|const|volatile)\\\\s+)*)(?P<name>(?:::)?[A-Za-z_...": "spelling",
    "abicheck.compare.parameter_spellings::_enum_spelling::affix.endswith:'::' + relative": "spelling",
    "abicheck.compare.parameter_spellings::_enum_spelling::affix.removeprefix:'::'": "spelling",
    "abicheck.compare.parameter_spellings::_enum_spelling::affix.startswith:'::'": "spelling",
    "abicheck.compare.opaque_struct_downgrade::struct_change_record_name::affix.endswith:f'::{c.field_name}'": "spelling",
    "abicheck.compare.opaque_types::<module>::re:'(?:\\\\s+|\\\\bconst\\\\b|\\\\bvolatile\\\\b)*'": "spelling",
    "abicheck.compare.opaque_types::<module>::re:'\\\\s*'": "spelling",
    "abicheck.compare.opaque_types::<module>::re:'\\\\w+'": "spelling",
    "abicheck.compare.opaque_types::_skip_member_pointer_owner_scope::affix.startswith:'::'": "spelling",
    "abicheck.compare.spelling_pattern::<module>::re:'[A-Za-z0-9_]+'": "spelling",
    "abicheck.compare.spelling_pattern::_build_flat_spelling_pattern::re:_bounded(alternation)": "spelling",
    "abicheck.compare.spelling_pattern::_build_spelling_pattern::re:_bounded(body)": "spelling",
    "abicheck.compare.template_surface::<module>::re:'\\\\[abi:[^\\\\]]*\\\\]'": "grammar",
    "abicheck.compare.template_surface::<module>::re:'\\\\boperator\\\\s*(?:<=>|<<=|>>=|<<|>>|<=|>=|->\\\\*?|<|>)'": "spelling",
    "abicheck.compare.template_surface::_needs_demangle::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.template_surface::_needs_demangle::affix.startswith:'operator'": "spelling",
    "abicheck.policy.template_default_changes::<module>::re:'(?<![\\\\w:])(::)?((?:\\\\w+::)*\\\\w+)\\\\s*<'": "spelling",
    "abicheck.diff_abi_tags::<module>::re:'B(\\\\d+)([A-Za-z0-9_]+)'": "grammar",
    "abicheck.diff_atomic::<module>::re:'\\\\b_Atomic\\\\b'": "spelling",
    "abicheck.diff_char8t::<module>::re:'\\\\bchar8_t\\\\b'": "spelling",
    "abicheck.diff_cpp_patterns::<module>::re:'::operator(?![A-Za-z0-9_])'": "spelling",
    "abicheck.diff_cpp_patterns::_extract_soname_major::re:'-(\\\\d+)\\\\.dll$'": "spelling",
    "abicheck.diff_cpp_patterns::_extract_soname_major::re:'\\\\.(\\\\d+)\\\\.dylib$'": "spelling",
    "abicheck.diff_cpp_patterns::_extract_soname_major::re:'\\\\.so\\\\.(\\\\d+)$'": "spelling",
    "abicheck.diff_cpp_patterns::detect_bundle_soname_skew::affix.startswith:cohort_prefix": "user_rule",
    "abicheck.diff_cxx_rules::<module>::vocab:_LESS_THAN_LED_OPERATOR_TOKENS": "spelling",
    "abicheck.diff_cxx_rules::<module>::vocab:_OPERATOR_ANGLE_TOKENS": "spelling",
    "abicheck.diff_cxx_rules::_conversion_operator_marker_index::affix.startswith:_CONVERSION_OPERATOR_MARKER": "spelling",
    "abicheck.diff_cxx_rules::_less_than_led_operator_token_len::affix.startswith:tok": "spelling",
    "abicheck.diff_cxx_rules::_operator_angle_token_len::affix.startswith:tok": "spelling",
    "abicheck.diff_cxx_rules::_split_at_top_level_separators::affix.startswith:'::'": "spelling",
    "abicheck.diff_cxx_rules::owner_class_of::affix.startswith:'operator '": "spelling",
    "abicheck.diff_cxx_rules::qualified_name_scope_components::affix.startswith:'operator '": "spelling",
    "abicheck.diff_default_value_reliability::<module>::re:'^expr:[0-9a-f]{16}$'": "own_format",
    "abicheck.diff_elf_layout::<module>::re:'^_ZTh(?P<offset>n?\\\\d+)_(?P<base>.+)$'": "grammar",
    "abicheck.diff_elf_layout::<module>::re:'^_ZTv(?P<offset>n?\\\\d+_n?\\\\d+)_(?P<base>.+)$'": "grammar",
    "abicheck.diff_elf_layout::<module>::re:f'^_ZTc(?P<offset>{_THUNK_C_CALL}{_THUNK_C_CALL})(?P<base>.+)$'": "grammar",
    "abicheck.diff_elf_layout::_base_is_runtime::affix.startswith:('NSt', 'NKSt', 'St', 'Ss', 'Si', 'So')": "platform",
    "abicheck.diff_elf_layout::_is_runtime::affix.startswith:_RUNTIME_RTTI_PREFIXES": "platform",
    "abicheck.diff_elf_layout::_method_name::affix.startswith:'_Z'": "grammar",
    "abicheck.diff_elf_layout::_parse_thunk::affix.startswith:'_ZTc'": "grammar",
    "abicheck.diff_elf_layout::_parse_thunk::affix.startswith:'_ZTh'": "grammar",
    "abicheck.diff_elf_layout::_parse_thunk::affix.startswith:'_ZTv'": "grammar",
    "abicheck.diff_elf_layout::_sized_rtti::affix.startswith:prefix": "platform",
    "abicheck.diff_filtering::_embedded_stdlib_fields::affix.endswith:'&'": "spelling",
    "abicheck.diff_filtering::_embedded_stdlib_fields::affix.endswith:'*'": "spelling",
    "abicheck.diff_helpers::<module>::re:'<\\\\s*(?:unnamed|anonymous)(?:\\\\s+(union|struct|class|enum)\\\\b)?'": "spelling",
    "abicheck.diff_helpers::_normalize_type_spelling::re:'[\\\\s*&]+$'": "spelling",
    "abicheck.diff_helpers::_normalize_type_spelling::re:'\\\\s*([*&])\\\\s*'": "spelling",
    "abicheck.diff_helpers::_normalize_type_spelling::re:'^(const|volatile)(\\\\s+(const|volatile))?\\\\s+'": "spelling",
    "abicheck.diff_helpers::_normalize_type_spelling::re:'^(struct|class|union)\\\\s+'": "spelling",
    "abicheck.diff_helpers::canonicalize_record_symbol::affix.endswith:suffix": "spelling",
    "abicheck.diff_kabi::_is_gpl::affix.endswith:'_GPL'": "platform",
    "abicheck.diff_layout::_index._keep::affix.startswith:STDLIB_TYPE_NAMESPACE_PREFIXES": "platform",
    "abicheck.diff_long_double::_exported::affix.startswith:'_Z'": "grammar",
    "abicheck.diff_namespaces::_looks_like_real_mangled_name::affix.startswith:'?'": "grammar",
    "abicheck.diff_namespaces::_looks_like_real_mangled_name::affix.startswith:'_Z'": "grammar",
    "abicheck.diff_namespaces::_looks_like_real_mangled_name::affix.startswith:'__Z'": "grammar",
    "abicheck.diff_platform::_diff_vtable_identity._rtti_key::affix.startswith:p": "grammar",
    "abicheck.diff_platform::_diff_vtable_identity::affix.startswith:p": "grammar",
    "abicheck.diff_platform_elf_symbols::_check_object_alignment_reduced::affix.startswith:('_ZTV', '_ZTI', '_ZTS', '_ZTT')": "grammar",
    "abicheck.diff_platform_elf_symbols::_check_symbol_size_change::affix.startswith:('_ZTV', '_ZTI', '_ZTS', '_ZTT')": "grammar",
    "abicheck.diff_platform_elf_symbols::_diff_elf_symbol_versioning._old_max_for_prefix::affix.startswith:prefix + '_'": "platform",
    "abicheck.compare.elf_version_floor::_floor_evidence_symbols::affix.startswith:prefix + '_'": "platform",
    "abicheck.diff_platform_elf_symbols::_is_const_unbounded_string_object::re:'\\\\s+'": "spelling",
    "abicheck.diff_platform_elf_symbols::_is_internal_data_symbol::affix.startswith:'_'": "grammar",
    "abicheck.diff_platform_elf_symbols::_is_internal_data_symbol::affix.startswith:('_Z', '__Z')": "grammar",
    "abicheck.compare.elf_version_floor::_max_parseable_tag::affix.startswith:prefix + '_'": "platform",
    "abicheck.diff_stdlib_impl::<module>::re:'(?<![A-Za-z0-9_:])std::'": "platform",
    "abicheck.diff_stdlib_impl::<module>::re:'(?<![A-Za-z0-9_:])std::__(ndk)?(\\\\d)'": "platform",
    "abicheck.diff_stdlib_impl::_detect_msvc_stl::affix.startswith:'?'": "grammar",
    "abicheck.diff_stdlib_impl::_enrich_from_demangled::affix.startswith:'_Z'": "grammar",
    "abicheck.diff_stdlib_impl::_is_indirect_type::affix.endswith:'&'": "spelling",
    "abicheck.diff_stdlib_impl::_is_indirect_type::affix.endswith:'*'": "spelling",
    "abicheck.diff_stdlib_impl::_is_indirect_type::affix.endswith:(' const', ' volatile')": "spelling",
    "abicheck.diff_stdlib_impl::_public_type_embeds_stdlib_by_value::affix.endswith:'&'": "spelling",
    "abicheck.diff_stdlib_impl::_public_type_embeds_stdlib_by_value::affix.endswith:'*'": "spelling",
    "abicheck.compare.function_lifecycle::<module>::re:'\\\\b(?:const|volatile)\\\\b'": "spelling",
    "abicheck.diff_symbols_renames::<module>::re:'(?<![A-Za-z0-9_])operator(?![A-Za-z0-9_])'": "spelling",
    "abicheck.diff_symbols_renames::_diff_fingerprint_renames::affix.startswith:'_Z'": "grammar",
    "abicheck.diff_symbols_renames::_is_destructor_leaf::affix.startswith:'~'": "spelling",
    "abicheck.diff_symbols_renames::_plausible_rename::affix.startswith:'_Z'": "grammar",
    "abicheck.diff_symbols_renames::_plausible_rename::affix.startswith:'~'": "spelling",
    "abicheck.diff_symbols_renames::_prefix_ends_at_a_name_boundary::affix.endswith:('::', '_')": "spelling",
    "abicheck.diff_symbols_renames::_strip_template_args::affix.endswith:'>'": "spelling",
    "abicheck.compare.variables::<module>::re:'\\\\b(?:const|volatile)\\\\b'": "spelling",
    "abicheck.compare.variables::<module>::re:'\\\\s*\\\\bconst\\\\b\\\\s*$'": "spelling",
    "abicheck.compare.variables::<module>::re:'^\\\\s*\\\\bconst\\\\b\\\\s*'": "spelling",
    "abicheck.compare.variables::_strip_trailing_declarator_const::re:'(?:\\\\s|const|volatile)*'": "spelling",
    "abicheck.compare.variables::_strip_trailing_declarator_const::re:'\\\\bconst\\\\b'": "spelling",
    "abicheck.diff_templates::<module>::re:'(?<![A-Za-z0-9_])decltype$'": "spelling",
    "abicheck.diff_templates::<module>::re:'(?<![A-Za-z0-9_])operator(?![A-Za-z0-9_])'": "spelling",
    "abicheck.diff_templates::<module>::re:'<[^<>]'": "spelling",
    "abicheck.compare.cpu_dispatch_public_members::_declared_qualified::affix.startswith:'?'": "grammar",
    "abicheck.compare.runtime_requirements::<module>::re:'^(?:lib(?:asan|tsan|hwasan)|libclang_rt\\\\.(?:asan|tsan|hwasan)[-_.][...": "platform",
    "abicheck.compare.runtime_requirements::<module>::re:'^(?:lib(?P<gnu>asan|tsan|hwasan|ubsan|msan|lsan)|libclang_rt\\\\.(?P<c...": "platform",
    "abicheck.compare.runtime_requirements::<module>::vocab:_FAMILY_PREFIXES": "platform",
    "abicheck.compare.runtime_requirements::_reserved_family::affix.startswith:_USER_SUPPLIED_PREFIX": "platform",
    "abicheck.compare.runtime_requirements::_reserved_family::affix.startswith:prefix": "platform",
    "abicheck.compare.abi_equivalent_retype::<module>::re:'[A-Za-z_][\\\\w:]*|&&|&|\\\\*|\\\\S'": "spelling",
    "abicheck.compare.abi_equivalent_retype::_split_indirect::re:'[A-Za-z_][\\\\w:]*'": "spelling",
    "abicheck.compare.type_visibility::<module>::vocab:_CLASS_SYMBOL_PREFIXES": "grammar",
    "abicheck.compare.type_visibility::_exports_member::affix.startswith:prefixes": "grammar",
    "abicheck.compare.type_visibility::_member_prefixes::affix.endswith:'E'": "grammar",
    "abicheck.compare.type_visibility::_member_prefixes::affix.startswith:'N'": "grammar",
    "abicheck.compare.type_visibility::type_visibility_changes::affix.removeprefix:'typeinfo for '": "grammar",
    "abicheck.diff_templates::<module>::re:'\\\\bauto\\\\b|\\\\bdecltype\\\\s*\\\\(|__lambda|[({<]lambda\\\\b|\\\\((?:unnamed|...": "spelling",
    "abicheck.diff_templates::_batch_demangle_for_identity::affix.startswith:'_Z'": "grammar",
    "abicheck.diff_templates::_canonical_identity_name::affix.startswith:'_Z'": "grammar",
    "abicheck.diff_templates::_normalize_mach_o_mangled::affix.startswith:'__Z'": "grammar",
    "abicheck.diff_time64::<module>::re:'[A-Za-z_][A-Za-z0-9_]*(?:::[A-Za-z_][A-Za-z0-9_]*)*'": "spelling",
    "abicheck.diff_types::_diff_overload_additions::affix.endswith:'{ctor}'": "own_format",
    "abicheck.diff_types::_diff_overload_additions::affix.endswith:'{dtor}'": "own_format",
    "abicheck.diff_types_surface::_is_abi_surface_type::affix.startswith:STDLIB_TYPE_NAMESPACE_PREFIXES": "platform",
    "abicheck.diff_unnamed_types::<module>::re:'Ut\\\\d*_'": "grammar",
    "abicheck.diff_unnamed_types::_unnamed_kind::affix.startswith:'Ul'": "grammar",
    "abicheck.diff_unnamed_types::_unnamed_kind::affix.startswith:'Ut'": "grammar",
    "abicheck.diff_versioning::<module>::vocab:_BASELINE_FLOOR_PREFIXES": "platform",
    "abicheck.diff_versioning::<module>::vocab:_GLIBC_INTERPRETER_MARKERS": "platform",
    "abicheck.diff_versioning::_scan_verneed_tags::affix.startswith:tag_prefix": "platform",
    "abicheck.diff_versioning::check_musllinux_glibc_dependency::affix.startswith:'GLIBC_'": "platform",
    "abicheck.diff_wheel_deployment::_armv7l_abi_violation::affix.startswith:'eabi'": "grammar",
    "abicheck.diff_wheel_deployment::_is_origin_relative_entry::affix.startswith:('$ORIGIN/', '${ORIGIN}/')": "platform",
    "abicheck.export_surface::<module>::re:'\\\\b(?:typename|template)\\\\b'": "spelling",
    "abicheck.compare.typedef_spelling_keys::<module>::re:'\\\\b(?:const|volatile)\\\\b(?![^<]*>)'": "spelling",
    "abicheck.compare.typedef_spelling_keys::<module>::re:'\\\\w+'": "spelling",
    "abicheck.compare.typedef_spelling_keys::const_levels::affix.removeprefix:'::'": "spelling",
    "abicheck.compare.typedef_spelling_keys::const_levels::affix.startswith:'std::'": "spelling",
    "abicheck.compare.typedef_spelling_keys::const_levels::re:'<.*>'": "spelling",
    "abicheck.compare.typedef_spelling_keys::is_tag_self_alias::affix.startswith:keyword": "spelling",
    "abicheck.export_surface::_toolchain_owned_aliases::affix.startswith:STDLIB_TYPE_NAMESPACE_PREFIXES": "platform",
    "abicheck.export_surface::_unresolved_type_edges::affix.startswith:STDLIB_TYPE_NAMESPACE_PREFIXES": "platform",
    "abicheck.compare.internal_leak_names::<module>::re:'(\\\\*|&{1,2}|\\\\[\\\\d*\\\\]|\\\\bconst\\\\b|\\\\bvolatile\\\\b)'": "spelling",
    "abicheck.compare.internal_leak_paths::_bfs_collect_paths::affix.startswith:'indirect:'": "own_format",
    "abicheck.compare.internal_leak_graph::_build_call_graph_leak_change::affix.startswith:'overapprox:'": "own_format",
    "abicheck.compare.internal_leak_paths::_format_path::affix.startswith:'indirect:'": "own_format",
    "abicheck.compare.internal_leak_paths::_path_has_indirection::affix.startswith:'indirect:'": "own_format",
    "abicheck.compare.internal_leak_paths::_path_is_value_propagating::affix.startswith:('field:', 'base:', 'vbase:')": "own_format",
    "abicheck.compare.internal_leak_names::_strip_decorators::re:'\\\\s+'": "spelling",
    "abicheck.compare.internal_leak_graph::compute_call_graph_leak_paths::affix.startswith:'_Z'": "grammar",
    "abicheck.compare.internal_leak_graph::compute_call_graph_leak_paths::affix.startswith:symbol_prefix": "grammar",
    "abicheck.model.symbol_ownership::_nested_name_region::affix.startswith:'_Z'": "grammar",
    "abicheck.policy.analysis_assurance_schema_staleness::_other_side_has_hybrid_deprecation_provenance::affix.endswith:':deprecated'": "own_format",
    "abicheck.policy.analysis_assurance_schema_staleness::_other_side_has_hybrid_deprecation_provenance::affix.endswith:':is_scoped'": "own_format",
    "abicheck.policy.contract_graph_encoding::<module>::vocab:_I1_DECL_PREFIXES": "own_format",
    "abicheck.policy.contract_graph_encoding::<module>::vocab:_I1_TYPE_PREFIXES": "own_format",
    "abicheck.policy.contract_graph_encoding::<module>::vocab:_SCHEMA1_DECL_PREFIXES": "own_format",
    "abicheck.policy.contract_graph_encoding::<module>::vocab:_SCHEMA1_TYPE_PREFIXES": "own_format",
    "abicheck.policy.contract_graph_encoding::graph_node_category::affix.startswith:_I1_DECL_PREFIXES": "own_format",
    "abicheck.policy.contract_graph_encoding::graph_node_category::affix.startswith:_I1_TYPE_PREFIXES": "own_format",
    "abicheck.policy.contract_graph_encoding::graph_node_category::affix.startswith:_SCHEMA1_DECL_PREFIXES": "own_format",
    "abicheck.policy.contract_graph_encoding::graph_node_category::affix.startswith:_SCHEMA1_TYPE_PREFIXES": "own_format",
    "abicheck.policy.contract_graph_encoding::graph_node_index::affix.startswith:'alias:'": "own_format",
    "abicheck.policy.contract_graph_encoding::graph_node_index::affix.startswith:'name:'": "own_format",
    "abicheck.policy.contract_graph_encoding::is_schema1_canonical::affix.startswith:_I1_DECL_PREFIXES + _I1_TYPE_PREFIXES": "own_format",
    "abicheck.policy.contract_graph_encoding::is_schema1_canonical::affix.startswith:_SCHEMA1_DECL_PREFIXES + _SCHEMA1_TYPE_PREFIXES": "own_format",
    "abicheck.policy.exit_decision::ExitDecision.exit_without_analysis_assurance::affix.endswith:'_contribution'": "own_format",
    "abicheck.policy.outcome::<module>::re:'^(0(\\\\.[0-9]+)*|1(\\\\.0+)?)$'": "own_format",
    "abicheck.policy.selectors::<module>::re:'<[^<>]*>'": "spelling",
    "abicheck.policy.selectors::_matches_source_location::re:':\\\\d+(?::\\\\d+)?$'": "user_rule",
    "abicheck.policy.selectors::_ns_forms::affix.startswith:'_Z'": "grammar",
    "abicheck.policy.selectors_namespace_glob::<module>::re:'^\\\\(\\\\?s:(.*)\\\\)\\\\\\\\[Zz]$'": "user_rule",
    "abicheck.policy.selectors_namespace_glob::_SegmentGlobMatcher.__init__::re:'(?s:' + combined + ')\\\\Z'": "user_rule",
    "abicheck.policy.selectors_namespace_glob::_SegmentGlobMatcher.__init__::re:_translate_namespace_glob(pattern)": "user_rule",
    "abicheck.policy.selectors_namespace_glob::_compile_glob::re:fnmatch.translate(glob)": "user_rule",
    "abicheck.policy.selectors_namespace_glob::_compile_pattern::re:pattern": "user_rule",
    "abicheck.policy.selectors_namespace_glob::_compile_run::affix.endswith:'*'": "user_rule",
    "abicheck.policy.selectors_namespace_glob::_compile_run::re:'(?s:' + _fnmatch_segment_regex(source) + ')\\\\Z'": "user_rule",
    "abicheck.policy.type_spelling::<module>::re:'[*&]'": "spelling",
    "abicheck.policy.type_spelling::<module>::re:f'\\\\b{kw}\\\\b'": "spelling",
    "abicheck.post_processing::EscalateFrozenNamespaceViolations._tag::affix.startswith:'[frozen-namespace violation'": "own_format",
    "abicheck.post_processing::match_frozen_namespace::affix.startswith:'_Z'": "grammar",
    "abicheck.surface::<module>::vocab:_HIDDEN_FRIEND_KIND_NAMES": "own_format",
    "abicheck.surface::<module>::vocab:MEMBER_LEVEL_TYPE_KIND_NAMES": "own_format",
    "abicheck.surface::<module>::vocab:NEVER_FILTER_KIND_NAMES": "own_format",
    "abicheck.surface::<module>::vocab:TYPE_LEVEL_KIND_NAMES": "own_format",
    "abicheck.surface::classify_change_surface::affix.startswith:'python_'": "own_format",
    "abicheck.compare.finding_identity.atomic::<module>::re:'^(const|volatile)\\\\s+'": "spelling",
    "abicheck.compare.finding_identity.atomic::<module>::re:'^_Atomic\\\\b'": "spelling",
    "abicheck.compare.finding_identity.atomic::canonicalize_atomic_slot::affix.startswith:'('": "spelling",
    'abicheck.compare.finding_identity.change_kinds::<module>::re:"\\\\AThe (old|new) snapshot\'s"': "own_format",
    "abicheck.compare.finding_identity.change_kinds::<module>::vocab:_SYMBOL_LEVEL_KIND_PREFIXES": "own_format",
    "abicheck.compare.finding_identity.change_kinds::_is_symbol_level_kind::affix.startswith:_SYMBOL_LEVEL_KIND_PREFIXES": "own_format",
    "abicheck.compare.finding_identity.ctor_dtor::_split_synthetic_ctor_key_body::affix.endswith:')'": "own_format",
    "abicheck.compare.finding_identity.ctor_dtor::itanium_standard_substitution_token::affix.startswith:'std::'": "grammar",
    "abicheck.compare.finding_identity.mangled::<module>::re:'\\\\A[0-9]+'": "grammar",
    "abicheck.compare.finding_identity.mangled::<module>::re:'\\\\A_Z[A-Za-z0-9_$]+(?:\\\\.[A-Za-z0-9_$]+)*\\\\Z'": "grammar",
    "abicheck.compare.finding_identity.mangled::_looks_structurally_mangled::affix.startswith:'?'": "grammar",
    "abicheck.compare.finding_identity.mangled::_looks_structurally_mangled::affix.startswith:'_Z'": "grammar",
    "abicheck.policy.suppression.yaml_scalars::<module>::re:'[0-9a-f]{16}'": "own_format",
}
