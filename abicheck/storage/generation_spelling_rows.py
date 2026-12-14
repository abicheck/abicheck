# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at http://www.apache.org/licenses/LICENSE-2.0
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Generation spelling migrations audited by the AST gate and frozen corpus (ADR-062 D2)."""

from collections.abc import Mapping

from .generation_spelling_types import GenerationSpellingChange

__all__ = ["SPELLING_MIGRATIONS"]

SPELLING_MIGRATIONS: Mapping[int, GenerationSpellingChange] = {
    1: GenerationSpellingChange("85d745b9a (#1538): first stamp, no rewrite."),
    2: GenerationSpellingChange(
        "9d291e8df (#1589): adds header declaration order, ELF versioned alias binding and DWARF extraction status. Lambda closure filtering (d150dbdd0) affects comparison only. Type spellings unchanged."
    ),
    3: GenerationSpellingChange(
        "27e6c848d (#1599): captures build_mode from detached debug and Mach-O and records compiler-family switch bounds. Header backend imports were renamed. Type spellings unchanged."
    ),
    4: GenerationSpellingChange(
        "9245b872f (#1649): malformed DW_OP member locations read as unknown offsets instead of values; the castxml/clang edits are module moves -- offsets changed, no stored type spelling changed"
    ),
    5: GenerationSpellingChange(
        "362976812 (#1684): new castxml specialization_declared_fact on records -- a new fact, no stored type spelling changed"
    ),
    6: GenerationSpellingChange(
        "49529426d (#1698): castxml's undeduced AutoType placeholder is "
        "spelled 'auto' (extract/headers/castxml/type_resolution.py); the "
        "same-line specialization and clang instantiated_from edits add facts",
        (("AutoType", "auto"),),
    ),
    7: GenerationSpellingChange("#1712 positional defaults folded into generation 9."),
    8: GenerationSpellingChange("#1712 dependent-member defaults moved to gen 9."),
    9: GenerationSpellingChange(
        "c23a9ad57 (#1712): class-template parameter defaults recorded as a "
        "new template_param_defaults fact (clang records, castxml header scan) -- previously absent, not respelled"
    ),
    10: GenerationSpellingChange(
        "1fc6c46c5 (#1720): ElfSymbol.origin_lib attributes std template "
        "local statics to the C++ runtime -- a symbol attribute, no stored type spelling changed"
    ),
    11: GenerationSpellingChange(
        "34c66d618 (#1745): clang records non-type and template-template "
        "parameter defaults (template_default_spelling.py) where the fact was absent before -- new values, not respelled ones"
    ),
    12: GenerationSpellingChange(
        "2be210ea9 (#1754): clang records function-template default "
        "arguments as a new fact -- no stored type spelling changed"
    ),
    13: GenerationSpellingChange(
        "126b3e759 (#1783): dump-time typedef retention rooted on header "
        "identifiers (flat_map_dependency_scope.py), so a dependency typedef "
        "can now be kept where it was dropped -- set membership, not spelling"
    ),
    14: GenerationSpellingChange(
        "dd03cb6a6 (#1785): DWARF vector types spell as 'T __attribute__((vector_size(N)))' instead "
        "of 'T[]' (dwarf_utils.array_type_info); a stored 'T[]' cannot say whether "
        "it was an array or a vector, so no rewrite is sound and a baseline "
        "holding a vector type is re-dumped"
    ),
    15: GenerationSpellingChange(
        "castxml vector types resolve to 'T __attribute__((vector_size(N)))' from the "
        "clang AST (a stored unresolved vector cannot be respelled, so a baseline "
        "holding one is re-dumped), and castxml arrays spell their element count "
        "(max + 1, was max): castxml_array_migration.py rewrites a castxml "
        "snapshot's stored 'T[N-1]' to 'T[N]' by provenance on load; for a "
        "snapshot whose producer is not recorded as castxml, comparison demotes "
        "the extent shift instead",
        extent_shift=1,
    ),
    16: GenerationSpellingChange(
        "castxml function types spell their full declarator, 'int (*)(int, int)', "
        "instead of the opaque 'FunctionType*' tag (extract/headers/castxml/"
        "type_resolution.py): the stored tag dropped the signature, so no rewrite "
        "is sound; policy/generation_drift_demotion.py demotes a stored tag "
        "against a fresh declarator, and a baseline holding callbacks is re-dumped"
    ),
    17: GenerationSpellingChange(
        "clang function-template patterns whose default argument cannot be spelled "
        "record template_param_defaults_fact as UNSUPPORTED (was absent); no type "
        "or name spelling changes, so no rewrite is needed -- an older clang "
        "snapshot simply names no gap for such a pattern"
    ),
    18: GenerationSpellingChange(
        "castxml collapses a same-key function group declared only in system "
        "headers outside a given public set, whose signatures (and exception "
        "specification) agree modulo cv -- glibc wcschr/strchr overloads, "
        "libstdc++ copy ctor beside its converting-template twin -- to its first "
        "declaration (duplicate_declarations.py): the dropped record was already "
        "shadowed first-wins by the index, so set membership shrinks and no "
        "stored type spelling is rewritten. A standalone mingw-w64 CRT "
        "(<prefix>/<arch>-w64-mingw32/include) now classifies as a system header "
        "(system_header_layout.py), so its declarations record origin "
        "system_header where they read unknown or private_header -- an origin "
        "value, not a type spelling"
    ),
    19: GenerationSpellingChange(
        "DWARF declarations record their declaring file when it is a header, and a dependency-internal presence finding no public declaration reaches is out of contract; no stored type spelling changed, only which declarations carry a location and which findings gate"
    ),
    20: GenerationSpellingChange(
        "clang records Function/Variable.explicit_instantiation_fact from a text "
        "AST pass (extract/headers/clang/explicit_instantiation.py); no existing "
        "type, name or fact spelling changes, so no rewrite is needed -- an older "
        "snapshot names no explicit form and reads as not collected"
    ),
    21: GenerationSpellingChange(
        "no stored type spelling changed in this generation: the header parse "
        "now uses the dialect and target flags the binary was built with"
    ),
    22: GenerationSpellingChange(
        "Mach-O LC_LOAD_WEAK_DYLIB install names are recorded as weak_dependent_libs, "
        "a new fact rather than a spelling: no stored type or declaration spelling "
        "changes, so no rewrite is needed and a stored snapshot reads as before"
    ),
    23: GenerationSpellingChange(
        "clang runs set template_default_header_scan when a parsed public header "
        "declares an alias or variable template with a default template argument "
        "(was None for every clang run); no type or name spelling changes, so no "
        "rewrite is needed -- an older clang snapshot simply names no "
        "alias/variable template-defaults gap"
    ),
    24: GenerationSpellingChange(
        "a header-graph call to a virtual method defined out of line is recorded "
        "call_kind virtual / resolution overapprox (was direct / exact) and so "
        "gains its VIRTUAL_CALL_MAY_DISPATCH_TO edges; graph edge attributes only, "
        "no type or declaration spelling changes, so no rewrite is needed"
    ),
    25: GenerationSpellingChange(
        "clang function EntityIds gain a ('requires', ...) constraint block for "
        "a requires-clause/type-constraint, and an out-of-line member/static "
        "data member definition takes its in-class declaration's EntityId; no "
        "type or name spelling changes, so no rewrite is needed -- an older "
        "clang snapshot keeps the colliding/split identities it recorded"
    ),
    26: GenerationSpellingChange(
        "castxml compiler emulation keeps a joined -xc/-xc++ language flag (only the "
        "separate -x c form was carried), so a dump whose compile flags spell the "
        "language joined now probes the emulated compiler in that language; a "
        "malformed clang AST 'inner' is refused instead of read as no children. No "
        "type or name spelling changes, so no rewrite is needed"
    ),
    27: GenerationSpellingChange(
        "castxml compiler emulation keeps a separate --target <triple> and -target "
        "<triple> (both copied as a pair for a clang-family emulated compiler, "
        "dropped for GCC), so a dump whose compile flags name the target as a "
        "separate operand now probes the emulated compiler for that target instead "
        "of the host; header ABI facts (pointer size, predefined macros) change for "
        "those dumps. No type or name spelling changes, so no rewrite is needed"
    ),
    28: GenerationSpellingChange(
        "an ELF, PE or Mach-O dump whose export table could not be read (zeroed "
        "section header table, no .dynsym, unnamed exported entries, a Mach-O dylib "
        "with no export trie or symbol table) is refused with an error instead of "
        "recording an empty export surface. Dumps that read their export table are "
        "unchanged; no type or name spelling changes, so no rewrite is needed (a "
        "baseline from an unreadable binary must be re-dumped, not rewritten)"
    ),
    29: GenerationSpellingChange(
        "function types spell their calling convention and full signature: a "
        "clang-written DW_AT_calling_convention on a DWARF subroutine type "
        "(ms_abi), the castxml FunctionType node joined from the clang AST for a "
        "field, typedef, parameter or return (castxml drops ms_abi/sysv_abi from "
        "its XML), and a CodeView LF_PROCEDURE now spell "
        "'void (*)(int) __attribute__((ms_abi))', and a DWARF or PDB procedure "
        "spells 'ret (*)(params)' where it spelled the opaque 'fn(...)'. The stored "
        "'fn(...)' cannot be rewritten to a signature, so no rewrite is sound; "
        "policy/generation_drift_demotion.py demotes a stored 'fn(...)' against a "
        "fresh declarator, and a convention present on one side only, when the "
        "generations differ, is demoted as drift. A baseline holding callbacks is re-dumped"
    ),
    30: GenerationSpellingChange(
        "a non-const variable declared inline with an arithmetic type "
        "(inline int x = 1;) records its initializer as its value on both "
        "frontends, and a const integral global the header declares without an "
        "initializer (extern const int k; defined in a .cpp) takes its value from "
        "the exported object's bytes. A header whose only C++ signal is an inline "
        "variable is parsed as C++, not rejected as C. A const variable template "
        "(template <class T> inline constexpr int vt = 1;) is joined from the clang "
        "AST onto the castxml root. A baseline from an earlier generation has no "
        "value for these variables, so a value change is not compared until it is "
        "re-dumped; no type or name spelling changes, so no rewrite is needed"
    ),
    31: GenerationSpellingChange(
        "castxml complex and bit-precise integer types (float _Complex, _BitInt(N)) "
        "and a pointer, reference, array or typedef chain around one resolve to the "
        "element type's clang spelling, where castxml left the one literal "
        "Unimplemented -- a spelling shared by every such type, so float _Complex -> "
        "double _Complex compared equal. A stored Unimplemented cannot say which "
        "type it was, so no rewrite is sound and a baseline holding one is re-dumped"
    ),
    32: GenerationSpellingChange(
        "the generation-32 ABI-fact change (model/abi_fundamental.py): DWARF "
        "(extract/dwarf_abi_fact.py) and castxml (extract/headers/castxml/"
        "abi_fundamental.py) record a fundamental slot's encoding class, size, "
        "alignment and vector lanes as type_abi_fact/return_type_abi_fact -- a "
        "new fact, not a spelling: no stored type spelling changes, so no rewrite "
        "is needed. The DWARF layout (DwarfMetadata.structs/struct_odr_conflicts "
        "FieldInfo) records the same fact per member as type_abi_fact, read from "
        "the member DIE, so the depth projection keeps it. A generation-31 or "
        "pre-v69 document carries no fact, so its slots keep the name-based verdict "
        "(an unset fact never proves two slots equal). A DWARF pointer declared restrict is now one level deep (it was "
        "zero: DW_TAG_restrict_type was not unwrapped), so a generation-31 DWARF "
        "baseline holding a restrict pointer parameter stores its pointer depth as "
        "zero and reads as a pointer-level change against a fresh dump; a re-dump "
        "is the fix for that baseline"
    ),
    33: GenerationSpellingChange(
        "the clang header frontend parses a Windows binary's headers for the C++ "
        "ABI its exports are mangled for (extract/headers/clang/abi_target.py): "
        "a MinGW (Itanium) DLL under a clang whose default is *-windows-msvc is "
        "parsed for *-windows-gnu, and an MSVC DLL under a MinGW-default clang for "
        "*-windows-msvc. Declarations that were mangled for the other ABI -- and "
        "so matched no export and were dropped as out of contract -- are now "
        "recorded. Only that Windows clang-frontend case changes; ELF, Mach-O, a "
        "C-only DLL and the castxml frontend record what they did. A stored "
        "generation-32 snapshot of such a DLL lacks those declarations, which no "
        "rewrite can supply, so it is re-dumped"
    ),
    34: GenerationSpellingChange(
        "no stored spelling changes: a PE dump whose located PDB is malformed "
        "(truncated, bad magic, corrupt stream directory, no TPI stream, a "
        "truncated supported TPI record or field-list sub-record) or whose "
        "struct/enum/toolchain extraction phase crashes now records the debug "
        "section as failed (pdb_metadata.PdbParseError) instead of present and "
        "empty or partial. A well-formed PDB records exactly what generation 33 "
        "did; a generation-33 snapshot of a malformed PDB carries an empty debug "
        "section no rewrite can mark failed, so it is re-dumped"
    ),
    35: GenerationSpellingChange(
        "no stored spelling changes: the direct-Clang header backend now reads "
        "a constructor's or conversion function's `explicit` specifier from its "
        "decl-specifier tokens (extract/headers/clang/explicit_specifier.py). "
        "Generation 34 recorded is_explicit=False with a PRESENT fact for every "
        "such declaration, because Clang's JSON never serializes the key; "
        "generation 35 records True, False, or an unknown (NOT_COLLECTED/"
        "UNSUPPORTED) fact. A generation-34 clang snapshot's False cannot be "
        "told apart from a real one, so it is re-dumped. A binary-implied "
        "-std= is also stamped as ast_toolchain language_standard_implied=1 "
        "so a binary-implied dialect difference can bound a comparison instead of refusing it; without the stamp the pair keeps the refusal. A C header whose only C++ signal is a guarded extern 'C' is now parsed in C mode when the build supplies a C -std= (generation 34 failed that parse outright, so it has no stored snapshot to drift)"
    ),
    36: GenerationSpellingChange(
        "no stored spelling changes: the direct-Clang header backend always "
        "selects the language (-x c / -x c++), also when the build supplies its "
        "own -std= (extract/headers/clang_header_argv.py). Generation 35 dropped "
        "-x whenever a -std= came from the build, so under the default clang++ "
        "driver a C build's header was read as C++ and failed ('-std=gnu11 not "
        "allowed with C++'): that parse has no stored snapshot to drift. A "
        "generation-35 clang snapshot of a C header without a build -std= was "
        "already parsed as C, so it records what generation 36 does"
    ),
    37: GenerationSpellingChange(
        "the direct-Clang header backend now records what it previously left "
        "empty or spelled as sugar: (1) a record's size, alignment, data size, "
        "vptr, base and field offsets from clang's own -fdump-record-layouts "
        "(extract/headers/clang/record_layout_dump.py) when DWARF did not fill "
        "them; (2) one record per explicitly instantiated or specialized class "
        "template, named by its spelled X<Args> (castxml's convention); (3) a "
        "field declared through an alias template by the alias target's type "
        "(castxml's spelling). A generation-36 clang snapshot lacks those facts, "
        "so comparing it with a generation-37 one would report the new records "
        "and fields as changes; it is re-dumped"
    ),
    38: GenerationSpellingChange(
        "no stored spelling changes: a -H directory now expands its headers in the "
        "header-order canonical order (resolved path as a string, so foo.h before "
        "foo/bar.h; header_utils.iter_directory_headers). Generation 37 sorted by "
        "pathlib.Path components (foo/bar.h first), so for a tree with a foo.h "
        "beside a foo/ directory the aggregate TU included the headers in a "
        "different order, header_sequence recorded that order, and the header-order "
        "witness re-dumped in canonical order. Types and declarations keep their "
        "spellings; only the declared order of such trees changes"
    ),
    39: GenerationSpellingChange(
        "no type or name spelling changes. (1) The castxml backend stores a base "
        "class's offset in bits, as DWARF and the clang layout pass do; it stored "
        "castxml's byte offset, so a castxml snapshot and a clang one disagreed on "
        "every nonzero base offset. castxml_base_offset_migration.py multiplies a "
        "stored castxml snapshot's base offsets by 8; a hybrid snapshot mixed both "
        "units and is re-dumped. (2) The clang record-layout pass "
        "(extract/headers/clang/record_layout_dump.py) now sizes an empty record "
        "and records an empty base's offset, gives the members of an unnamed "
        "member struct/union their offsets, probes C headers, and keeps a virtual "
        "base out of base_offsets (castxml and DWARF record none). A "
        "generation-38 clang snapshot lacks those facts or holds a virtual base's "
        "offset, which no rewrite can settle, so it is re-dumped"
    ),
    40: GenerationSpellingChange(
        "no stored spelling changes: the direct-Clang header backend resolves "
        "a base specifier by C++ name lookup from the scope that wrote it "
        "(extract/headers/clang/base_resolution.py), because clang 22+ writes "
        "a relative base (detail::I inside namespace lib) with no fully "
        "qualified desugaredQualType. A record whose base, at any depth, "
        "still does not resolve now records its vtable fact PARTIAL instead "
        "of PRESENT. bases keep their written spellings. A generation-39 "
        "clang snapshot may hold an empty or short PRESENT vtable for such a "
        "class; clang_vtable_base_migration.py lowers a pre-40 clang/hybrid "
        "vtable fact over bases to PARTIAL on load, and a re-dump restores it"
    ),
    41: GenerationSpellingChange(
        "castxml and clang runs set cxx_concept_header_scan when a parsed public "
        "header defines a C++20 concept or spells a requires-clause (was unset); "
        "no type or name spelling changes, so no rewrite is needed -- an older "
        "snapshot simply names no concept gap"
    ),
    42: GenerationSpellingChange(
        "clang runs set cxx_concept_constraints (the public headers' C++20 "
        "concepts and template constraints as conjunctive atom sets, "
        "extract/headers/clang/concept_constraints.py) where it was unset; no "
        "type or name spelling changes, so no rewrite is needed -- an older "
        "snapshot reads as not modelled and keeps its concept gap note"
    ),
    43: GenerationSpellingChange(
        "clang runs record Variable.alignment_bits for a builtin-typed variable "
        "(cv-qualified or not) as the compiler-probed natural alignment, as "
        "castxml's computed align already did "
        "(extract/builtin_abi.natural_alignment_bits), and a parameter's "
        "pointer_depth counted through a typedef'd pointer as castxml does; no type "
        "or name spelling changes, so no rewrite is needed -- an older clang "
        "snapshot reads the alignment as not captured"
    ),
    44: GenerationSpellingChange(
        "PE/Mach-O header-scoped dumps keep the parsed header surface when no "
        "declaration's spelling matches an export (scope_fallback "
        "export-binding-unresolved replaces mangling-fallback), and bind a "
        "declaration to an export spelled in another mangling scheme "
        "(extract/header_export_binding): a bound declaration's mangled "
        "becomes the export's MSVC/Itanium/decorated spelling. ELF dumps and "
        "every type or name spelling are unchanged, so no rewrite is needed -- "
        "an older PE/Mach-O snapshot keeps its export-table-only surface"
    ),
    45: GenerationSpellingChange(
        "DWARF arrays spell each dimension's bound (dwarf_utils.array_type_info: "
        "'char[8]', 'int[2][3]', was 'char[]' for every array; a flexible member "
        "keeps 'T[]') and an array without DW_AT_byte_size records its size as "
        "count times element size (was 0); DWARF-only snapshots record C++ "
        "member and namespace-scope functions defined outside their declaration "
        "(DW_AT_specification, extract/dwarf_member_functions), with the "
        "declaration's name, scope, return type and 'this' qualifiers (an "
        'extern "C" one by its plain name), and each virtual\'s vtable slot '
        "from DW_AT_vtable_elem_location (was 0 or unrecorded). A stored 'T[]' cannot say what bound it "
        "erased, so no rewrite is sound: comparison demotes a finding whose "
        "spellings differ only by that erasure (policy/generation_drift_demotion)",
        restores_erased_extents=True,
    ),
    46: GenerationSpellingChange(
        "no type or name spelling changes. castxml runs read a function's "
        "noexcept specification and the public headers' C++20 concept and "
        "template constraints from the clang AST of the same header "
        "(extract/headers/castxml/clang_semantics_join.py), where castxml "
        "stored is_noexcept=False for every function and no constraint table; "
        "a function whose header spells a specification the join could not "
        "read stores is_noexcept=None (not observed). "
        "castxml_noexcept_migration.py loads a pre-46 castxml snapshot's C++ "
        "is_noexcept=False as None, so an older baseline reports no "
        "func_noexcept_added for an unchanged noexcept function; its missing "
        "constraint table already reads as not modelled",
        migrates_facts=True,
    ),
    47: GenerationSpellingChange(
        "Clang and CastXML record cxx_template_defaults from the clang AST for public "
        "class, function, alias and variable templates. No type or name respelling. "
        "Older snapshots retain the CastXML header-scan or Clang alias/variable gap note."
    ),
    48: GenerationSpellingChange(
        "advanced DWARF records a by-value aggregate's triviality as 'unknown' "
        "when the unit carries only its declaration (clang's type homing of "
        "std::string), and takes a type's own DW_AT_calling_convention as the "
        "answer when present; the ELF origin of a std customization point "
        "specialized over builtins only (std::char_traits<char>) is the C++ "
        "runtime. No type or name spelling changes, so no rewrite is needed -- "
        "an older snapshot's declaration-only 'trivial' reads as before"
    ),
    49: GenerationSpellingChange(
        "an ELF dump records every compilation unit's stack-protector setting "
        "from its DW_AT_producer (the abicheck.cu_stack_protector extension "
        "fact), and a DWARF-derived variable records its DW_AT_alignment as "
        "alignment_bits (a nameless out-of-line definition, such as clang's "
        "for a C++ static data member, is read with the declaration it "
        "completes, so that variable is now recorded). No type or name spelling changes, so no rewrite is "
        "needed -- an older snapshot reads as no unit recorded (a lost canary "
        "keeps its RISK) and as no declared DWARF alignment"
    ),
    50: GenerationSpellingChange(
        "no type or name spelling changes. DWARF-only snapshots record an "
        "export-table-only record for each ABI-relevant export no DWARF "
        "declaration names (a .symver alias, an IFUNC, a TU built without -g; "
        "extract/dwarf_export_gaps.py), set Function.is_variadic from "
        "DW_TAG_unspecified_parameters (was unset), and the advanced DWARF "
        "toolchain flags include -f[no-][un]signed-char from DW_AT_producer; "
        "no rewrite is needed -- an older snapshot reads is_variadic as not "
        "recorded and simply lacks the added records and flags"
    ),
    51: GenerationSpellingChange(
        "every dump of a binary file records the SHA-256 of the binary's bytes (the "
        "abicheck.binary_sha256 extension fact on the binary section, hashed through "
        "a GNU ld linker script to its target like a live operand), so the "
        "identical-input exemption can prove a stored dump and a live binary one "
        "input. No type or name spelling changes, so no rewrite is needed -- an "
        "older snapshot reads as no recorded identity, which proves no "
        "identical-input exemption"
    ),
    52: GenerationSpellingChange(
        "Clang ordinary enum representations come from a compiler probe instead of assuming int; Clang parameter/return slots record scoped record/enum identities through aliases and namespace imports; extern-C at a noninitial column selects C++ mode; "
        "the built-in Clang layout pass follows the primary parse's recorded C/C++ mode, so a no-DWARF dump of C++ headers reached through a .h now carries record sizes. An older int cannot reveal the original representation and absent identities cannot be rebuilt from names: no sound load-time rewrite; re-dump old Clang baselines. Type spellings are unchanged."
    ),
    53: GenerationSpellingChange(
        "no type or name spelling changes. A castxml variable's alignment is "
        "recorded as a lower bound (Fact PARTIAL) when its file, or the file of a "
        "typedef its type names, spells an alignment specifier in its preprocessed "
        "code (castxml writes none for a variable); a DWARF 5 variable without "
        "DW_AT_alignment records its type's default alignment where DWARF states it; "
        "no rewrite is needed -- an older snapshot reads the castxml value as "
        "declared and a DWARF default as not recorded, as before"
    ),
    54: GenerationSpellingChange(
        "the clang header backend records a variable's member access (a "
        "static data member declared under private:/protected:), as castxml "
        "does; no type spelling changes and no rewrite is needed -- the "
        "var_access detector reads an older clang snapshot's access as not "
        "recorded (compare.declaration_facts.records_variable_access)"
    ),
    55: GenerationSpellingChange(
        "header-backend parity: a Clang dump records the type-ABI fact of a "
        "return type spelled through a typedef (the nearest declared typedef "
        "decides); a native GCC dump records record/enum/field deprecation, "
        "a record's completeness (opaque), hidden-friend owners, the primary "
        "vtable's declared slots and a vptr, a const array's constness, a "
        "parameter's restrict, auto-detects C vs C++ like the other "
        "backends, and spells an unbounded array T[] (was T[0:] or "
        "T[<unknown>]) and _Atomic(T) (was atomic T). No load-time rewrite: "
        "those GCC spellings are not whole words the table can match, and "
        "only a gcc-experimental snapshot from generations 53-54 carries "
        "them (the backend landed in 53), so it is re-dumped"
    ),
    56: GenerationSpellingChange(
        "the native gcc header backend records a template's or concept's constraint "
        "as the shared conjunctive atom set (one hashed atom per top-level && "
        "conjunct, the empty set for an unconstrained template) instead of one "
        "opaque gcc-v2 digest, so a tightening is decidable; an older gcc snapshot's "
        "constraint values are opaque and read as concept_constraint_changed against "
        "a newer one, gcc-to-gcc only, not rewritten"
    ),
    57: GenerationSpellingChange(
        "the castxml backend no longer records a namespace-scope function the "
        'compiler declared itself (artificial="1", e.g. __builtin_memcpy '
        "declared where an implicit copy of an array member uses it); no "
        "stored type spelling changes; an older castxml snapshot's extra "
        "__builtin_* declaration reads as removed against a newer one, and "
        "comparison demotes that finding as extractor drift",
        retires_function_prefixes=("__builtin_",),
    ),
    58: GenerationSpellingChange(
        "DWARF member byte_size: a member whose type size is not evaluable is "
        "unknown (None) instead of 0, while a flexible array of a known element "
        "stays 0; BTF, CTF and PDB map their unresolved 0 to unknown. No stored "
        "type spelling changes; a stored DWARF member size of 0 from an older "
        "generation loads as unknown (storage/dwarf_field_size_migration.py), "
        "so it cannot fabricate a 0 -> N change",
        migrates_facts=True,
    ),
    59: GenerationSpellingChange(
        "the C++20 concept pre-scan no longer reads the body of an `#elif 0` "
        "that follows an `#if 0` as live code; only the stored "
        "concept-constraints-unobserved fact can change, and only for a "
        "header whose sole concept/requires spelling sat in such a branch; "
        "the castxml out-of-line inline scan no longer lets a stray closing "
        "bracket drive its depth negative (balanced input unchanged); "
        "no stored type spelling changes, nothing rewritten"
    ),
    60: GenerationSpellingChange(
        "a header dump whose optional pass failed (a castxml clang join for "
        "vector/complex/_BitInt spellings, calling conventions or const "
        "variable templates; the clang explicit-instantiation text pass; the "
        "clang record-layout pass), or that left a declaration type spelled "
        "`Unimplemented`, now records the gap under "
        "dump_provenance.extraction_limitations; a pass that ran records "
        "exactly what it did before; no stored type spelling changes and "
        "nothing is rewritten (an older gapped snapshot carries no record of "
        "which pass failed, so there is nothing to migrate)"
    ),
    61: GenerationSpellingChange(
        "the castxml and clang header backends now record each base class's "
        "access specifier (base_access fact; a missing specifier is not "
        "collected), as does the native gcc plugin, which also keeps a "
        "byte-aligned bit-field marked as a bit-field (DECL_C_BIT_FIELD); castxml derives is_standard_layout from the C++ rules "
        "(including the one-subobject-per-type rule and the recursive first-member "
        "set) and no longer loses a copy constructor declared beside a defaulted "
        "constructor; only those record facts can change: an older snapshot "
        "reads base access and the castxml traits as unknown, and a pre-61 "
        "gcc-plugin byte-aligned bit-field difference is demoted at comparison "
        "(policy/bitfield_generation_drift.py); no stored type spelling changes, "
        "nothing rewritten"
    ),
    62: GenerationSpellingChange(
        "no type or name spelling changes. Header dumps with a public-header "
        "set record each typedef's public-or-private origin from the header backend's "
        "declaring header (castxml, clang and the native gcc plugin; the "
        "abicheck.typedef_origins extension fact on the declarations "
        "section), so a typedef declared in a public header is in the public "
        "surface even when no function uses it; castxml dumps derive each "
        "record's data size for a known Itanium target (its tail-padding "
        "rule read from the target triple). No rewrite is needed -- an "
        "older snapshot reads every typedef origin as unknown, never private, "
        "and a castxml record's data size as not collected"
    ),
    63: GenerationSpellingChange(
        "castxml spells a record it emits with no name attribute (a lambda "
        "closure, an unnamed local class) as '<owner>::(unnamed class)' "
        "where older dumps wrote '?'. No rewrite is sound -- a stored '?' "
        "does not say which owner or record it was, and '?' is the "
        "no-evidence sentinel every comparison already reads as unknown, so "
        "an old '?' against the new spelling produces no finding. The native "
        "gcc backend records the export fact through the shared tiered "
        "lookup (a .symtab-only or extern-C namesake hit is partial); no "
        "stored spelling changes. (A short-lived main-branch build also "
        "stamped 63 for the castxml data-size target rules recorded here at "
        "66; a package from it reads as 63 and reports drift up to the "
        "current generation like any other.)"
    ),
    64: GenerationSpellingChange(
        "no type or name spelling changes. Header dumps with a public-header set "
        "record the public headers' namespace-scope using std::X re-exports (castxml "
        "namespace members bound from std, clang UsingDecl, the native gcc plugin's "
        "new using rows) as the abicheck.std_reexports extension fact of the "
        "declarations section. No rewrite is needed -- an older snapshot reads the "
        "table as not modelled, which reports no re-export removed"
    ),
    65: GenerationSpellingChange(
        "no type or name spelling changes. The captured build mode's C++ "
        "standard-library family (and libc++ ABI version) is read from the "
        "binary's exported symbols instead of the declarations' manglings, "
        "which with headers came from the header parser's own library; only "
        "build_mode.stdlib/libcpp_abi_version can change, and only for a "
        "header dump of a library built against another standard library "
        "than the parser read. No rewrite is needed -- compare re-derives "
        "the family from a stored snapshot's exports the same way"
    ),
    66: GenerationSpellingChange(
        "no type or name spelling changes. castxml records an empty class's "
        "data size as 0 (it is always laid out as an empty base) and leaves "
        "a bit-field record's data size not collected on Microsoft bit-field "
        "targets (MinGW, Cygwin); the std::X re-export table is not modelled "
        "when the declaring namespace has no own declaration to place it, and "
        "castxml's extern-C recovery no longer applies to provably C++ "
        "headers. No rewrite is sound for the old data sizes, which read as "
        "a differing fact only when both sides were recorded at 66"
    ),
    67: GenerationSpellingChange(
        "no type or name spelling changes. On Apple arm64 a record's C++11 POD "
        "test for tail-padding reuse uses the C++11 standard-layout rule "
        "(before CWG 1813), so such a record's castxml data size is its "
        "sizeof; castxml's clang side passes parse with the binary-ABI target, "
        "so a Windows-default clang no longer reads MinGW headers as MSVC and "
        "loses their noexcept and semantic facts. No rewrite is sound for the "
        "old values, which differ only on those targets"
    ),
    68: GenerationSpellingChange(
        "no type or name spelling changes. Only the DWARF-derived "
        "triviality-for-calls token of a by-value aggregate can differ: a gcc "
        "user copy/move constructor (declared under the unified C4 name) now "
        "reads as nontrivial, and a converting or default constructor no "
        "longer does. That is a value_abi_trait fact, not a spelling, so no "
        "rewrite applies; a stored pair from both sides of the bump can show "
        "VALUE_ABI_TRAIT_CHANGED for such a type"
    ),
    69: GenerationSpellingChange(
        "no type or name spelling changes. The header backends record the "
        "final virt-specifier of a member function (Function.is_final, the "
        "abicheck.final_member_functions extension fact), and the native gcc "
        "plugin also declares explicit function template specializations. An "
        "older snapshot carries no final specifier (read as not known) and its "
        "gcc-backend surface lacks those specializations; no rewrite applies"
    ),
    70: GenerationSpellingChange(
        "no type or name spelling changes. castxml's guessed Itanium mangling "
        "of a global-namespace variable (_Z<len><name>) is never kept as its "
        "symbol: the Itanium ABI does not mangle global variables, so an "
        'explicit extern "C" variable in a C++ header records its plain name '
        "again, as generations before 66 did; no rewrite applies"
    ),
    71: GenerationSpellingChange(
        "no type or name spelling changes. The DWARF lane now records a "
        "record's is_abstract (from pure members, or an emitted vtable) and "
        "reads a GCC member's pure virtual from its __cxa_pure_virtual vtable "
        "slot, so a GCC pure virtual member is kept as one; the native gcc "
        "header backend records static inline C function definitions. These "
        "are new facts on existing records, not respellings: no rewrite "
        "applies, and a pre-71 side's is_abstract is unknown (None), which "
        "the abstract detector skips"
    ),
    72: GenerationSpellingChange(
        "WS-4 PR 2 (fix/ws4-pe-msvc-export-match): no stored type spelling "
        "changes and no load-time rewrite applies. The PE header-to-export "
        "join (extract/header_export_binding.bind_pe_header_exports) is a "
        "fact, applied at extraction for a live dump and at compare time by "
        "the comparison workflows (compare_policy, no_baseline_compare) for "
        "every header-backed PE operand, so a stored pre-72 baseline and a "
        "fresh dump meet at the same join; a raw checker.compare call takes "
        "bound operands (extract.header_export_binding.bind_pe_header_operand)"
    ),
    73: GenerationSpellingChange(
        "fix/ws4-pe-variable-linkage: no stored type spelling changes. A header-backed "
        "PE declaration of a namespace-scope global with a plain (C) spelling now binds "
        "to the MSVC data export ?name@@3<type>A that decodes to its declared type "
        "(extract/header_export_binding); the binding is a fact recorded at compare "
        "time and at dump time, and the identity (mangled) is unchanged"
    ),
    74: GenerationSpellingChange(
        "fix/nightly-builtin-probe-target (#2084): no stored type spelling changed. "
        "A clang header parse under -m32 (or another non-host target) now probes the "
        "builtin layout of the parse's own options, so long/unsigned long/long long "
        "and the time_t family carry the 32-bit sizes they have on that target; a "
        "stored snapshot of such a parse recorded the x86-64 sizes. The fact changes, "
        "the spelling (the name a type is recorded under) does not. The pre-74 host-ABI "
        "alignment of a builtin variable is demoted across this boundary by "
        "policy/alignment_generation_drift (the exact LP64/ILP32 natural pair only)"
    ),
    75: GenerationSpellingChange(
        "WS-4 PR 1 (feat/ws4-macho-vtable-facts): Mach-O object sizes (_ZTV/_ZTI/_ZTT "
        "spans, kept only when pointer fixups corroborate them) are stored as the "
        "extension fact abicheck.macho_object_sizes. No type or name "
        "spelling changes and no load-time rewrite; a snapshot without the fact reads "
        "as not derived, and the layout gate declines the Mach-O side."
    ),
    76: GenerationSpellingChange(
        "fix/nightly-va-list-target (#2088): no stored type spelling changes. A clang "
        "header parse on a pointer-valued va_list target (-m32: __builtin_va_list is "
        "char *) keeps the typedef link on a decayed parameter and now recognises it as "
        "a va_list parameter when the link reaches __builtin_va_list "
        "(extract/headers/clang/qualifiers), so Param.is_va_list is set where it was not "
        "before. The recorded parameter fact changes; the spelling does not"
    ),
    77: GenerationSpellingChange(
        "dump of a Mach-O library reads DWARF from its .dSYM bundle: an explicit "
        "debug_info_path bundle, or the bundle beside the library, through the "
        "pyelftools DWARFInfo path. A bundle whose UUID does not match the library, "
        "or that is missing, is absent evidence. No stored type or name spelling "
        "changes: the change is new DWARF evidence for Mach-O libraries that "
        "previously had none."
    ),
    78: GenerationSpellingChange(
        "no type or name spelling changes. A header-built ELF snapshot now keeps "
        "the binary purity evidence of its header declarations (the "
        "abicheck.binary_purity extension fact): the virtual function and the "
        "record that the emitted vtable slots prove pure or abstract, read from "
        "__cxa_pure_virtual relocations (WS-3 A6). An older snapshot carries no "
        "such claim, which reads as no binary evidence (not as not pure), and "
        "no rewrite applies: a new fact on existing records, not a respelling."
    ),
    79: GenerationSpellingChange(
        "WS-2 PR A2.1 (fix/ws2-a2-1-var-alignment-raised): no stored type spelling "
        "changes. The castxml header path joins each variable's declared alignment "
        "specifier from the clang AST (clang/var_alignment, castxml/clang_semantics_join): "
        "a variable whose declaration spells aligned(N) or alignas(N) records that "
        "value as PRESENT where it was a natural-alignment lower bound before. The "
        "recorded alignment fact changes; the variable's name and type spelling do not"
    ),
    80: GenerationSpellingChange(
        "WS-6 A2.7/A2.9 (fix/ws6-dwarf-cc-stdlayout): no stored type or name spelling changes. A DWARF record's is_standard_layout is now derived from its debug "
        "facts (access uniformity, virtual members and bases, reference members, base "
        "and first-member placement) instead of left unknown, so a standard-layout loss "
        "is a new recorded fact on existing records. The clang DW_AT_calling_convention "
        "names for ms_abi, vectorcall and regcall are now LLVM_Win64, LLVM_vectorcall and "
        "LLVM_X86RegCall rather than unknown codes. Older snapshots carry no such fact, "
        "which reads as unknown, and no rewrite applies."
    ),
    81: GenerationSpellingChange(
        "no type or name spelling changes. The alignment walk no longer skips a misaligned sibling under a cyclic type; an unreadable or unparseable adjacent dSYM stores a fixed limitation, is not cached, and the header-free Mach-O extractor collects it."
    ),
    82: GenerationSpellingChange("G7: initializer_hex; no spelling change"),
    83: GenerationSpellingChange(
        'no type or name spelling changes. A headerless PE dump\'s export-table functions take is_extern_c and entity_id from the PE identity function: a MinGW C++ export spelled _Z... is a C++ function, not extern "C", and carries an entity identity where the older extractor left it unset. Export names and return types are unchanged.'
    ),
    84: GenerationSpellingChange(
        "Call-interface evaluator: no stored type or name spelling changes. The clang "
        'header backend no longer records a class member declared inside an extern "C" '
        "block as C linkage ([dcl.link]/4): is_extern_c is now false for such a member, so "
        "its EntityId keeps its mangled identity instead of the bare extern_c one. Names, "
        "symbols and type spellings are unchanged; an older clang snapshot keeps the flag "
        "as stored (the call axis declines to trust it), and no rewrite applies."
    ),
    85: GenerationSpellingChange(
        "Member kind: no stored type or name spelling changes. The clang and castxml "
        "header backends record Function.member_kind_fact (free, instance, static, "
        "constructor, destructor) from the declaration's AST node kind. "
        "An older snapshot carries no such fact, which reads as not collected, and the "
        "call axis keeps a function that is not provably C linkage UNKNOWN; no rewrite applies."
    ),
    86: GenerationSpellingChange(
        "castxml header backend: an explicit specialization is recorded as "
        "explicit_instantiation_fact SPECIALIZATION, read from its template<> line. No stored "
        "type or name spelling changes; a removed explicit specialization is now judged as a "
        "removed declaration (func_removed), not an export loss, on the castxml route. "
        "An older snapshot carries no such fact, which reads as no evidence, and no rewrite applies."
    ),
    87: GenerationSpellingChange(
        "Return-by-value and pointer facts: no stored type or name spelling changes. Function.return_by_value_fact is a new fact (castxml's type graph; clang's desugared return type resolved through the record and enum declarations), and a pointer member now carries an ABI fact (castxml's PointerType size; clang's probed void * size). Names, symbols and type spellings are unchanged; the return-convention and packing checks read these facts instead of spellings."
    ),
    88: GenerationSpellingChange(
        "Typed dump(): no stored type or name spelling changes. The typed API now attaches "
        "the same default header-only graph the CLI attaches, through one owner "
        "(workflows/dump/default_header_graph.py), so a typed snapshot records header-graph "
        "facts it did not record before. The CLI output is unchanged. An older typed snapshot "
        "carries no such graph and reads as not collected; no rewrite applies."
    ),
    89: GenerationSpellingChange(
        "Typed dump() header graph: no stored type or name spelling changes. The graph is parsed with the dump's own compile options (-D, -I, sysroot, nostdinc), so a "
        "declaration gated by a macro is in the graph exactly when the snapshot's header parse sees it. A snapshot dumped with options before this generation recorded a graph without them; no rewrite applies."
    ),
    90: GenerationSpellingChange(
        "ELF VTT entry targets: no stored type or name spelling changes. An x86-64 ELF dump now records each exported Itanium VTT entry's logical target (table and "
        "address-point offset) as the abicheck.elf_vtt_entries extension fact. An older "
        "snapshot carries no such fact, which reads as not read, and the VTT entry "
        "comparison declines it; no rewrite applies."
    ),
    91: GenerationSpellingChange(
        "castxml multi-dimensional arrays: a castxml snapshot spelled the bounds of a nested ArrayType chain innermost first (int m[2][3] as int[3][2]); it now spells them in C "
        "order, as the clang backend and DWARF do. castxml_array_migration."
        "migrate_castxml_array_order reverses each adjacent run of bounds outside a template "
        "argument list in a castxml snapshot's return, parameter, field, variable and typedef "
        "spellings. A castxml parameter whose written type is va_list now records "
        "Param.is_va_list as present; an older snapshot's unsupported fact is not compared."
    ),
    92: GenerationSpellingChange("Interior -H dirs are not searched; no rewrite."),
    93: GenerationSpellingChange(
        "PI plugin ELF extraction now includes piext exports in the entry point list and inferred interface version. Replay older DPC++ host AST jobs. No spelling rewrite."
    ),
    94: GenerationSpellingChange(
        "DWARF signature completeness: declaration-only records add extraction limitations. Stored type and symbol spellings are unchanged."
    ),
    95: GenerationSpellingChange(
        "C++ record parameters gain a header-derived call-triviality fact. Older parameters retain unknown passing semantics. No spelling rewrite."
    ),
    96: GenerationSpellingChange(
        "ELF consumers now record undefined symbol bindings and version requirements, including references from relocatable objects. Stored symbol spellings need no rewrite."
    ),
    97: GenerationSpellingChange("Record IDs and callback ABI; no rewrite."),
    98: GenerationSpellingChange(
        "Large PE export tables and full decorated names. Truncated names and missing ordinals cannot be reconstructed from old snapshots; re-dump the DLL."
    ),
    99: GenerationSpellingChange("PE data exports become variables; re-dump for kind."),
    100: GenerationSpellingChange("Optional ELF VMI base access; no rewrite."),
    101: GenerationSpellingChange("GCC va_list/throws/null, DWARF chars, C packing."),
    102: GenerationSpellingChange("Re-dump for legacy DWARF bit offsets."),
    103: GenerationSpellingChange("ELF single-base RTTI and Clang specializations."),
    104: GenerationSpellingChange("Re-dump for embedded SPIR-V target evidence."),
    105: GenerationSpellingChange("Re-dump headers for function constexpr status."),
    106: GenerationSpellingChange("Re-dump for GCC friend evidence on concrete types."),
    107: GenerationSpellingChange("Re-dump headers for class-template arity."),
    108: GenerationSpellingChange("Re-dump C++ declarators, explicitness and <=>."),
    109: GenerationSpellingChange("Module exports, class finality, return evidence."),
    110: GenerationSpellingChange("Re-dump for CastXML instantiation kinds."),
    111: GenerationSpellingChange("Re-dump for callable alias qualifiers and chains."),
    112: GenerationSpellingChange("Re-dump for evaluated callable exceptions."),
    113: GenerationSpellingChange("Re-dump for nested callable aliases."),
    114: GenerationSpellingChange("Re-dump for ordinary callable slot types."),
    115: GenerationSpellingChange("Re-dump for callable pointer and reference slots."),
    116: GenerationSpellingChange("Re-dump for composed callable slot declarators."),
    117: GenerationSpellingChange("Re-dump for function references and member slots."),
    118: GenerationSpellingChange("Re-dump for template arrays and deeper callables."),
    119: GenerationSpellingChange("Re-dump for calling conventions and four levels."),
    120: GenerationSpellingChange("Re-dump for deeper structural callable aliases."),
    121: GenerationSpellingChange("Re-dump for template types and vectorcall."),
    122: GenerationSpellingChange("Re-dump callable aliases for decltype and regcall."),
    123: GenerationSpellingChange("Re-dump for enum bases and preserve_most/all."),
    124: GenerationSpellingChange("Re-dump for ref removal and Swift/none."),
    125: GenerationSpellingChange("Re-dump for callable cv removal and decay."),
    126: GenerationSpellingChange("Re-dump for callable indirection transforms."),
    127: GenerationSpellingChange("Re-dump for callable qualifier and pointer traits."),
    128: GenerationSpellingChange("Re-dump for callable signedness transforms."),
    129: GenerationSpellingChange("Re-dump for pack-indexed callable slots."),
    130: GenerationSpellingChange("Re-dump for the combined C++ callable evidence."),
    131: GenerationSpellingChange("Re-dump pack-selected C and C++ returns."),
    132: GenerationSpellingChange("Re-dump for SYCL AOT and kernel requirements."),
    133: GenerationSpellingChange("Re-dump CastXML specializations with clang names."),
    134: GenerationSpellingChange("Re-dump for SYCL exports and runtime facts."),
    135: GenerationSpellingChange("Re-dump for indexed SYCL images."),
    136: GenerationSpellingChange("Re-dump for DPC++ selection and header layouts."),
    137: GenerationSpellingChange("Re-dump clang inline.", migrates_facts=True),
    138: GenerationSpellingChange("Re-dump for CastXML header call traits."),
    139: GenerationSpellingChange("Re-dump for consistent bound header identities."),
    140: GenerationSpellingChange("SYCL kernel facts and AdaptiveCpp header ASTs."),
    141: GenerationSpellingChange("Capture DPC++ image aspect numbering."),
    142: GenerationSpellingChange("Re-dump for C++ deduction guides."),
    143: GenerationSpellingChange("CastXML native template and exception facts."),
    144: GenerationSpellingChange("Native CastXML source and constant facts."),
    145: GenerationSpellingChange("Deduction guide details and standalone SPIR-V."),
    146: GenerationSpellingChange("Record constants from unnamed public enums."),
    147: GenerationSpellingChange("Read link names from regular COFF archives."),
    148: GenerationSpellingChange("Empty CastXML template tables."),
    149: GenerationSpellingChange("Native CastXML template and header facts."),
    150: GenerationSpellingChange(
        "Re-dump for C ABI, CodeView, CastXML layouts and SPIR-V imports."
    ),
}
