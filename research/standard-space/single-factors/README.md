# Single-factor coverage on Linux x86-64

This campaign compares separately compiled releases and records two independent
outcomes for each edit. One is measured with a compiler, linker or frozen client.
The other is abicheck's verdict with the findings that contributed to it.

## Minimum C++11 replay

The [measured selection](n3337-minimum.csv) contains **265 pairs for 265
distinct N3337 grammar heads** on Linux x86-64 with GCC 14.2 and CastXML.
The unit is a pair of releases plus a fixed client. Each registered edit
has exactly one primary head. Covering 265 distinct heads therefore needs
at least 265 pairs, and the executed selection attains that bound. This
metric covers a single observation per head. Alternative productions,
runtime behavior and interactions can require more tests.

The selection contains 10 parameter pairs with compilation and link checks,
and 255 header pairs with compilation checks. All original clients compiled.
Of the 251 clients rejected with the replacement header, abicheck reported
BREAKING for 65, API_BREAK for 82, NO_CHANGE for 100, COMPATIBLE_WITH_RISK for
three and COMPATIBLE for one. The other 14 clients still compiled. The CSV
leaves the link observation blank for header-only pairs. Some witnesses
exercise GCC-specific attribute semantics or ignored attributes. This run
used CastXML with the declaration-only fallback for the optional Clang AST
graph.

From the repository root, with the compiler, CastXML and project environment
on PATH, these commands list the selection and reproduce the measured table:

```sh
python research/standard-space/single-factors/minimum_witnesses.py
python research/standard-space/single-factors/minimum_witnesses.py --replay n3337.json > n3337-minimum.csv
```

The full generator retains additional controls and other uses of the same
head. The multi-edition inventories and profile counts below record the
earlier campaign.

## Current grammar inventory

Generate the evidence-linked inventory for C++11 through C++26.

```sh
python -m abiforge.run.single_factors inventory.json --inventory
jq 'to_entries[] | [.key, .value.registered, .value.verified, .value.reduced, (.value.open.verification | length)]' inventory.json
jq '.["c++26"].evidence.annotation' inventory.json
```

Each edition lists its Annex A productions, registered witnesses, indexed
compiler and checker replays, and scoped schedule certificates. The
`evidence` map links each verified head to a line in the
[paired receipts](paired-client-results.csv) or a runnable case in the
[supplemental index](grammar-evidence.json). A supplemental case records
the exact edition, profile, runner and arguments. A reduction names the
Lean theorem, the observation it preserves, the reference size and the
minimum. Cases observed only in one edition are credited to that edition.

The `open` lists identify missing registration, missing indexed replay,
and heads without a scoped certificate. A certificate may require the
full reference schedule under its stated observation. An indexed replay records what the
compiler and checker did, including any static finding the checker missed.
An open entry reports an evidence indexing gap when a replay is described
elsewhere but has yet to be added here. Annex A head coverage also leaves
individual alternatives, toolchain profiles and combinations open.
The witness sections below describe their exact scope.

To add a supplemental group, record the runner and its edition-specific
arguments alongside the compiler and checker profile used in the replay.
Run both schedules before indexing a reduction and cite the theorem for
the exact observation. A later-edition replay belongs in a separate group.

### Literal exception specifications on callable aliases

C++17 through C++26 have one reference schedule for each of six profiles.
The profiles cross `using` and `typedef` with a free function pointer,
a `const &` member function pointer and an `&&` member function pointer.
Each profile checks all 36 ordered pairs of absent, `noexcept(false)`,
`noexcept(0)`, bare `noexcept`, `noexcept(true)` and `noexcept(1)`.
GCC 14 and Clang 19 each compile an exact type equality assertion for
every pair. The Clang and CastXML header backends compare the alias
declarations with one stable ELF export. CastXML records the ref and
exception qualifier observations through a Clang AST joined to the
scoped alias declaration. A saved snapshot with no observation can
still establish a change through the ordinary typedef target spelling.
Separate edits change the pointer's own
`const`, the receiver's `const` or ref qualifier, the owning class or the
argument type.

The [Lean theorem](../../../formal/lean/AbiLean/CallableAliases.lean)
proves a minimum of four pairs per profile to preserve both ordered
exception type states. The reduced replay still runs the ten other edits
and the full reference replay still checks every producer spelling.

For each member pointer alias form, the joint matrix crosses absent,
`&` and `&&` receiver ref qualifiers with the six literal spellings.
It checks 324 ordered pairs. The same Lean module proves that 36 are
necessary and sufficient to retain the ordered pair of receiver and
exception states. The native CastXML replay checks both schedules.
The C++11 and C++14 replay measures the receiver ref qualifier alone.
All nine ordered pairs are needed for that observation.
Aliases that the two frontends cannot join uniquely remain open.

```sh
python -m abiforge.run.callable_aliases aliases-full.json --std c++23 --cc clang++
python -m abiforge.run.callable_aliases aliases-reduced.json --std c++23 --cc clang++ --reduced
python -m abiforge.run.callable_aliases members-full.json --std c++23 --cc clang++ --backend castxml --member-combinations
python -m abiforge.run.callable_aliases members-reduced.json --std c++23 --cc clang++ --backend castxml --member-combinations --reduced
```

### Chains of callable pointer aliases

Both header backends compare the terminal callable type through one
or two links of ordinary named `using` and `typedef` declarations.
The matrix varies the intermediate declaration syntax, whether the
outer declaration uses the intermediate alias and the terminal type.
Every pair holds the ELF exports fixed. The compiler checks exact
type equality for the root, intermediate and outer aliases.
An independent control replaces a direct member pointer declaration
with a reference to an alias of the same type.

C++11/14 use member function pointer ref qualifiers for the two
terminal types. C++17–26 add the throwing and non-throwing free
function pointer types. For a fixed pointer kind and outer syntax,
the [Lean proof](../../../formal/lean/AbiLean/CallableAliasChains.lean)
requires four of 64 ordered pairs to preserve both terminal types.
The reference replay still checks all intermediate syntax and link
edits. The certificate covers terminal type equality and its alias
finding, with name lookup and template alias cases tracked separately.

```sh
python -m abiforge.run.callable_alias_chains chains-full.json --std c++23 --backend castxml --cc clang++
python -m abiforge.run.callable_alias_chains chains-reduced.json --std c++23 --backend castxml --cc clang++ --reduced
```

### Evaluated exception specifications on callable aliases

In C++17–26, both frontends use the compiler's evaluated exception state
of a supported outer callable pointer type. A `constexpr` value can change
the type while the alias spelling stays fixed. Different expressions with
the same value preserve that type. The reference matrix crosses a literal,
a named constant and a compound expression for each truth value. Its
six declaration profiles hold the alias form and pointer kind fixed,
including const lvalue and rvalue member pointers. The compiler checks exact
type equality and each library retains the same C export.

The [Lean schedule](../../../formal/lean/AbiLean/CallableAliases.lean)
retains both ordered exception states in four of 36 pairs per profile.
The four representatives all use the named constant, so the compact
replay still checks compiler-evaluated evidence. The reference replay
checks the literal and compound expressions and their mixed transitions.
Additional controls vary pointer cv, member cv and ref qualifiers, owner
and parameter type while exercising a computed exception specification.
Dependent expressions remain open.

```sh
python -m abiforge.run.callable_aliases evaluated.json --std c++23 --cc clang++ --backend castxml --evaluated-noexcept
python -m abiforge.run.callable_aliases evaluated-compact.json --std c++23 --cc clang++ --backend castxml --evaluated-noexcept --reduced
```

### Nested callable pointer aliases

In C++17–26, the checker compares one level of free or member function
pointer types in a parameter or return slot of another callable alias.
Both frontends retain a structural spelling from Clang's typed AST.
The comparison uses that spelling when both operands supply it.

The reference matrix varies the outer exception state, inner exception
state, and direct or named spelling on each side. The eight fixed profiles
cross parameter and return placement with free and member pointers at
both levels. Every comparison holds the C export fixed and uses the
compiler's exact type equality as the oracle.

The [Lean schedule](../../../formal/lean/AbiLean/NestedCallableAliases.lean)
requires 16 of 64 pairs per profile for the ordered outer and inner states.
The compact schedule uses named inner types throughout. The reference
matrix also checks direct spellings and their transitions to named types.
Deeper nesting and unsupported sibling types or calling conventions remain open.

```sh
python -m abiforge.run.nested_callable_aliases nested.json --std c++23 --cc clang++ --backend castxml
python -m abiforge.run.nested_callable_aliases nested-compact.json --std c++23 --cc clang++ --backend castxml --reduced
```

### Ordinary and nested types in callable alias slots

Both frontends record a structural signature for a supported C++ callable
with or without a nested pointer. This detects a slot changing between
ordinary and callable types while its spelling keeps the same alias name.
The replay fixes the outer exception specification and varies one parameter
or return slot. The seven slot types are `int`, an enum, a record, and
throwing and non-throwing free and member function pointers.

The [Lean schedule](../../../formal/lean/AbiLean/MixedCallableSlots.lean)
needs 49 of 196 pairs per fixed outer profile to retain the ordered old and
new slot types. The compact schedule uses a named slot type on both sides.
The reference schedule also checks direct spellings and mixed spelling edits.
Both schedules compile exact type comparisons against fixed ELF exports.
An older operand without a structural signature retains the ordinary
snapshot comparison behavior.

```sh
python -m abiforge.run.mixed_callable_slots mixed-slots.json --std c++23 --cc clang++ --backend castxml
python -m abiforge.run.mixed_callable_slots mixed-slots-compact.json --std c++23 --cc clang++ --backend castxml --reduced
```

### Ordinary pointers and references beside nested callable types

Clang and CastXML retain the structural signature when an ordinary
parameter beside a nested callable is a single data pointer, an lvalue or
rvalue reference, or a reference to a single data pointer. The replay
checks the qualifier at its own level, including `const int *&` versus
`int *const &`, and checks that `int *` and `int *const` are equivalent
as parameters passed by value. It varies callback parameter type in
C++11 and C++14 and callback `noexcept` from C++17. Each fixed profile
uses a callable parameter or return in a free or member function pointer.

When the parameter types are distinct, the [ordered type proof](../../../formal/lean/AbiLean/NestedCallableAliases.lean#L28)
requires 16 of 64 pairs. For top-level cv on a by-value pointer,
the [erased cv proof](../../../formal/lean/AbiLean/CallableSiblingIndirections.lean)
requires four pairs because the observation depends only on the ordered
callback types. Both reductions omit direct and named parameter spelling
from the observation. The reference schedule exercises both spellings.
GCC 14 and Clang 19 check exact type equality and fixed ELF exports at
every indexed edition.

```sh
python -m abiforge.run.callable_sibling_indirections siblings.json --std c++17 --cc g++ --backend clang
python -m abiforge.run.callable_sibling_indirections siblings-compact.json --std c++17 --cc g++ --backend clang --reduced
```

### Composed declarators in callable alias slots

Both header frontends handle chains of data pointers, arrays accessed
through a pointer or reference, and references to nested free or member
function pointers. The replay varies pointer depth and inner qualifiers,
array extent and dimension order, and the reference category or cv of a
callback pointer. It checks the tested declarator in both parameter and
return positions. A separate parameter profile varies the outer extent
of an array that adjusts to the same pointer type. The reference schedule
crosses the shape and callback states with direct and named spellings.

The [ordered type proof](../../../formal/lean/AbiLean/NestedCallableAliases.lean#L28)
requires 16 of 64 pairs when both type states remain observable.
The [array parameter proof](../../../formal/lean/AbiLean/CallableArrayParameters.lean)
specializes this to a retained reference bound and proves a four-pair
minimum for the adjusted parameter profile. The reduced schedules reuse
the existing 16- and four-pair tables. Exact C++ type comparisons establish
which observation applies to each tested profile.

```sh
python -m abiforge.run.callable_composed_declarators composed.json --std c++17 --cc g++ --backend clang
python -m abiforge.run.callable_composed_declarators composed-compact.json --std c++17 --cc g++ --backend clang --reduced
```

### Function references and pointers to data members in callable slots

Both header frontends retain a referenced function prototype and the
owner of a data-member pointer. The replay varies lvalue and rvalue
function references, the member owner and pointee type, the location of
cv qualifiers, references to data-member pointers, and array bounds on a
pointed-to member. It places the tested type in a parameter and a return
slot of both free and member function pointers. Callback state varies
independently through the parameter type in C++11 and C++14 and through
the exception specification from C++17.

Two by-value parameter profiles check that a function declaration has the
same parameter type as a function pointer and that top-level cv on a
data-member pointer is erased. The [adjustment proof](../../../formal/lean/AbiLean/CallableParameterAdjustment.lean)
needs four of 64 pairs per adjusted profile to retain the ordered callback
types. The [ordered type proof](../../../formal/lean/AbiLean/NestedCallableAliases.lean#L28)
needs 16 pairs for each profile where the slot type also varies. The full
matrix also checks direct and named spelling. Both schedules use exact
compiler type equality and fixed ELF exports.

```sh
python -m abiforge.run.callable_composed_declarators function-members.json --std c++17 --cc g++ --function-and-member-slots
python -m abiforge.run.callable_composed_declarators function-members-compact.json --std c++17 --cc g++ --function-and-member-slots --reduced
```

### Array alias templates and three callable levels

Both header frontends follow concrete alias template instantiations and
substituted element types. The replay compares direct array declarators
with alias template instantiations through references, pointers, and
adjusted parameters. It varies one extent, dimension order, or the
position of an element qualifier alongside the callback type. The
ordered slot and callback types require 16 of 64 pairs per retained
profile. Adjustment of the outer array extent reduces its by-value
parameter profile to four. [Ordered types](../../../formal/lean/AbiLean/NestedCallableAliases.lean#L28)
and [array parameter adjustment](../../../formal/lean/AbiLean/CallableArrayParameters.lean).

The three-level replay varies the outer, middle and leaf type states
independently. It uses an ordinary parameter type in C++11 and C++14
and `noexcept` from C++17. Each fixed profile puts the inner prototypes
in parameter or return positions and uses free or member pointers.
Lean proves that 64 of 256 pairs preserve the ordered three-level type
states. The reference schedule also varies the leaf spelling between
direct and named forms. Both schedules compile exact type comparisons
and check fixed ELF exports. The CLI witness also places an instantiated
array reference in the innermost function. Unresolved dependent
instantiations remain open. [Three-level proof](../../../formal/lean/AbiLean/ThreeCallableLevels.lean)

```sh
python -m abiforge.run.callable_template_arrays_and_depth template-depth.json --std c++17 --cc g++ --backend clang
python -m abiforge.run.callable_template_arrays_and_depth template-depth-compact.json --std c++17 --cc g++ --backend clang --reduced
```

### Four callable levels and x86-64 Linux calling conventions

Both native header readers preserve four callable prototypes across
parameter and return slots. The replay varies all four prototype types
in a free function pointer parameter chain and in a member function
pointer chain with both parameter and return edges. Lean derives the
minimum from the square of the number of distinct type states. The
four-level profile requires 256 of 1,024 pairs to preserve both ordered
types. The full schedule also varies the written spelling of the leaf.

The x86-64 Linux replay distinguishes default, explicit `sysv_abi`, and
explicit `ms_abi` spellings on a leaf prototype. It applies the GNU
attributes in both two- and four-level signatures with free and member
function pointers. GCC and Clang identify default and explicit System V
as the same convention on that target. Lean requires 16 of 144 pairs
to preserve the ordered leaf prototype and convention types for each
fixed profile. Both schedules verify exact compiler type equality and
fixed ELF exports. The inventory credits the callable declarator
productions exercised by these GNU extension witnesses. Other
non-default conventions remain open.
[Lean proof](../../../formal/lean/AbiLean/CallableConventionDepth.lean)

```sh
python -m abiforge.run.callable_conventions_and_depth convention-depth.json --std c++17 --cc g++ --backend clang
python -m abiforge.run.callable_conventions_and_depth convention-depth-compact.json --std c++17 --cc g++ --backend clang --reduced
```

### Deep callable aliases and single prototype edits

The structural renderer uses a work stack for callable parameters and
return types. It can follow supported declarators past four callable
levels. The compiler replay checks depths five and eight with free
function pointer parameters and member function pointers using both
parameter and return slots. The CLI witness embeds a 32-level chain in a
signature with a second callback parameter and a callback return. It also
compiles the types shown in the report for live and saved operands. A
synthetic AST checks 1,200 levels in the renderer itself.

For depth `d`, the one-edit observation has `2d + 1` values. There is one
equality control and one row in each direction at each level, with the
other prototypes held in their fixed default state. Lean proves this
minimum for every `d`. The reference schedule has `4(2d + 1)` rows per
profile because it also crosses the old and new leaf spelling. The
reduced schedules use 11 of 44 rows at depth five and 17 of 68 at depth
eight. Both schedules also compile selected joint edits that sit outside
this single-edit observation. [Lean proof](../../../formal/lean/AbiLean/CallableSingleEdits.lean)

```sh
python -m abiforge.run.deep_callable_aliases deep-callables.json --std c++17 --cc g++ --backend clang
python -m abiforge.run.deep_callable_aliases deep-callables-compact.json --std c++17 --cc g++ --backend clang --reduced
```

### Class template specializations and vectorcall in callable aliases

Both header readers use Clang's canonical named record for concrete class
template specializations. The replay varies type, integer and template
template arguments and the specialized owner of a pointer to a data
member. It places the operand in a parameter or return slot of a free or
member function pointer alongside another callable type. In the default
argument profile, `Defaulted<int>` and `Defaulted<int, 2>` compile to the
same specialization. The ordered slot and callback types require 16 of
64 pairs per distinct profile. The default argument profile needs four.
[Ordered type proof](../../../formal/lean/AbiLean/NestedCallableAliases.lean)
and [default argument proof](../../../formal/lean/AbiLean/CallableSpecializationTypes.lean).

The separate Clang x86-64 Linux replay compares the default convention
with `__vectorcall` and `__attribute__((vectorcall))`. The two decorated
spellings compile to the same type. The replay also changes the prototype
type and varies a direct or named leaf in parameter and return positions.
Lean requires 16 of 144 pairs to preserve the ordered convention and
prototype types. The reference schedule exercises both decorated
spellings, and the CLI witness combines a specialization change with a
`vectorcall` change and checks the reported types against the compiler.
[Vectorcall proof](../../../formal/lean/AbiLean/CallableSpecializationTypes.lean)

```sh
python -m abiforge.run.callable_specializations_and_vectorcall class-specializations.json --std c++17 --cc g++ --backend clang
python -m abiforge.run.callable_specializations_and_vectorcall vectorcall.json --std c++17 --backend castxml --vectorcall --reduced
```

### Concrete `decltype` and regcall in callable aliases

Both header readers follow the compiler's resolved `decltype` type. The
replay varies value, lvalue reference and function pointer operands. It
uses direct spelling, `decltype` of an id-expression and `decltype` of a
call. The reference profile parenthesizes the id-expression so that the
compiler yields an lvalue reference. Each operand can be an argument or
a result in a free or member function pointer with a second callback type.
The full schedule uses 144 ordered pairs per fixed profile. Lean proves
16 are necessary and sufficient to preserve the ordered operand and
callback types. The compiler checks that the discarded spelling factor
preserves those types for the measured operand profiles.
[Decltype proof](../../../formal/lean/AbiLean/CallableDeducedTypes.lean)

On Clang x86-64 Linux, the `regcall` keyword and GNU attribute produce the
same convention and both differ from the target default. The `regcall`
schedule needs 16 of 144 ordered pairs to preserve the normalized
convention and prototype types per fixed profile. A live and saved CLI
witness changes `vectorcall` to `regcall` inside a `decltype` operand and
checks the reported types with the compiler. Dependent expressions and
anonymous or local result types remain open.
[Regcall proof](../../../formal/lean/AbiLean/CallableDeducedTypes.lean)

```sh
python -m abiforge.run.callable_deduced_types decltype.json --std c++17 --cc g++ --backend clang
python -m abiforge.run.callable_deduced_types regcall.json --std c++17 --backend castxml --regcall --reduced
```

### Enum underlying types and preservation conventions in callable aliases

Both header readers resolve the integer type of a concrete enum when an
operand uses `std::underlying_type`, `std::underlying_type_t`, or the Clang
`__underlying_type` node recorded by the AST. The replay varies signedness
for a scoped enum and width for an unscoped enum with a fixed base. It
compares direct spelling, the intrinsic, and the standard trait in input
and result positions of free and member function pointers. The compiler
confirms type equality across equivalent spellings. The ordered operand
and callback types require 16 of 144 pairs per fixed profile.
[Operand proof](../../../formal/lean/AbiLean/CallableDeducedTypes.lean)

On Clang x86-64 Linux, the default, `preserve_most`, and `preserve_all`
conventions have distinct function types. Plain and underscore forms of
each GNU attribute produce the same type. Lean requires 36 of 400 pairs
per fixed profile to preserve the ordered normalized convention and
prototype types. The reference replays include both directions between
the two preservation conventions. The CLI witness checks a joint enum
underlying type and preservation convention edit and recompiles the
reported types.
[Preservation proof](../../../formal/lean/AbiLean/CallableConventionDepth.lean)

```sh
python -m abiforge.run.callable_underlying_and_preservation underlying.json --std c++17 --cc g++ --backend clang
python -m abiforge.run.callable_underlying_and_preservation preservation.json --std c++17 --backend castxml --preservation --reduced
```

### Reference removal and Swift calling conventions in callable aliases

Both header readers follow the concrete Clang `__remove_reference_t`
result type. The replay removes an lvalue reference from const scalar
types or an rvalue reference from function pointer types. It compares
that intrinsic with a direct spelling and the standard library trait
inside parameter and return slots of free and member function pointers.
The reduced schedule uses the intrinsic and needs 16 of 144 pairs per
fixed profile to preserve the ordered resolved operand and callback types.
[Operand proof](../../../formal/lean/AbiLean/CallableDeducedTypes.lean)

On Clang x86-64 Linux, default, `swiftcall`, `swiftasynccall` and
`preserve_none` produce distinct function types. Both GNU spellings of
each attribute produce the same type. The reduced schedule needs 64 of
784 pairs per fixed profile to preserve ordered normalized conventions
and prototype types. The live and saved CLI witness checks a joint
reference removal and calling convention edit and recompiles the report's
types. Swift parameter roles such as `swift_context` remain open. A
native test confirms that the structural extractor leaves the role-bearing
type unresolved.
[Convention proof](../../../formal/lean/AbiLean/CallableConventionDepth.lean)

```sh
python -m abiforge.run.callable_reference_transform_and_conventions reference.json --std c++17 --backend clang
python -m abiforge.run.callable_reference_transform_and_conventions conventions.json --std c++17 --backend castxml --conventions --reduced
```

### CV removal and decay in callable aliases

Both header readers use the result type Clang records for `__remove_cv`,
`__remove_cvref`, and `__decay`. The replay compares direct, intrinsic and
standard trait spellings in parameter and result slots of free and member
function pointers. Before C++20 the standard spelling for cvref removal
composes `std::remove_reference` with `std::remove_cv`.

The distinct profiles vary pointee qualification, the extent of an array
after cvref removal, the inner extent after multidimensional array decay,
and the prototype of a decayed function. These profiles need 16 of 144
pairs to preserve the ordered transformed operand and callback types.
The stable profiles vary scalar cv and reference category or the outer
extent of a multidimensional array. Clang confirms the same transformed
operand type for both states in each profile. Four of 144 pairs then
preserve the ordered callback types. Both reduced schedules keep the
intrinsic spelling. A live and saved CLI witness combines transform
changes and recompiles the reported types.
[Lean proofs](../../../formal/lean/AbiLean/CallableDeducedTypes.lean)

```sh
python -m abiforge.run.callable_cv_and_decay cv-decay.json --std c++17 --backend clang
python -m abiforge.run.callable_cv_and_decay cv-decay-compact.json --std c++17 --backend castxml --reduced
```

### Pointer removal, array extent removal, and lvalue reference addition

Both header readers follow the result type Clang records for
`__remove_pointer`, `__remove_extent`, `__remove_all_extents`, and
`__add_lvalue_reference`. AbiForge compares direct spelling, the Clang
intrinsic and the standard trait in input and result slots of free and
member function pointers.

The distinct profiles retain pointee cv after removing a pointer layer,
retain an inner extent after removing the outer extent, retain element cv
after removing all extents, or retain referent cv when adding an lvalue
reference. Each needs 16 of 144 ordered pairs. The stable profiles vary
the discarded outer extent or form an lvalue reference from `T&` and
`T&&`. Clang confirms that the transformed operand type is equal within
each profile. Four of 144 pairs then preserve the ordered callback types.
[Per-profile proofs](../../../formal/lean/AbiLean/CallableDeducedTypes.lean)

Lean also proves a lower bound of 288 pairs across the full 3,456-pair
reference schedule when observations retain their operand profile, input
or result position, and free or member pointer shape. The reduced
AbiForge schedule attains that bound with the intrinsic spelling in each
case. A live and saved CLI witness checks the four transforms together
and recompiles the reported types.
[Full schedule proof](../../../formal/lean/AbiLean/CallableIndirectionTransforms.lean)

```sh
python -m abiforge.run.callable_indirection_transforms indirection.json --std c++17 --backend clang
python -m abiforge.run.callable_indirection_transforms indirection-compact.json --std c++17 --backend castxml --reduced
```

### Qualifier removal, pointer addition, and rvalue reference addition

Both header readers follow the result types of Clang's `__remove_const`,
`__remove_volatile`, `__add_pointer`, and `__add_rvalue_reference`. AbiForge
compares direct types, intrinsics and standard trait spellings in argument
and result positions of free and member callable pointers.

The distinct profiles preserve volatile after const removal, preserve const
after volatile removal, retain a function prototype when forming its
pointer, or distinguish `T&` from `T&&` when adding an rvalue reference.
The qualifier profiles place a pointer around the result to retain the
remaining qualification through parameter adjustment. The stable profiles
vary const alone or add an rvalue reference to `T` and `T&&`. Clang confirms
that each of these two profiles has a single result type. The reduced
schedule keeps 16 of 144 pairs for each distinct profile and 4 of 144
pairs for each stable profile.
[Per-profile proofs](../../../formal/lean/AbiLean/CallableDeducedTypes.lean)

These profiles use the same tagged schedule as the pointer and array
removal replay. Lean proves that 288 of 3,456 pairs preserve the ordered
operand and callback types with their profile, slot position and pointer
shape. The CLI regression also tests array pointer addition and controls
for removing just the chosen qualifier, forming a pointer from either
reference category, and retaining an existing rvalue reference.
[Full schedule proof](../../../formal/lean/AbiLean/CallableIndirectionTransforms.lean)

```sh
python -m abiforge.run.callable_qualifier_pointer_reference qualifier-pointer-reference.json --std c++17 --backend clang
python -m abiforge.run.callable_qualifier_pointer_reference qualifier-pointer-reference-compact.json --std c++17 --backend castxml --reduced
```

### Signedness transforms in callable aliases

Both header readers follow Clang's resolved results for `__make_signed`
and `__make_unsigned`. AbiForge compares concrete integer spellings,
intrinsic aliases, and `std::make_signed` or `std::make_unsigned` in
parameter and result slots. The fixture declares the intrinsic aliases
before including `<type_traits>` because libstdc++ uses the builtin
names as identifiers. Pointers to the transformed result keep the
remaining qualification visible in callable parameter types.

Four profiles preserve a width or qualification difference, including
conversions of scoped enums to concrete integer types. Two profiles
have the same result after signedness normalization or replacing an
enum operand with an integer operand. The compiler confirms each result
in the reference schedule. Lean requires 16 of 144 pairs per distinct
profile and 4 of 144 per stable profile. Both reduced schedules use the
intrinsic spelling.
[Per-profile proofs](../../../formal/lean/AbiLean/CallableDeducedTypes.lean)

The 288-pair reduction matches the Lean schedule for the 3,456 ordered
pairs tagged by operand profile, slot position and pointer shape. A CLI
regression with direct intrinsics compares live headers and saved
snapshots and recompiles the reported types.
[Full schedule proof](../../../formal/lean/AbiLean/CallableIndirectionTransforms.lean)

```sh
python -m abiforge.run.callable_signedness signedness.json --std c++17 --backend clang
python -m abiforge.run.callable_signedness signedness-compact.json --std c++17 --backend castxml --reduced
```

C++26 is pinned to the [WG21 N5050 source](https://github.com/cplusplus/draft/tree/8ab1a9b574d97fea3809a2885c7f41f5d60b93f6/source),
the basis of the C++26 Draft International Standard identified in the
[N5051 editor's report](https://www.open-std.org/jtc1/sc22/wg21/docs/papers/2026/n5051.html).
The C++26 lane replays 330 registered edits across 299 heads using GCC 14.2
and Clang 19.1.7 for the frozen clients. The independent pack-index type and
expression lanes add two heads, the enum-import lane adds two, and the GNU
line-marker and conditional-explicit lanes add one each. The aggregate
designator lane adds two, three-way comparison adds two, and
static lambdas add two. The C++26
`class-property-specifier` witness exercises
`final`, which used the `class-virt-specifier` head through C++23.
Regenerate the C++26 column from the pinned source with
`python research/standard-space/single-factors/import_grammar.py --cxx26-source PATH_TO_DRAFT/source`.
All N5050 heads have a registered witness. Many heads still have open
alternatives, interaction cases or checker gaps.
See [how many scenarios a rule needs](#how-many-scenarios-a-rule-needs)
for the counting method and the shared two-state models.

The [N5055 editor's report](https://www.open-std.org/jtc1/sc22/wg21/docs/papers/2026/n5055.html)
places N5054 in C++29. Its Annex A adds seven heads to N5050.
Six have registered witnesses, compiler and checker observations and
scoped reductions from earlier replay work. These are
`designated-only-initializer-list`, `nofun-declarator`,
`nofun-type-id`, `noptr-nofun-declarator`, `ptr-nofun-declarator`
and `simple-template-name`. Their existing replays use C++26-compatible
forms. The seventh, `pack-index-template-name`, remains open in the
N5054 delta. GCC 16.2 and Clang 22.1 reject
`template<template<class> class... T> using X = T...[0]<int>;`.

### Virtual exception specifications and finality

The replay holds the finality profile fixed across each release pair. Its
three profiles cover an open virtual method, a `final` method and a virtual
method on a `final` class. Each release compiles a direct call and checks the
evaluated exception specification. A second probe tries the same throwing
override against both releases. Every release exports the same method symbol.
GCC 14.2 with CastXML and Clang 19.1.7 with the Clang header backend replay
these observations from C++11 through C++26. abicheck reports the override
break only where the old header accepted that client and the new header
rejects it upon adding `noexcept`.

The [Lean certificate](../../../formal/lean/AbiLean/NoexceptOverrides.lean)
proves that **12 ordered pairs** cover the three profiles and the four ordered
values of the exception specification. Both spellings of each value give a
full schedule of **48 pairs**. The certificate preserves the two evaluated
specifications and acceptance of the fixed override on both sides, with a
distinct observation for each finality profile. Changing finality between
releases and clients that use exception specifications as function types
remain outside this schedule.

```sh
python -m formal.experiments.noexcept_overrides reference.json --cc g++ --backend castxml --std c++17
python -m formal.experiments.noexcept_overrides reduced.json --cc g++ --backend castxml --std c++17 --reduced
```

### Exception specifications on callback parameters

Each pair compares the same direct callback parameter under C and C++
linkage. GCC and Clang verify the exact types and whether each function can
accept a throwing callback. A nonthrowing callback works in every release.
The C-linkage symbol stays stable. The C++ symbol changes when the
pointed-to function's exception specification changes. Clang and CastXML
header snapshots both report `func_params_changed` for the stable export
when the type changes and retain an unchanged verdict for literal spelling
variants of the same type. The CastXML join preserves evidence of which
parameters were observed, including across saved snapshots.

The [Lean certificate](../../../formal/lean/AbiLean/CallbackNoexcept.lean)
proves that **four ordered pairs** suffice for the ordered specification
values, throwing-client acceptance and symbol stability under both linkages.
The full schedule replays **16 pairs** using two spellings of each value on
each side. This replay covers C++17 through C++26. Member pointers have a
separate schedule below. Nested callback declarators and nonliteral exception
expressions remain open.

```sh
python -m formal.experiments.callback_noexcept reference.json --cc g++ --backend castxml --std c++17
python -m formal.experiments.callback_noexcept reduced.json --cc g++ --backend castxml --std c++17 --reduced
```

### Ref and exception qualifiers on member function pointer parameters

The replay holds the owning class, argument type, and receiver cv-qualification
fixed. GCC and Clang check invocation on mutable lvalues and rvalues, acceptance
of a throwing member pointer with the same ref-qualifier, and exact parameter
types. Each pair compiles under C and C++ linkage. The C symbol stays stable and
abicheck reports `func_params_changed` when either type qualifier changes.
Both backends also attribute an Itanium C++ symbol change to the old import.

C++11 and C++14 replay all nine ordered ref-qualifier pairs. From C++17,
each of the three ref-qualifiers combines with two exception values and two
literal spellings. The [Lean certificate](../../../formal/lean/AbiLean/MemberPointerQualifiers.lean)
proves that **36 of 144 pairs** are necessary and sufficient for the ordered
receiver and throwing-argument acceptance results and symbol stability.
Nested declarators and nonliteral exception conditions remain open.

```sh
python -m formal.experiments.member_pointer_qualifiers reference.json --cc g++ --backend castxml --std c++17
python -m formal.experiments.member_pointer_qualifiers reduced.json --cc g++ --backend castxml --std c++17 --reduced
```

### Callable pointer parameters written through aliases

Both replays support `--alias using` and `--alias typedef`. Each profile
holds the alias name and declaration form fixed while changing the pointer
type underneath. GCC and Clang check the exact types and consumer acceptance
through the alias. CastXML and Clang retain the written name and record the
resolved type separately in the snapshot. The checker reports a stable C
export's changed parameter when both releases establish the type.

The full and reduced runs preserve the same observations under each alias form.
The callback certificate still uses **4 of 16 pairs**, and the member pointer
certificate uses **36 of 144 pairs** from C++17. C++11 and C++14 replay all
nine ref-qualifier pairs for each member pointer alias form. The observation
counts apply to each fixed alias form. Changes to standalone alias declarations
and alias templates have separate obligations.

```sh
python -m formal.experiments.callback_noexcept aliases.json --cc g++ --backend castxml --std c++17 --alias using
python -m formal.experiments.member_pointer_qualifiers aliases-reduced.json --cc clang++ --backend clang --std c++17 --alias typedef --reduced
```

### Member function pointers with indirect signature types

This C++20 replay exercises two interactions between `ptr-operator`
and `parameters-and-qualifiers` on already registered grammar heads.
One member function takes a pointer to a const pointer to a named
record. The other takes a callback whose parameter refers to a named
record. In both cases, the candidate records share a leaf name and
differ in namespace. The two choices vary independently. The compiler
checks exact signature equality across direct spelling, aliases,
`decltype` and macro-spelled `decltype`, with unchanged ELF exports.

abicheck distinguishes both scopes in member pointer parameters using
DWARF from GCC 14 and Clang 19. It retains cv qualifiers on the
pointer layer they qualify. The ordered release pairs check
`func_return_changed` for each changed factory and the matching
`BREAKING` or `NO_CHANGE` verdict. Regression tests also compare live
ELF and saved snapshots. Array declarators and callbacks used as return
types have a [separate replay](#member-function-pointers-with-composed-returns).

The shared [Lean certificate](../../../formal/lean/AbiLean/ReflectedMemberPointers.lean)
proves that **five pairs** preserve no change and the two directions of
each isolated change. The four simultaneous-change outcomes are needed
when the contract requires the **exact joint report**, bringing that
minimum to **nine**. Preserving **both ordered types** requires **16**.
The full schedule has 256 pairs. Each compact schedule still compiles
all 16 releases and checks 12 spelling controls.

```bash
python -m formal.experiments.reflected_member_pointers indirect-full.json --cc g++ --indirections
python -m formal.experiments.reflected_member_pointers indirect-isolated.json --cc g++ --indirections --isolated-findings
python -m formal.experiments.reflected_member_pointers indirect-findings.json --cc g++ --indirections --findings-only
python -m formal.experiments.reflected_member_pointers indirect-ordered.json --cc g++ --indirections --reduced
```

### Member function pointers with composed returns

This C++20 replay combines a member function declarator with a callback
return or a reference to a two-dimensional array. The callback parameter
and array element select qualified types independently, with the same leaf
name in each namespace. GCC and Clang verify the precise return types for
direct spelling, aliases, `decltype` and macro-spelled `decltype`.
They also reject the type with the array bounds swapped even though it
has the same number of elements. All releases export the same factories.

abicheck composes the declarator from DWARF, attaching function and array
suffixes at the corresponding layer. This keeps the qualified record
names, the member's own qualifiers and the array dimensions in their
declared order. It reports only the changed factories on ELF and stored
snapshots. This replay covers fixed C++ arrays and pointers to ordinary
subroutines. Nonconstant DWARF bounds and vector types retain their
existing fallback spelling. Nested pointers to members have a
[separate replay](#member-function-pointers-returning-pointers-to-members).

The [Lean certificate](../../../formal/lean/AbiLean/ReflectedMemberPointers.lean)
requires **five pairs** for isolated findings, **nine** for the exact
joint findings and **16** for ordered type evidence. Both compiler
profiles check the full 256 pairs against the three schedules.

```bash
python -m formal.experiments.reflected_member_pointers composed-full.json --cc g++ --composed-returns
python -m formal.experiments.reflected_member_pointers composed-isolated.json --cc g++ --composed-returns --isolated-findings
python -m formal.experiments.reflected_member_pointers composed-findings.json --cc g++ --composed-returns --findings-only
python -m formal.experiments.reflected_member_pointers composed-ordered.json --cc g++ --composed-returns --reduced
```

### Member function pointers returning pointers to members

Two C++20 factories return member function pointers. One member returns
a pointer to a data member whose record type selects one of two
namespaces. The other returns a pointer to a member function whose
owning class selects one of two namespaces. The outer class is fixed.
The two choices vary independently across direct declarations, aliases,
`decltype` and macro-spelled `decltype`. GCC and Clang test the exact
types and reject swapping the inner and outer object qualifiers.

abicheck reads each owner and qualifier at its own DWARF node. It keeps
the data member's qualified type and the nested function declarator in
their source-level positions. A separate compiler control uses the same
class at both levels and verifies the outer pointer's `const` on both
an exported variable and a record member. The exact findings are checked
on live ELF and stored snapshots. Unresolved owner or implicit-object
links still limit what the DWARF reader can recover.

The [Lean certificate](../../../formal/lean/AbiLean/ReflectedMemberPointers.lean)
requires **five pairs** for isolated changes, **nine** for exact joint
findings and **16** for preserving ordered types. The full reference
contains 256 pairs and every schedule checks 12 spelling controls.
The repeated-owner qualifier control is checked separately.

```bash
python -m formal.experiments.reflected_member_pointers nested-full.json --cc g++ --nested-members
python -m formal.experiments.reflected_member_pointers nested-isolated.json --cc g++ --nested-members --isolated-findings
python -m formal.experiments.reflected_member_pointers nested-findings.json --cc g++ --nested-members --findings-only
python -m formal.experiments.reflected_member_pointers nested-ordered.json --cc g++ --nested-members --reduced
```

### Annotations and immediate blocks

The C++26 witness covers `annotation`, `annotation-list` and
`consteval-block-declaration`. Two annotations on one function each
encode a type reflection. An immediate block reads those annotations
and defines an aggregate with two member pointer fields. The witness
uses one annotation list, consecutive attributes, annotations across
two declarations, and a macro-spelled list in the same translation unit.
GCC 16 accepts exactly one candidate type per factory and rejects the
block when an integer annotation is extracted as a reflection.

The two factory types differ independently in a record return or an
enum reference parameter within the member function signature. Both
record candidates and both enum candidates have the same leaf name,
and every release exports the same two ELF symbols. abicheck resolves
the qualified type from DWARF through aliases, cv qualifiers and
references. The report contains the exact `func_return_changed`
findings and `BREAKING` for genuine changes. GCC and Clang regression
controls compare live ELF and saved snapshots with direct and aliased
signature components. Annotation and block semantics are witnessed
through their emitted effects. Header extraction and reflection across
translation units are open. Refresh both DWARF snapshots to recover
scope information from binaries dumped by an older extractor.

The shared [Lean certificate](../../../formal/lean/AbiLean/ReflectedMemberPointers.lean)
requires **16 of 256** pairs to retain the ordered type evidence or
**nine** to retain the exact checker findings. Both reductions build
all 16 releases and check 12 equivalent spelling pairs independently.

```bash
python -m formal.experiments.reflected_member_pointers annotations-full.json --cc g++-16 --annotations
python -m formal.experiments.reflected_member_pointers annotations-compact.json --cc g++-16 --annotations --reduced
python -m formal.experiments.reflected_member_pointers annotations-findings.json --cc g++-16 --annotations --findings-only
```

### Expansion statements

The C++26 witness covers `expansion-statement`, `expansion-initializer`
and `expansion-init-list`. A compile-time expansion chooses the parameter
type of one member function pointer and the qualified owner of another.
Four forms exercise an enumerating list, a trailing comma, a
destructuring expression and a macro-spelled list with a separate empty
expansion. GCC 16 accepts one exact candidate type per factory and
rejects a scalar as the expansion initializer.

abicheck reads the member subroutine and its qualified owner from
DWARF. It uses the implicit object's type for `const` and `volatile`
and removes that hidden argument from the parameter list. Both live
binary and saved comparisons produce `func_return_changed` and
`BREAKING` when the chosen signature changes with the same ELF
exports. Separate GCC and Clang controls check variadic parameters,
the member's rvalue qualifier and an outer pointer qualifier.
The witness covers emitted DWARF. Header extraction of `template for`
and member pointer exception specifications remain open.

The shared [Lean certificate](../../../formal/lean/AbiLean/ReflectedMemberPointers.lean)
proves a minimum of **16 of 256** pairs for both ordered pointer types
and **nine** for the exact findings. Both schedules build all 16
releases and test 12 spelling pairs.

```bash
python -m formal.experiments.reflected_member_pointers expansion-full.json --cc g++-16 --expansion
python -m formal.experiments.reflected_member_pointers expansion-compact.json --cc g++-16 --expansion --reduced
```

### Contract assertions

The C++26 witness covers `assertion-statement`, `attributed-identifier`,
`function-contract-specifier`, `function-contract-specifier-seq`,
`postcondition-specifier`, `precondition-specifier` and
`result-name-introducer`. Three independently instantiated functions
select a valid or missing member in a precondition, a postcondition or
a statement assertion. GCC 16 compiles each frozen client in strict C++26
with `-fcontracts`. The provider keeps the same ELF export. Four forms
exercise the original names, renaming, parentheses and macro expansion.

The checker records the first source-located error in stderr SARIF
and reports `consumer_probe_rejected` with `API_BREAK` for each newly
rejected client. The text and SARIF configurations identify the same
failed clients. The comparison also reads SARIF already stored in a
matrix. Warnings and errors without a source location yield no
consumer rejection. This witness measures compile-time instantiation
and uses the bare identifier alternative of `attributed-identifier`.
Runtime enforcement, the attribute-bearing alternative and header
backend extraction of contract expressions remain open.

The [Lean certificate](../../../formal/lean/AbiLean/ContractAssertions.lean)
proves a minimum of **64 of 1024** ordered pairs for both releases'
three compiler outcomes. **Eight** pairs preserve the set of newly
rejected clients and the verdict. The report projection omits diagnostic
paths and columns. Both replay sizes build all 32 releases and run
24 spelling comparisons.

```bash
python -m formal.experiments.contract_assertions contracts-full.json --cc g++-16
python -m formal.experiments.contract_assertions contracts-compact.json --cc g++-16 --reduced
```

### Reflected data-member pointers

The C++26 witness covers `computed-type-specifier`, `reflect-expression`,
`reflection-name`, `splice-expression`, `splice-scope-specifier`,
`splice-specialization-specifier`, `splice-specifier` and
`splice-type-specifier`. The first exported factory independently
selects an `int` or `long` member. The second selects an `int` member
in either of two namespaces whose owning classes have the same leaf
name. GCC 16 in strict C++26 mode with `-freflection` accepts exactly one
candidate type per factory. It rejects a namespace reflection used
as a type.

The checker reads the member and its qualified owning class from the
DWARF pointer-to-member entry. A typedef spelling or specialization
that selects the same member pointer compares equally. The exact
`func_return_changed` and `BREAKING` verdict survive a change to either
component with unchanged ELF exports. Both live binary comparisons and
saved snapshots use this evidence. Old snapshots that only contain the
DWARF tag cannot establish a change. The witness measures the binary and
DWARF path. Reflection syntax in header backends, pointers to member
functions and older snapshots that only retain typedef names remain
outside this observation.

The [Lean certificate](../../../formal/lean/AbiLean/ReflectedMemberPointers.lean)
proves a minimum of **16 of 256** pairs to preserve both types on both
sides and **nine** to preserve the exact return-type findings. GCC 16
replays all 256 pairs and the 16 ordered representatives, including
the nine report representatives. Both runs check 12 spelling pairs.

```bash
python -m formal.experiments.reflected_member_pointers reflected-full.json --cc g++-16
python -m formal.experiments.reflected_member_pointers reflected-compact.json --cc g++-16 --reduced
```

### Type template-template defaults

The C++26 witness covers `type-tt-parameter` and
`type-tt-parameter-default`. Each of two holders independently defaults
to one of two class templates. The frozen clients instantiate each holder
with its default and test the exact selected specialization.
Four forms cross the parameter keyword, the optional `template`
disambiguator, and spaces and comments within the qualified name. The
compiler rejects a non-template in the same default position.

Clang and the CastXML Clang join normalize the qualified name from the
AST's source range. Both report an exact `template_param_default_changed`
and `API_BREAK` when a default switches templates with the ELF export
unchanged. Spelling-only pairs yield `NO_CHANGE` with the default recorded.
Multi-token macro expansions and qualifiers that contain a template-id
remain unrecorded when the AST gives only the source spelling.

The [Lean certificate](../../../formal/lean/AbiLean/TypeTemplateDefaults.lean)
requires 16 of the 256 ordered comparisons to preserve both selected
defaults on both sides. This also preserves the direction and values of
each finding. Both replays build all 16 releases and check 12 spelling
controls. GCC and Clang each run with both header backends.

```bash
python -m formal.experiments.type_template_defaults type-template-defaults-full.json --cc g++ --backend castxml
python -m formal.experiments.type_template_defaults type-template-defaults-compact.json --cc clang++ --reduced
```

### Variable and concept template-template defaults

The C++26 witness covers `variable-tt-parameter` and
`concept-tt-parameter`. Each of two holders independently selects a default
and a frozen client checks its variable value or concept truth value.
Four forms use a literal name, an object-like macro, an argument to a
function-like macro and an object-like alias chain. Clang 22 compiles
the releases and rejects using a concept as the variable template
default or a variable template as the concept default.

The Clang default reader uses the original spelling only when both ends
of the AST range identify the same expansion and the same source token.
Changing a default through any of the four forms reports the exact
`template_param_default_changed` and `API_BREAK` with the ELF export
unchanged. Spelling controls yield `NO_CHANGE` with both defaults
recorded. The CastXML join shares the reader. A separate C++20 witness
tests type defaults through both backends. The variable and concept
witness uses the Clang header backend. Multi-token or synthesized
macro spellings and overload identity between otherwise identical
function templates of the three parameter categories remain open.

The shared [Lean certificate](../../../formal/lean/AbiLean/TypeTemplateDefaults.lean)
proves a minimum of **16 of 256** pairs for both ordered selections.
There are **nine** distinct exact report outcomes. Each holder is
unchanged, changes to its first template, or changes to its second,
and the two holders are independent. The nine representatives are
included in the 16-pair replay and have the same reports as the full
run. Each replay also checks 12 spelling pairs.

Select Clang 22 as `clang` and `clang++` to replay both schedules.

```bash
python -m formal.experiments.type_template_defaults variable-concept-full.json --cc clang++ --variable-and-concept
python -m formal.experiments.type_template_defaults variable-concept-compact.json --cc clang++ --variable-and-concept --reduced
```

### Nested nofun declarators

The C++26-mode witness uses nested trailing-return syntax mapped to
`nofun-type-id`, `nofun-declarator`, `ptr-nofun-declarator` and
`noptr-nofun-declarator` in N5054. Each of two exported
factories independently returns a pointer or a reference to a function.
That function uses its own trailing return to name a pointer to an
array. Four spellings vary the inner parameter names and how they spell
the array bound, including macro expansion. The compiler rejects a bare
function as the factory's return type.

abicheck reads the outer function's qualifiers before its first
trailing-return arrow. A nested reference produces
`func_return_changed` and `return_pointer_level_changed`. The factory's
own ref-qualifier stays empty. Stored declarations with confirmed free
function kind also exclude a ref-qualifier from the comparison. Separate
compiler checks cross outer and callback `noexcept` for the Clang and
CastXML outer-function observation. CastXML still omits the returned
callback's own exception specification from its type spelling.

The [Lean certificate](../../../formal/lean/AbiLean/NofunDeclarators.lean)
requires 16 of 256 ordered comparisons to preserve the two return kinds
and pointer depths on each side. GCC and Clang build all 16 releases
and each header backend checks the exact report. The compact replay checks
12 spelling controls. This certificate covers those type and depth
observations.

```bash
python -m formal.experiments.nofun_declarators nofun-full.json --cc g++ --backend castxml
python -m formal.experiments.nofun_declarators nofun-compact.json --cc clang++ --reduced
```

### Template-argument names

Two factories independently select a class template as the argument to
`Choice`. Each selection crosses four spellings. The typed client checks a
qualified name, a namespace alias, a using-declaration and the `template`
disambiguator. It validates both candidate return types for each exported
function with unchanged ELF export names. A separate control selects an
alias template whose resulting `Choice` specialization has a distinct
identity and the same size as the original.

Clang records the return type of a direct `return {};` in its contextual
initializer. abicheck uses this exact specialization on both sides when
available and keeps the declared spelling for comparisons that lack the
new observation. Equivalent names yield `NO_CHANGE`. Changing the
selected template yields both return-type findings with the complete
types and a `BREAKING` verdict.

The [Lean certificate](../../../formal/lean/AbiLean/TemplateArgumentNames.lean)
retains 16 of the 256 ordered comparisons. It preserves both selected types
on each side, so it also preserves the directional return findings. GCC and
Clang build every release and the Clang header backend checks each exact
report, including 12 spelling controls. This witness covers by-value
free-function returns with a direct contextual list initializer.

```bash
python -m formal.experiments.simple_template_names template-arguments-full.json --cc g++ --backend clang --template-arguments
python -m formal.experiments.simple_template_names template-arguments-compact.json --cc clang++ --backend clang --template-arguments --reduced
```

### Simple template names in deduction guides

Two C++26 deduction guides name the same class template and independently
select `Box<int>` or `Box<long>` for two factory functions. The factories
cross four call spellings, including braces and macro expansion. Strict GCC
and Clang consumers test both candidate return types of each factory with
`static_assert`. The ELF export names remain stable. N5054 gives the
guide's template name its own `simple-template-name` head.

CastXML leaves these deduced specializations unresolved in its XML. abicheck
now joins the Clang return observation by mangled function name and reuses
the matching complete CastXML record. The live and saved header comparisons
report the exact previous and current return types under
`func_return_changed` and `template_return_type_changed`. An older
CastXML snapshot with only the unresolved return tag reports a risk and
identifies the evidence gap.

The [Lean certificate](../../../formal/lean/AbiLean/SimpleTemplateNames.lean)
requires 16 of the 256 ordered comparisons to preserve both compiler-observed
return types on each side. The full and compact replays check verdicts,
finding identities and both type spellings. Both build all 16 releases and
check 12 spelling controls. This witness covers named, by-value class
specializations on free functions.

```bash
python -m formal.experiments.simple_template_names simple-templates-full.json --cc g++
python -m formal.experiments.simple_template_names simple-templates-compact.json --cc clang++ --backend clang --reduced
```

### Friend type lists

The C++26 witness covers `friend-type-declaration`,
`friend-type-specifier-list` and `friend-type-specifier`. It varies
access for two independent classes and keeps an always-granted sibling.
The four spellings use plain type names, elaborated types, qualified
`typename` names and reversed list order. A separate pack-expansion control
checks that the listed instantiation grants access and another rejects it.
GCC 15 compiles each consumer independently in strict C++26 mode.

The saved consumer matrices use text and GCC JSON diagnostics. abicheck
reports the exact `consumer_probe_rejected` and `API_BREAK` when a matching
client loses access to the private member and ELF exports are unchanged.
The comparison also accepts a complete stored GCC JSON document. Warnings
and errors without source locations carry no rejection finding.

The [Lean certificate](../../../formal/lean/AbiLean/FriendTypeLists.lean)
keeps 16 of 256 ordered comparisons to preserve both access bits on each
side. The full and compact replays agree on verdicts and finding identities
for both diagnostic formats. Both schedules build all 16 releases and check
12 spelling controls. The certificate covers the declared consumers and
their access transitions.

```bash
python -m formal.experiments.friend_type_lists friend-lists-full.json --cc g++-15
python -m formal.experiments.friend_type_lists friend-lists-compact.json --cc g++-15 --reduced
```

### Structured bindings

The C++26 witness covers `structured-binding-declaration`,
`sb-identifier-list` and `sb-identifier`. Two binding lists independently
select one of two elements. Each release uses one of four spellings obtained
by crossing local renaming with `[[maybe_unused]]` on individual names.
The compiler also accepts a one-name reference binding with an attribute.
Binding packs have a [separate replay](#structured-binding-pack-sizes).

The C++26 `condition-declaration` witness independently changes the
result of the contextual Boolean conversion for each decomposition.
Frozen clients observe which of two bound values each branch returns. Four forms cover
the original names, a local rename, `[[maybe_unused]]` on a binding name
and the same attribute on the whole decomposition. An independent probe
removes the conversion and confirms that the compiler rejects the
condition.

The Clang source fingerprint keeps the initializer and other attributes
while ignoring `UnusedAttr` on either binding representation. Renaming or
adding the unused attribute yields `NO_CHANGE`. A changed branch yields
`inline_body_changed` and `COMPATIBLE_WITH_RISK` with the same provider
export. The replay uses strict GCC 15 and Clang 19 with its
`-Wno-binding-in-condition` extension flag. Both use Clang source evidence.

The shared [Lean certificate](../../../formal/lean/AbiLean/StructuredBindings.lean)
proves that **16 of 256** pairs are necessary and sufficient to preserve
the ordered branch outputs for the two clients. It also proves that
**two pairs** are necessary and sufficient for this fixture's verdict and
finding kind and symbol. One keeps both outputs and the other changes
the second output. Both pairs occur in the 16-pair replay, which also
checks 12 explicit spelling comparisons.

```bash
python -m formal.experiments.structured_bindings condition-full.json --cc g++-15 --condition
python -m formal.experiments.structured_bindings condition-compact.json --cc clang++ --condition --reduced
```

The frozen client executes both branches of a public inline function.
Clang source capture now ignores the binding's unused attribute in the
body fingerprint. A change in the selected element still reports
`inline_body_changed` and `COMPATIBLE_WITH_RISK` with unchanged ELF exports.
A separate regression checks that a used `[[deprecated]]` binding still
affects the source report and is rejected with
`-Werror=deprecated-declarations`. Snapshots with an older Clang source
recipe are reported as having incomplete comparable source evidence.

The [Lean certificate](../../../formal/lean/AbiLean/StructuredBindings.lean)
requires 16 of 256 ordered comparisons to cover both client outputs on both
sides. GCC 15 and Clang 19 independently execute all 16 releases in C++26
mode, and the full replay agrees with the compact schedule on exact verdicts
and finding identities. The compact replay also checks 12 spelling controls.
The certificate covers these outputs and findings.

```bash
python -m formal.experiments.structured_bindings bindings-full.json --cc g++-15
python -m formal.experiments.structured_bindings bindings-compact.json --cc clang++ --reduced
```

### Structured binding pack sizes

The C++26 replay combines leading and trailing binding packs with
`sizeof...`. The two branches of an inline factory independently
choose a pack of length one or two. Four forms cross a local rename
with `[[maybe_unused]]` on the pack declarations. Each release checks
the deduced public return type and the two frozen client outputs with
the same ELF export. Separate compiler controls accept a middle pack
and an empty pack, then reject indexing the empty pack.

Clang JSON supplies the operand's name for `sizeof...` without a
declaration ID. abicheck binds it to a preceding local decomposition
in the visible compound-statement scope. Renaming that local pack
produces `NO_CHANGE` on live and saved source comparisons. Replacing
the operand with the other pack reports `inline_body_changed` and
`COMPATIBLE_WITH_RISK`. Template parameters keep their spelling evidence.
Older Clang source recipes have incomplete comparable body evidence.

GCC 16 and Clang 22 run the full 256 pairs and both scoped schedules.
The [Lean certificate](../../../formal/lean/AbiLean/StructuredBindings.lean)
requires **16** pairs for both ordered branch outputs and **two** for
the exact verdict, finding kind and symbol. Every run still builds
all 16 releases and checks 12 spelling controls.

```bash
python -m formal.experiments.structured_bindings packs-full.json --cc g++-16 --packs
python -m formal.experiments.structured_bindings packs-compact.json --cc clang++ --packs --reduced
python -m formal.experiments.structured_bindings packs-findings.json --cc clang++ --packs --findings-only
```

### Structured binding packs in control statements

The C++26 runner selects a control-statement form with `--pack-scope`.

| Statement | Condition or range declaration | Init statement |
| --- | --- | --- |
| `if` | `if-condition` | `if-init` |
| `switch` | `switch-condition` | `switch-init` |
| `for` | `for-condition` | `for-init` |
| Range-based `for` | `range-declaration` | `range-init` |
| `while` | `while-condition` | |

Each form crosses two branch selections with four spellings. The compiled
consumer distinguishes an enclosing pack of length one from a control-scope
pack of length two. The deduced public return type stays `int` and the ELF
export stays the same. Separate strict compiler controls check shadowing
and restoration of the outer binding, then reject an attempt to use an
inner pack after the statement ends.

abicheck preserves the binding past the declaration and through the
rest of its scope, including switch labels and a range loop body.
A rename keeps `NO_CHANGE`. A retarget to the other pack reports
`inline_body_changed` on `fixture::compute` with `COMPATIBLE_WITH_RISK`.
The by-value range loop makes Clang materialize implicit special members.
Their declarations remain in the source facts. Missing exports for them
are excluded from the source-to-binary provenance check.

GCC 16 and Clang 22 compare all 256 pairs for each form. For a fixed
form, the [Lean certificate](../../../formal/lean/AbiLean/StructuredBindings.lean)
requires 16 pairs for all ordered client outputs and two for the exact
verdict, finding kind and symbol. The runs also check 12 spelling controls
per form. Edits between statement forms and lambda captures are outside
this experiment.

```bash
python -m formal.experiments.structured_bindings switch-init-full.json --cc g++-16 --pack-scope switch-init
python -m formal.experiments.structured_bindings switch-init-ordered.json --cc clang++ --pack-scope switch-init --reduced
python -m formal.experiments.structured_bindings switch-init-findings.json --cc clang++ --pack-scope switch-init --findings-only
```

### Structured binding packs in lambdas

The C++26 replay holds one lambda introducer fixed while the two client
branches select between packs of length one and two.

| Lambda introducer | Runner argument after `--pack-capture` |
| --- | --- |
| `[]` | `empty` |
| `[=]` | `value-default` |
| `[&]` | `reference-default` |
| `[small..., large...]` | `value-packs` |
| `[&small..., &large...]` | `reference-packs` |

The `empty`, `value-default` and `reference-default` cases use the packs
only in a size expression, which requires no capture. The two explicit
forms capture both packs.
Clang JSON identifies a simple capture through the common source token of
its closure field and declaration reference. abicheck resolves size operands
through that scope and records the identities of expanded capture elements
in instantiated lambdas. Live and saved comparisons return `NO_CHANGE`
for renames and `inline_body_changed` for changes of pack selection.
The source graph keeps the callee, capture initializers and arguments
distinct when extracting call edges from the same AST.

Strict compiler controls distinguish an outer pack from a same-named
init-capture and from a same-named generic lambda parameter. They also
reject evaluated indexing of the outer pack in a lambda with no captures.
Normalization of generic parameters and ambiguous macro locations remains
open.

GCC 16 and Clang 22 run 256 pairs for each introducer. For a fixed
introducer, the [Lean certificate](../../../formal/lean/AbiLean/StructuredBindings.lean)
requires 16 pairs for the ordered client outputs and two for verdict,
finding kind and symbol. Every run checks 12 spelling controls. Edits that
change the capture mode itself are outside the certified projection.

```bash
python -m formal.experiments.structured_bindings lambda-values-full.json --cc g++-16 --pack-capture value-packs
python -m formal.experiments.structured_bindings lambda-values-ordered.json --cc clang++ --pack-capture value-packs --reduced
python -m formal.experiments.structured_bindings lambda-values-findings.json --cc clang++ --pack-capture value-packs --findings-only
```

### Indexed binding packs in default lambda captures

The C++26 `value-index` and `reference-index` cases evaluate
`pack...[index]` under `[=]` and `[&]`, respectively. Both branches
index two captured packs. Each branch independently selects index zero
or one in the longer pack. Four spellings cross pack renames with
`[[maybe_unused]]` on the binding declarations.

Clang places the unnamed field for an implicit capture at its use in
the body and the initializer at the capture default. abicheck uses
that location evidence to preserve binding identity through both
`sizeof...` and indexing. The run verifies `NO_CHANGE` for renames
and `inline_body_changed` on `fixture::compute` for a changed index.
An independent compiler control checks that a mutable by-value closure
can change its copy while a reference closure changes the binding.

GCC 16 and Clang 22 run all 256 ordered pairs per mode and both
[Lean schedules](../../../formal/lean/AbiLean/StructuredBindings.lean).
For one fixed capture mode, 16 pairs preserve the ordered client
outputs and two preserve the verdict, finding kind and symbol.
The mutation control and transitions between capture modes are outside
the schedule claim.

```bash
python -m formal.experiments.structured_bindings lambda-index-full.json --cc g++-16 --pack-capture value-index
python -m formal.experiments.structured_bindings lambda-index-ordered.json --cc clang++ --pack-capture value-index --reduced
python -m formal.experiments.structured_bindings lambda-index-findings.json --cc clang++ --pack-capture value-index --findings-only
```

### Binding pack init-captures

The C++26 `value-init` and `reference-init` modes create aliases with
`[...alias = pack]` and `[&...alias = pack]`. The two client branches
combine `sizeof...` and `pack...[0]` to choose independently between
aliases. Four spellings cross renames of the source packs and aliases.
In the unrenamed fixture each alias shadows the other source pack's name.

Clang JSON omits the alias name from the closure field. abicheck reads its
direct token in the header and uses the capture position and lexical scope
to associate it with the size or index operand. Local alias references
stay out of the source dependency graph. A rename yields `NO_CHANGE` on
live and stored comparisons. Selecting the other capture yields
`inline_body_changed` on `fixture::compute`.

GCC 16 and Clang 22 execute all 256 pairs for each fixed capture mode and
confirm with an independent control that writes affect the copy or original
binding according to the capture mode. The [Lean schedules](../../../formal/lean/AbiLean/StructuredBindings.lean)
need 16 pairs for ordered client outputs and two for the verdict, finding
kind and symbol. Each run also checks 12 spelling controls.

The checker resolves direct identifier initializers with matching source
tokens. Other initializer expressions, macro-generated aliases and
transitions between capture modes remain outside this experiment.

```bash
python -m formal.experiments.structured_bindings lambda-init-full.json --cc g++-16 --pack-capture value-init
python -m formal.experiments.structured_bindings lambda-init-ordered.json --cc clang++ --pack-capture value-init --reduced
python -m formal.experiments.structured_bindings lambda-init-findings.json --cc clang++ --pack-capture value-init --findings-only
```

### Class property sequences

N5050 allows one class property, `final`, and forbids repetitions. The
[Lean certificate](../../../formal/lean/AbiLean/ClassPropertySequences.lean)
proves that a valid class head has zero or one such properties. A Boolean
therefore determines its full property sequence.

The witness crosses finality for two independent classes with four header
spellings. One class is named `final` and the other has a base clause.
Each class can use a literal or macro-expanded specifier, and the alternate
header includes annotations containing the word `final`. GCC and Clang
compile the two derived clients independently and reject duplicate specifiers
in both a bare class head and one with a base clause. GCC ignores the Clang
annotation and confirms the inheritance behavior of the class property.

The Clang and CastXML header backends record the same finality bits. CastXML
now reads the terminal record attribute so a literal `final` in annotation
text preserves derivability. Adding the specifier reports `type_became_final`
and `API_BREAK`. Its removal reports `type_lost_final` and
`COMPATIBLE_WITH_RISK`. The ELF exports are identical in all releases.

The Lean schedule needs 16 of 256 ordered comparisons to preserve both
classes' old and new finality. The replay checks the exact verdict and
finding identities. The compact schedule still compiles all 16 releases,
checks 12 spelling controls and rejects the two malformed class heads.
This certificate covers derivability and finality findings in this fixture.

```bash
python -m formal.experiments.class_property_sequences class-properties-full.json --cc g++
python -m formal.experiments.class_property_sequences class-properties-compact.json --cc clang++ --backend clang --reduced
```

### Static assertion messages

The C++26 `static_assert-message` witness instantiates two independent
assertions with template-dependent conditions in frozen consumers. It crosses
each acceptance state with a plain literal, a raw literal, a constant-expression
object and a constexpr factory. GCC 14 and Clang 19 in strict C++26 mode check
the expected message on rejection and accept a stable sibling probe.
A separate declaration verifies rejection of a malformed message object.

abicheck strips the color and erase-line sequences from the compiler
diagnostic before selecting its source error. Comparing the saved matrices
reports `consumer_probe_rejected` and `API_BREAK` when an unchanged
consumer stops compiling. The ELF exports stay stable. Message-only edits
preserve the verdict and finding set. A saved colored source error is also
readable when the source headline was retained at capture time.

The [Lean two-bit certificate](../../../formal/lean/AbiLean/ModuleExports.lean)
requires 16 of 256 ordered comparisons to preserve the compiler acceptance
of the two probes on each side. Both schedules check all 16 releases
and 12 spelling controls. The source message text remains a separate
compiler observation checked for every release.

```bash
python -m formal.experiments.static_assert_messages assert-messages-full.json --cc g++
python -m formal.experiments.static_assert_messages assert-messages-compact.json --cc clang++ --reduced
```

### Deleted function bodies

The C++26 witness registers `deleted-function-body`, `plain-string-literal`
and `unevaluated-string`. Calls to one inline free function and one inline
member function vary independently. Deletions use a bare `= delete`, a
plain reason, a raw reason or a reason with a universal character name and
a simple escape. GCC 15 and Clang 19 in strict C++26 mode compile both
callers independently and check the reported reasons. Separate declaration
probes reject encoding prefixes, numeric escapes and conditional escapes
in these unevaluated strings.

The Clang header lane compares saved abicheck snapshots with the same ELF
exports. Removing callability emits `func_deleted` with `API_BREAK` when both
complete tables and the declarations establish the absence of an export.
Changing only the reason preserves the findings. A compiled client that
carries its old inline definitions still runs against the new library.
A second compiled client relies on a formerly exported inline definition
and fails to link after deletion. That comparison yields `BREAKING`.
CastXML may omit the deleted declaration and report an inline removal.

The [Lean two-bit certificate](../../../formal/lean/AbiLean/ModuleExports.lean)
requires 16 of 256 ordered comparisons for the two callabilities on each
side. Both schedules build all 16 releases and execute 12 spelling
controls. Diagnostic checks run outside the projection for every release.

```bash
python -m formal.experiments.deleted_function_bodies deleted-full.json --cc g++-15
python -m formal.experiments.deleted_function_bodies deleted-compact.json --cc clang++ --reduced
```

### Module line control

The C++26 `line-directive` and `line-directives` witness crosses the
independent exportability of two C-linkage functions with four preambles.
The variants use no directive, a numeric `#line`, a file remap followed by
a numeric directive, and a remap with line-local comments and a global
module fragment. Compiler assertions check the presumed line and file.
GCC and Clang compile the importers, check both functions through the
stable ELF exports, and agree on the reports from saved snapshots.

abicheck identifies the named module from the physical interface file.
It recognizes literal decimal line directives with optional file names
before the module and within its global fragment. Removing an export
reports `func_removed` and `API_BREAK`. Changing only the line-control
preamble preserves the direct import findings. Macro operands and spliced
directives remain outside this source recognizer. Re-export targets stay
unknown when Clang's remapped text coordinates cannot be matched to its
physical JSON locations.

The [Lean module export certificate](../../../formal/lean/AbiLean/ModuleExports.lean)
needs 16 of 256 ordered comparisons for the two observed import visibility
bits on each side. The compact replay still compiles all 16 releases and
checks 12 equivalent-preamble comparisons. That reduction preserves direct
import visibility, while the line and file assertions run for every release.

```bash
python -m formal.experiments.module_exports module-lines-full.json --std c++26 --line-directives
python -m formal.experiments.module_exports module-lines-compact.json --std c++26 --line-directives --reduced
```

### Embedded resources

The C++26 witness registers `embed-parameter`, `embed-parameter-seq`,
`embed-prefixed-parameter`, `embed-standard-parameter`,
`has-embed-expression`, `pp-balanced-token` and `pp-balanced-token-seq`.
Two independent resource edits change a byte after an embedded zero and
replace an empty resource with a one-byte resource. Direct and macro-expanded
resource names cross with plain and nested parameter tokens. The clients
check found, empty and missing resources and an unrecognized prefixed
parameter. They also verify all 11 initialized elements, including padding.
The library always exports the same `anchor`.

The Clang header backend evaluates small, list-initialized `constexpr unsigned
char` arrays on targets with eight-bit bytes. A byte edit in a resource produces
`constant_changed` and `API_BREAK`, including after reuse of the same header
path. Equal initialized bytes preserve the report. The producer supports up
to 64 elements and records a value only when every element is available.
The cache regression changes files already listed in Clang's dependency output.

The [Lean certificate](../../../formal/lean/AbiLean/EmbedResources.lean)
proves that 16 of 256 ordered comparisons are necessary and sufficient to
cover the ordered pairs of complete initialized byte vectors. Both schedules
build all 16 releases and check 12 equivalent-spelling controls. The receipt
uses the exact byte vectors exported from Lean and checks them with compiler
assertions before comparing saved abicheck snapshots.

GCC 15.3 runs with strict diagnostics and `gnu::offset`. Clang 19.1.7
recognizes `#embed` as an extension in C++26 mode and uses `clang::offset`.
The unprefixed `offset` alternative remains open. CastXML 0.8.0 with Clang
20.1.8 aborts while serializing an embed expression. Use the Clang backend
for this witness.

```bash
python -m formal.experiments.embed_resources embed-full.json --cc g++-15
python -m formal.experiments.embed_resources embed-compact.json --cc clang++ --reduced
```

### Named namespace declarations and exports

The `name-declaration` and `special-declaration` witness combines named
namespace definitions and export declarations. Two C-linkage functions in
separate namespaces vary their export status independently. Each export
can wrap the namespace definition or appear on the function declaration
inside it. One namespace is nested. Importers probe both qualified names
and link against the same ELF exports.

abicheck now follows the named namespace scopes when reading Clang's
direct import visibility evidence. Moving the export between the
namespace and the function preserves the findings. Dropping the export
produces `func_removed` and `API_BREAK`. An exported `using`
declaration inside a namespace leaves the direct visibility fact unknown
when the function has no explicit export of its own.

The module export Lean schedule needs 16 of 256 ordered comparisons for
the two observed import bits on each side. The compact replay still builds
all 16 releases and checks 12 controls. This projection covers direct
C-linkage names in the two generated namespaces. The C++23 inventory
records coverage by grammar head, with alternatives tracked separately.

```bash
python -m formal.experiments.module_exports namespaced-full.json --std c++23 --namespaced
python -m formal.experiments.module_exports namespaced-compact.json --std c++23 --namespaced --reduced
```

### Basic string characters and conditional escapes

The `basic-s-char`, `conditional-escape-sequence` and
`conditional-escape-sequence-char` witness independently edits a UTF-8
payload character and an implementation-defined escape. GCC and Clang in
GNU C++23 and GNU C++26 compile the array and verify all seven initialized
bytes, including the terminator and padding. The receipt also records
whether the same compiler accepts the escape with strict diagnostics.

Direct UTF-8 and universal character names are crossed with a direct
initializer and an initializer wrapped in braces and parentheses. abicheck
reads the cooked Clang string through those wrappers. An edit to the bytes
produces `constant_changed`. Wrapping or respelling the same payload
preserves the report.

The narrow string array Lean schedule needs 16 of 256 ordered pairs to
retain the exact byte arrays on each side. All 16 releases and 12 spelling
controls still run. The result applies to narrow UTF-8 strings and the
tested GNU meaning of `\e` and `\q`.

```bash
python -m formal.experiments.string_literal_arrays conditional-full.json --std c++23 --conditional-escapes
python -m formal.experiments.string_literal_arrays conditional-compact.json --std c++23 --conditional-escapes --reduced
```

### Unicode start and continuation characters

The `identifier-start` and `identifier-continue` witness uses `élan`
and `r·n` as two independent exported function names. Each spelling can
use UTF-8 source characters or a C++23 universal character name. The
compiler also accepts fixed-width equivalents and rejects the middle dot
at the start of an identifier. The provider and client compile in the
selected edition. abicheck infers the language from the ELF exports and
the header, reading the length prefix in UTF-8 bytes.

The two-bit Lean schedule needs 16 of 256 ordered pairs to preserve both
functions' return types on each side. The compact replay builds all 16
releases and checks 12 spelling controls. The proof covers the return
findings for these two symbols. C++26 mathematical identifier extensions
and characters outside the runtime's Unicode identifier data remain open.

```bash
python -m formal.experiments.keyword_identifiers unicode-full.json --std c++23 --unicode
python -m formal.experiments.keyword_identifiers unicode-compact.json --std c++23 --unicode --reduced
```

### Keywords and contextual API names

The `keyword` replay probes each [lex.key] table word and alternative
operator word as a free function name. GCC and Clang reject 92 reserved
spellings through C++23 and accept `final`, `override`, `module`,
`import`, `include` and `define` as names in that position. Module
keyword positions are tested by the module witnesses. The C++26 receipts
probe `contract_assert` separately and record compiler implementation gaps.

The checker fixture uses `final` and `include` as independent exported
names in a plain `.h`. A client observes each return type and calls both
functions through the same ELF symbols. abicheck infers C++ from those
exports and reports the exact `func_return_changed` findings. A separate
C fixture with an `override` function and a `#include` directive
keeps C mode even when an unrelated C++ object exports `include`.

The paired return types reuse the two-bit Lean schedule. It needs 16 of
256 ordered pairs to preserve both return types on each side. The compact
run builds all 16 releases and checks 12 header-spelling controls. The
projection covers these two return edits with fixed names and parameters.
The reservation probes run in both schedules.

```bash
python -m formal.experiments.keyword_identifiers keywords-full.json --std c++20
python -m formal.experiments.keyword_identifiers keywords-compact.json --std c++20 --reduced
```

### Complete module files with conditional private fragments

The `module-file` and `pp-private-module-fragment` witness takes a
selector from the global fragment and reads either a literal branch
include or a nested, macro-selected include in the private fragment.
Each selection form is built with and without line-local comments around
the global marker and literal selector include. The primary declaration
and the public function declaration stay ahead of the private fragment.

Clang checks the importer, the unchanged ELF export names, and a binary
client that observes the selected return value. abicheck compares saved
header snapshots. Changing the private value alone preserves the header
findings, while removing the export yields `API_BREAK`. A continued
comment that can hide a declaration leaves the module's identity unknown.

The shared Lean schedule requires four of 256 ordered comparisons for
importer visibility alone and 16 to retain both visibility and the
binary client's return value. The compact replay builds all 16 releases
and includes 12 spelling and four value controls. This covers named
primary interfaces on Clang in C++20, C++23 and C++26. Multiline
comments in the preamble, private inline functions and templates are
outside this witness.

```bash
python -m formal.experiments.global_module_fragment pp-private-full.json --std c++20 --private
python -m formal.experiments.global_module_fragment pp-private-compact.json --std c++20 --private --reduced
```

### Macro-expanded named imports

The `pp-import` witness independently toggles the re-export of two named
modules, using literal names, a whole-name macro, a final-component macro
and a nested alias. The compilers check both importers independently and
verify the ELF exports. abicheck joins the resolved targets from Clang's
text AST to the import locations in its JSON AST. A saved header comparison
reports the direct edge delta using the resolved name. A change to the
macro spelling alone preserves the edges.

The Lean module re-export schedule needs 16 of 256 ordered comparisons to
preserve the explicit re-export of the two dependencies on each side.
The compact replay compiles all 16 releases and checks 12 spelling controls.
The correspondence with importer visibility applies to these independent
direct paths. Header-unit imports, function-like import macros and alternate
or transitive visibility paths lie outside the projection.

```bash
python -m formal.experiments.module_reexports pp-import-full.json --std c++20 --pp-import
python -m formal.experiments.module_reexports pp-import-compact.json --std c++20 --pp-import --reduced
```

### Attributes on primary module declarations

The `module-declaration` and `pp-module` witness varies a bare
declaration, empty attributes, a scoped attribute and a macro name
expanded between literal attribute brackets. For each spelling, two
exports vary independently. GCC and Clang compile and run each visible
importer and check the ELF export names and the binary client. abicheck
retains Clang's direct export visibility and reports `API_BREAK` when
one of those exports disappears. A separate re-export regression checks
the exact saved findings for two named imports through an attributed
interface.

The Lean module export schedule needs 16 of 256 ordered pairs for the
two importer visibility bits on each side. The compact replay builds
all 16 releases and checks 12 controls in which only the attribute
spelling changes. This projection covers argument-free attributes in
literal brackets on a primary interface. Attribute arguments, macros
that expand to the brackets themselves and implementation units remain
outside this witness.

```bash
python -m formal.experiments.module_exports module-declaration-full.json --std c++20 --declaration-attributes
python -m formal.experiments.module_exports module-declaration-compact.json --std c++20 --declaration-attributes --reduced
```

### Definitions in private module fragments

The `private-module-fragment` witness moves each of two non-inline
C-linkage definitions independently across `module :private;`. An
equivalent declaration remains before the fragment. A separate edit
toggles each declaration's export. Clang builds and runs the importers
that can see the declarations and checks the ELF export names. The
regression relinks the same old client object against both new
libraries and runs the resulting executables.

The existing Lean module export schedule proves a minimum of 16 of 256
ordered pairs for the two importer visibility bits on each side. The
compact run builds all 16 releases and checks the 12 placement controls.
It preserves the direct export findings and confirms that moving a
definition alone leaves the public symbol count unchanged. The compiler
profile is Clang in C++20, C++23 and C++26. GCC 14 and 15 diagnose the
private fragment as unimplemented.

abicheck counts each public or exported symbol once while keeping the
separate declaration occurrences in the snapshot. Removing an export
still produces `API_BREAK` with the same ELF symbol. The witness covers
ordinary non-inline definitions with direct C linkage. Inline
definition requirements, templates, and private fragment preprocessor
alternatives remain open.

```bash
python -m formal.experiments.module_exports private-module-full.json --std c++20 --private-fragment
python -m formal.experiments.module_exports private-module-compact.json --std c++20 --private-fragment --reduced
```

### Global module fragments with literal includes

The `global-module-fragment` witness puts a literal include between
`module;` and the named primary module declaration. The included header
supplies the implementation's return value. GCC and Clang independently
check import visibility and run a binary client to distinguish 3 from 5
under a stable ELF export table. A successfully compiled importer also
runs and returns the binary client's value.

The two bits vary independently and have four whitespace spellings per
release. Of 256 ordered comparisons, Lean proves that four are necessary
and sufficient to preserve both releases' importer visibility. It proves
a minimum of 16 when the observation also retains both runtime values.
The reduced checker replay builds all 16 releases. It checks four
representatives, 12 spelling controls and four value-only edits.

abicheck retains the primary interface name after plain literal includes.
With a stable C linkage symbol, the removal of its export produces
`func_removed` and `API_BREAK` through saved Clang header snapshots.
The value-only control preserves the export finding set.

```bash
python -m formal.experiments.global_module_fragment global-module-full.json --std c++20 --cc g++
python -m formal.experiments.global_module_fragment global-module-compact.json --std c++20 --cc clang++ --reduced
```

### Conditional preprocessing in a global module fragment

The `pp-global-module-fragment` witness uses the same visibility and
runtime observations. A selector header switches between two headers
under identical compile flags. The four forms reverse branch polarity,
select the include path through a macro, and include a nested condition.
Both compilers execute each selected header's value and independently
probe importer visibility. The Lean schedule above applies to these
observations too. The full and reduced runs check them against the saved
checker findings.

The extractor recognizes a literal primary declaration following closed
conditional groups and simple include or macro directives. The compiler
AST supplies declaration visibility. Source remapping, continued
directives, and conditional module declarations remain outside this
evidence.

```bash
python -m formal.experiments.global_module_fragment pp-global-module-full.json --std c++20 --cc g++ --conditional
python -m formal.experiments.global_module_fragment pp-global-module-compact.json --std c++20 --cc clang++ --conditional --reduced
```

### Direct interface partition retargets

The `module-partition` witness varies the suffix of two interface partitions
independently. The primary interface directly exports both partitions. GCC
and Clang compile sibling module units that try each candidate name. They
also reject direct partition imports from an unrelated translation unit,
build and run a public importer through the primary interface, and confirm
the same ELF export names in every release. The ELF link uses a version
script to keep the per-partition initializers local. A saved-object control
links and runs the old public importer against the new library.

There are four observed name pairs and four whitespace spellings per
release. Lean proves that 16 of the 256 ordered scenarios are necessary
and sufficient to preserve both qualified partition names on each side.
The reduced run still compiles all 16 releases and checks 12 spelling
controls. The certificate covers the two name choices and the direct
edges they imply in this fixture.

Clang snapshots qualify a plain `export import :p;` with the primary
module name, for example `facade:api.core`. abicheck reports the exact
removed and added edges as source compatibility risks. Implementation
partitions, transitive reachability, and module preprocessor forms remain
open.

```bash
python -m formal.experiments.module_partitions module-partitions-full.json --std c++20 --cc g++
python -m formal.experiments.module_partitions module-partitions-compact.json --std c++20 --cc clang++ --reduced
```

### Direct named module re-exports

The `module-import-declaration` witness toggles `import` and `export import`
for two independent named modules, including a dotted name. Each facade form
links the same ELF exports. GCC and Clang separately try two frozen clients
that import the facade and call one of the dependency functions. Both build
and run every accepted client.

Each side has four visibility states and four whitespace spellings. The
full schedule compares 256 ordered pairs. Lean proves that 16 pairs are
necessary and sufficient to preserve the two compiler-probed bits on each
side. That observation also determines the two directed edge edits in this
fixture. The compact replay builds all 16 interface spellings, compares the
16 representatives and checks 12 spelling controls. A separate compiler
control retains visibility through a second module after losing a direct
edge. The certificate covers the two independent names in the fixture.

abicheck records plain direct named edges in explicitly selected primary
module interfaces with a simple module preamble. The Clang checker path
reports `module_reexport_removed` and `module_reexport_added` as source
compatibility risks. A direct edge alone leaves downstream lookup and
alternate routes unresolved. Missing or unsupported input records an
unavailable comparison for that module. Header units, imports with
attributes and preprocessor forms still need evidence.

```bash
python -m formal.experiments.module_reexports module-reexports-full.json --std c++20 --cc g++
python -m formal.experiments.module_reexports module-reexports-compact.json --std c++20 --cc clang++ --reduced
```

### Qualified module names and initializer dependencies

The `module-name` and `module-name-qualifier` witness varies the two
components of a dotted name and the need for dynamic initialization
independently. GCC and Clang compile an importer for the current name
and reject each of the other three names. The original importer object
always references the stable C-linkage function. It also references the
module initializer in releases with dynamic initialization.

Lean proves that **64 of 1024** ordered pairs are necessary and sufficient
to preserve the name and initializer dependency of each release. Both
schedules compile all 32 releases, compare 24 spelling controls, and
check all 64 ordered name-and-dependency combinations with the linker.
The original importer still links after a rename if its object only
references the C function. A reference to the old initializer causes a
link failure when that name disappears.

Clang snapshots retain the previous and new module names in a source
API finding for the function. They also report the changed ELF
initializer symbols independently. The checker keeps its existing ELF
removal grade without frozen-client evidence. Whitespace around the
qualifier dot preserves the stored name. The experiment uses direct
global C-linkage functions in primary interfaces on Linux ELF. General
module partitions and the CastXML path remain open.

```sh
python -m formal.experiments.module_names module-names-full.json --std c++20 --cc g++
python -m formal.experiments.module_names module-names-compact.json --std c++20 --cc clang++ --reduced
```

### Direct function exports of a named module

The `export-declaration` witness covers C++20, C++23 and C++26. It
varies the importer visibility of two C-linkage functions independently.
GCC and Clang build the interface and run each accepted importer against
the library. A separate client links and calls both functions without
importing the module. The two ELF symbols and the module initializer
stay fixed. Four forms exercise export blocks, linkage blocks, and
definitions in the interface or a separate translation unit.

Lean proves that **16 of 256** ordered pairs are necessary and sufficient
to preserve the two importer outcomes for each release. Both schedules
compile all 16 releases and compare 12 spelling controls. This preserves
which declaration each importer can use, including a simultaneous loss
of one declaration and gain of the other.

Clang header snapshots retain the module name and export state. With
both ELF symbols still present, losing an importable function produces
`func_removed` graded as `API_BREAK`. Binary-only comparison reports no
module finding and leaves compatibility unconfirmed for these stripped objects.
A saved operand without module evidence skips the import-visibility check.
This slice reads direct global C-linkage functions in a named primary
interface. Module partitions, indirect re-exports, other declaration kinds,
and CastXML remain open.

```sh
python -m formal.experiments.module_exports module-full.json --std c++20 --cc g++
python -m formal.experiments.module_exports module-compact.json --std c++20 --cc clang++ --reduced
```

### Direct jumps and terminal label sequences

The `label` and `label-seq` witness covers C++23 and C++26. It varies a
direct `goto` destination independently of the value returned by one
labeled statement. GCC and Clang compile and run the same client with
the conditional jump disabled and enabled. Each meaning has four
spellings covering renamed labels, aliases for one statement, and a
sequence of unused labels at the end of a compound statement. The ELF
export stays fixed.

Lean proves that **16 of 256** ordered pairs are necessary and sufficient
to preserve both client results for each release. Both schedules compile
all 16 releases and run 12 spelling controls. A separate control jumps
to the end of a nested block and compares a terminal label sequence with
and without an explicit null statement.

At source depth, Clang hashes the statement position identified by a
direct `goto`. Changes to that position or to the returned value report
`inline_body_changed`. The equivalent spellings above keep the body
fingerprint. Old and new fingerprint recipes use the existing source
coverage diagnostic when compared together. Indirect jumps, label
addresses, bodies outside the modeled compound form, and equivalence of
arbitrary control-flow graphs remain open.

```sh
python -m formal.experiments.labels labels-full.json --std c++23 --cc g++
python -m formal.experiments.labels labels-compact.json --std c++23 --cc clang++ --reduced
```

### Direct size-suffixed integer initializers

The `size-suffix` witness covers C++23 and C++26 on Linux x86-64. It
crosses `long` and `unsigned long` with exact values 17 and 18. Each
type and value has four spellings using decimal, hexadecimal, binary and
octal digits with lower- and upper-case suffixes. GCC and Clang check the
precise declared type and integer value. The ELF export stays fixed.

Lean proves that **16 of 256** ordered pairs are necessary and sufficient
to retain the two exact types and values. The schedule preserves type-only,
value-only and combined edits. Both schedules compile all 16 releases and
run 12 spelling controls. Separate controls exercise `-(1z)` and the
maximum unsigned 64-bit value with an explicit `uz` suffix, in both
comparison directions.

Clang and CastXML preserve evaluated integer values in saved snapshots.
An edit from `17uz` to `17z` keeps the type finding and no longer produces
an additional CastXML value finding. A snapshot without an evaluated value
still uses its captured spelling. The modeled domain covers direct
unconverted initializers. Wrapped unsigned negation and compound expressions
remain open. For the maximum-width hexadecimal literal with `z` alone,
GCC 14.2 observed `long` with value `-1`, and Clang 19.1 observed
`unsigned long` with value `18446744073709551615`. The common schedule
uses the explicit unsigned suffix at that boundary.

```sh
python -m formal.experiments.size_suffix size-full.json --std c++23 --cc g++
python -m formal.experiments.size_suffix size-compact.json --std c++23 --cc clang++ --reduced
```

### Preprocessing operators and conditional public names

This witness registers `preprocessing-operator` from C++20. It varies
the spelling of the directive introducer independently of the replacement
operators. GCC and Clang confirm that `#` and `%:` stringize the same
tokens and that `##` and `%:%:` produce the same declared name. The fixture
crosses a missing, written or pasted conditional declaration with an
independent ELF export. It checks lookup with and without the feature macro,
then links a frozen client and runs it when the symbol is available.

Lean proves that **36 of 576** ordered pairs are necessary and sufficient
to preserve activated declaration availability, target-name membership in
a complete raw index when known, and ELF export presence on each side.
Both schedules compile all 24 releases and the compact schedule checks
18 spelling-only comparisons. The certificate concerns the observed target
name and index availability. Macros that expose argument spelling or change
other declarations need their own witnesses.

For Clang and CastXML headers, a direct token-paste operator in either
spelling leaves the raw index unavailable. An ELF-only export change then
stays `UNKNOWN_UNRESOLVED` under `--contract public`, as it does when the
conditional name was written out in the header. A complete index that
omits the name supports `UNKNOWN_UNPROVEN`. A saved index produced by
the original scanner cannot support that last inference. The fixture
uses direct operator tokens and leaves operators split across physical
lines and more complex lexical contexts outside this observation.

```sh
python -m formal.experiments.preprocessing_operator pp-full.json --std c++20 --cc g++
python -m formal.experiments.preprocessing_operator pp-compact.json --std c++20 --cc clang++ --reduced
```

### Elaborated enum parameters at C exports

This witness registers `elaborated-enum-specifier` in C++20. C++23 and
C++26 use the same syntax through the registered `elaborated-type-specifier`.
The generator crosses two same-named enums in different namespaces with
by-value, pointer and lvalue-reference parameters. Each type has four
spellings using optional `enum` and `::`. GCC and Clang check the precise
function type and confirm that each release exports the same C symbol.

Lean proves that **36 of 576** ordered pairs are necessary and sufficient
to preserve both resolved enum identities and both parameter forms. Both
schedules compile all 24 spellings. The compact schedule adds 18
spelling-only comparisons and a separate name-lookup control in which an
ordinary declaration hides the enum unless the `enum` specifier is used.

Clang and CastXML header snapshots use paired resolution evidence to
distinguish `west::Code` from `east::Code` and treat `enum west::Code` and
`enum ::west::Code` as equivalent. The saved comparison also checks the
parameter type and pointer-depth findings independently. If either snapshot
lacks resolution evidence, the checker uses the captured parameter spelling.
The schedule covers the stated direct parameter forms. Arrays, nested
declarators, and lookup through templates remain open for this certificate.

```sh
python -m formal.experiments.elaborated_enum_parameters enum-full.json --std c++20 --cc g++
python -m formal.experiments.elaborated_enum_parameters enum-compact.json --std c++20 --cc clang++ --reduced
```

### Direct character initializers

The witness registers `c-char` from C++20. From C++23 it also registers
`basic-c-char`, `numeric-escape-sequence`, `simple-escape-sequence-char`,
`simple-hexadecimal-digit-sequence` and `simple-octal-digit-sequence`.
Ordinary characters, escapes, Unicode and integer spellings initialize
the same named `constexpr int`. GCC and Clang check the values
`-1`, `10`, `65` and `255` with signed plain `char`. The C++23 and
C++26 fixture also exercises delimited hexadecimal and octal escapes.

Lean proves that **16 of 256** ordered pairs are necessary and sufficient
to preserve the two promoted values. The compact replay also checks
12 spelling controls. Both schedules compile each of the 16 headers.

Clang and CastXML headers and Clang source replay use the exact value
in saved comparisons. For example `'\xff'` under `-fsigned-char` and
`-1` both initialize `-1`. The control under `-funsigned-char` observes
`255` from the same plain character spelling. Older snapshots without
structured evidence retain their captured spelling. Multicharacter
literals, conditional escapes, and compound initializers remain open.

```sh
python -m formal.experiments.character_literal_values character-full.json --std c++23 --cc g++
python -m formal.experiments.character_literal_values character-compact.json --std c++23 --cc clang++ --reduced
```

### Direct narrow string arrays

This witness registers `d-char`, `r-char` and `s-char` from C++20.
Two independent edits change the first byte and a byte after an
embedded zero. Each of the four byte arrays has four spellings using
ordinary literals, escapes with explicit padding, and two raw delimiters.
GCC and Clang independently check all five initialized bytes and the
declared extent.

Lean proves that **16 of 256** ordered pairs are necessary and sufficient
to preserve the two complete byte arrays. The compact replay also makes
12 spelling-only comparisons. Clang and CastXML header snapshots
preserve the exact bytes, and Clang source replay keeps equivalent
initializers unchanged at source depth. The saved CLI checks confirm
that `"a"` and `"a\0"` initialize identical `char[4]` arrays and that an edit
after the embedded zero still changes the value. A 17-byte control
preserves a high byte and the final padding.

This slice supports direct narrow string initializers of named
`constexpr char[N]` arrays with at most 1024 elements and a recognized
Clang byte representation. Wide strings, pointers, and larger arrays
remain open. Older snapshots keep their captured initializer spelling.

```sh
python -m formal.experiments.string_literal_arrays string-arrays-full.json --std c++23 --cc g++
python -m formal.experiments.string_literal_arrays string-arrays-compact.json --std c++23 --cc clang++ --reduced
```

### Built-in floating literals and suffixes

The witness registers `floating-point-literal` and `floating-point-suffix`
from C++20. It crosses `float` and `double` with exact and rounded input
values. C++23 and C++26 add `_Float16` with the `f16` and `F16` suffixes.
Each type and value has four spellings across decimal and hexadecimal
forms, using suffix case or alternate unsuffixed spellings. GCC and
Clang check each declaration's exact type and bits after value-preserving
promotion to binary64 on Linux x86-64.

Lean proves **16 of 256** ordered release pairs suffice in C++20
and **36 of 576** in C++23 and C++26. The minimum keeps one row per
ordered pair of observed types and exact promoted values. The reduced
schedule also compares 12 or 18 spelling controls, respectively. Each
compiler builds every spelling on both schedules.

Both header frontends retain the compiler-confirmed floating value in
saved snapshots. Abicheck reports the type transition in `0.5f → 0.5f16`
and reports both type and value changes in `0.1f → 0.1f16`. Equivalent
decimal and hexadecimal spellings yield `NO_CHANGE`. A signed-zero control
confirms that the check retains the sign bit even when numeric equality
holds. Alignment findings and object-byte comparisons have their own
evidence. The certificate covers these three types and the selected
finite values. Wider `long double`, other extended standard suffixes,
nonfinite values and compound initializers remain open.

```sh
python -m formal.experiments.builtin_floating_literal builtin-float-full.json --std c++23 --cc g++
python -m formal.experiments.builtin_floating_literal builtin-float-compact.json --std c++23 --cc clang++ --reduced
```

### Floating user-defined literals

The witness exercises `user-defined-floating-literal` in C++11 through C++17
and registers `user-defined-floating-point-literal` in C++20 through C++26.
It varies the floating argument and the chosen operator's multiplier
independently. Each of the four resulting integers has two spellings of
the input literal, using alternate decimal forms through C++14 and decimal
and hexadecimal forms from C++17.

The reference uses eight releases, 64 ordered pairs and four frozen
clients that require integer values of 2, 3, 4 or 6. Lean proves **44 of 256**
scenarios are necessary and sufficient to preserve the ordered integer
results and both acceptance outcomes. Each unchanged result pair requires
two clients. Each changed result pair requires three. Both schedules
compile all eight releases against all four clients with the selected
compiler. The reduced schedule compares 16 pairs of snapshots and checks
four spelling controls separately.

Abicheck obtains the integer from a Clang JSON AST probe compiled with
the same target and header flags, and carries it into saved evidence on
both header frontends. A multiplier edit with the same initializer text
reports `constant_changed` on `fixture::amount` with the two integer
values. When a snapshot lacks the evaluated integer, the comparison uses
its existing initializer evidence. This slice covers direct cooked
`long double` literal calls returning `int` to a named namespace-scope
`constexpr int`. Raw, templated and other return-type forms remain open.

```sh
python -m formal.experiments.floating_user_literal literal-full.json --std c++23 --cc g++
python -m formal.experiments.floating_user_literal literal-compact.json --std c++23 --cc clang++ --reduced
```

### Direct basic assembly in an inline function

The witness exercises `asm-definition` in C++11 through C++17 and
registers `asm-declaration` in C++20 through C++26. Each of six releases
contains one or two no-ops written as an ordinary, adjacent or raw string
literal. The reference matrix compares all **36** ordered release pairs.
Lean proves that **4** rows are necessary and sufficient to preserve the
ordered pair of emitted no-op counts, one row per ordered count pair.
The compact run also checks four same-count spelling controls.

GCC and Clang compile the client and GNU objdump confirms the exact x86-64
instruction bytes in its exported function after an optional compiler-emitted
`endbr64` entry marker. Separate Clang and CastXML
header comparisons return `NO_CHANGE`. With Clang source replay, the
normal saved-snapshot comparison reports `inline_body_changed` on
`fixture::produce` when the count changes in either direction.
Different supported spellings of the same payload preserve the finding
set. The extractor compares decoded direct basic strings when both sides
retain payload evidence. CastXML source replay, macro expansion, extended
assembly, other escape forms and general assembler equivalence remain open.

```sh
python -m formal.experiments.asm_declaration asm-full.json --std c++23 --cc g++
python -m formal.experiments.asm_declaration asm-compact.json --std c++23 --cc clang++ --reduced
```

### C++23 named universal character escapes

The witness registers `named-universal-character`, `n-char` and
`n-char-sequence` in C++23 and C++26. Its two independent edits
change a `char32_t` constant and a template-template default
target between Greek alpha and beta. Each edit has three spellings
that vary independently. They use a named escape, a numeric UCN or
the direct UTF-8 character.

Each of the four semantic combinations has one typed client that
asserts both the constant value and the selected template. The
reference has 36 headers, 1296 ordered header pairs and **5184**
logical scenarios. Lean proves **44** necessary and sufficient
for the ordered semantic combinations and the two acceptance
results. For each unchanged semantic pair two clients suffice.
For each changed pair three suffice, one that accepts each side
and one that rejects both.

Both schedules compile all 36 headers against all four clients.
The reduced schedule keeps 16 release pairs and additional
spelling-only comparisons. Clang 19.1.7 and GCC 14.2 compile these
witnesses in C++23 and C++26. The C++20 controls accept the numeric
form and reject the named escape under strict compilation.

For direct qualified template defaults, both header frontends
record the decoded name. The saved comparison reports
`template_param_default_changed` for the new target and
`constant_changed` for the independent character change.
Spelling changes preserve both observations. Macro-expanded
template defaults and Unicode names absent from Python's
character database remain unavailable to this source reader.

```sh
python -m abiforge.run.named_unicode named-unicode-full.json --std c++23
python -m abiforge.run.named_unicode named-unicode-compact.json --std c++23 --reduced
```

### Conditionally supported directive

The C++17 `conditionally-supported-directive` head has a GNU line-marker
witness on GCC and Clang. Both compilers accept `# 100 "published-a.hpp"`
in GNU mode and report it as an extension with `-pedantic-errors` in the
corresponding ISO mode. The standard `#line` spelling is accepted in both.
Extension acceptance and rejection are verified separately for each edition
from C++17 through C++26. See [N4659 cpp.pre](https://timsong-cpp.github.io/cppwp/n4659/cpp.pre).

The client reads public constants initialized from `__LINE__` and
`__FILE__`, and calls the stable ELF export. The full matrix changes the
line number and filename separately and together. Both header frontends
report `constant_changed` on exactly the affected names, with the old
and new values. When the new directive spells the same location using
`#line`, abicheck reports `NO_CHANGE`. Same-named constants in another
namespace remain fixed.

Lean proves that **16 of 64** ordered release pairs are necessary and
sufficient to preserve the two releases' observed line number and filename.
Each release has four reported locations and two spellings. The compact
schedule represents each ordered location pair with GNU markers. Strict
acceptance and the four cross-spelling checker controls are verified
outside the reduction. Other conditionally supported directives remain open.

```sh
python -m abiforge.run.line_markers line-full.json --std c++17
python -m abiforge.run.line_markers line-compact.json --std c++17 --reduced
```

### Conditional `explicit`

The C++20 `explicit-specifier` witness changes the condition on a
constructor and a conversion operator while ELF exports stay fixed.
GCC and Clang compile direct and implicit uses. Changing the result from
false to true rejects the implicit client and yields `ctor_explicit_added`
with `API_BREAK` on both header frontends. The reverse keeps the original
clients and reports `ctor_explicit_removed` as an overload-resolution risk.
Replacing a Boolean literal with a parenthesized negation that evaluates to
the same value yields `NO_CHANGE`.

Lean proves a minimum of **14 out of 64** scenarios for preserving the
declaration form, ordered condition values, and both releases' client
acceptance. Each of the two declaration forms needs seven observations.
Each ordered condition pair needs a direct client. The three pairs
containing a true condition also need the implicit client. The compact
schedule uses the negated spelling. AbiForge compares the exact findings
for all 16 ordered pairs of the four emitted header states in the full
replay, and checks equivalent spellings in both schedules.

Clang reads Boolean literals, parentheses and unary negation in the
declaration range. CastXML exposes evaluated constructor explicitness in
its XML. The converter fallback uses the same literal grammar at the
operator's source line and leaves unsupported or ambiguous declarations
unknown. A finding against an older CastXML conversion fact is kept at
risk because the old representation recorded keyword presence. Dependent
conditions, other constant expressions, and formula-producing macros in
the source-range fallback remain open.

```sh
python -m abiforge.run.conditional_explicit explicit-full.json --std c++20
python -m abiforge.run.conditional_explicit explicit-compact.json --std c++20 --reduced
```

### Aggregate designators

The C++20 witness varies the name and declaration order of two distinct
empty members marked `[[no_unique_address]]`. The compiler checks that all
field offsets, size, alignment, and the ELF export remain fixed. A client
that names both members in their old declaration order is rejected when
that order reverses. A client that names one unchanged member still
compiles. The strict compiler profiles use `-pedantic-errors` because
Clang otherwise accepts out-of-order designators as an extension.

Both header frontends attach compiler-confirmed declaration order for
public namespace-scope aggregates with named direct members. Abicheck
reports `aggregate_designator_order_changed` on a pure permutation with
confirmed equal layout. A renamed member uses `field_renamed`.
Stored snapshots without the optional order fact leave a reorder
unconfirmed. Bases, dependent aggregates, anonymous members and bit-fields
are outside this detector's initial scope.

Lean proves a minimum of **28 out of 48** logical scenarios for
preserving the ordered pair of release states and client acceptance.
Every release pair needs a successful client. The twelve nonidentity
pairs also need one rejected client. AbiForge checks all 16 release
pairs independently for exact checker findings. This covers
`designator` and `designated-initializer-list` from C++20 onward,
and the pure `designated-only-initializer-list` alternative in N5054.
Mixed positional and designated forms in that draft remain open.

```sh
python -m abiforge.run.aggregate_designators designators-full.json --std c++20
python -m abiforge.run.aggregate_designators designators-compact.json --std c++20 --reduced
```

### Defaulted three-way comparison

The C++20 witness exercises `compare-expression` and the `operator`
spelling `<=>`. Deleting a member's comparison makes the enclosing
defaulted comparison implicitly deleted. The declaration of the
enclosing operator and the ELF export set stay fixed. GCC and Clang
reject both `(a <=> b) < 0` and the rewritten `a < b`, and still
compile the client that only calls the stable export.

Lean proves a minimum of **7 of 48** logical scenarios for the ordered
pair of release states and the two client-acceptance outcomes. Each
pair needs one accepting client. The three pairs containing an
unavailable comparison need a second observation. Direct and
rewritten comparisons have identical acceptance in this model, and
the two spellings of the member's inline declaration preserve those
outcomes. The full checker replay checks all 16 ordered header pairs.

Both header frontends report `func_deleted` on the exact operators,
including through saved snapshots. CastXML restores the declarations
its XML omits from Clang's compiler-confirmed deletion markers and uses
`API_BREAK` when both observed ELF tables confirm there is no export.
This recovery covers public nonvirtual methods of named namespace-scope
classes and structs on the tested Itanium ABI. Comparisons against
older Clang snapshots qualify potential extractor drift.

A separate control removes only the enclosing operator declaration.
The compilers reject the same clients with a missing-operator diagnostic,
and both frontends report `inline_function_removed` only on that operator.
The saved-snapshot test also confirms that deletion of both formerly
exported operators produces a binary-breaking verdict.
The **7 of 48** bound covers acceptance in the two-state model, while
both controls check distinctions beyond that observation.
Other overload sets remain open.

```sh
python -m abiforge.run.three_way_comparison comparison-full.json --std c++20
python -m abiforge.run.three_way_comparison comparison-compact.json --std c++20 --reduced
```

### Defaulted equality and its interaction with ordering

An in-class defaulted `operator<=>` also declares a member `operator==`.
The two overloads can become deleted independently. The four availability
states toggle the subobject's ordering and equality separately. Each state
has two variants, with generated equality or a user-declared
`operator== = default`. GCC and Clang compile direct member calls and
rewritten expressions for both operations. All eight stripped releases
export only the stable anchor.

The certificate retains the ordered release pair, including both declaration
origins, the operation family and each client's acceptance on both releases.
Lean proves a minimum of **128 out of 256** logical scenarios. Direct calls
and the rewritten `<` or `!=` share acceptance within their family on this
fixture. Every release pair still needs one ordering observation and one
equality observation. Both schedules compile all client forms and check
all 64 release pairs with abicheck. For the generated-only subspace, the
original lower bound is **16 per family**, or **32 of 64**.

Clang retains the generated or user-defaulted declaration and its compiler
deletion state. CastXML retains the callable record and uses Clang's
deletion evidence to restore omitted records. Both report `func_deleted`
on the exact enclosing and subobject operators that became uncallable.
Switching between generated and user-defaulted equality with the same
callability preserves compatibility. A separate control removes only the
equality declaration while keeping a hand-written ordering member. It
gets a missing-operator compiler diagnostic and `inline_function_removed`
on the enclosing equality symbol. The saved-snapshot test checks the
binary-breaking verdict when both equality operators were previously exported.

This covers the existing `compare-expression` and `operator` heads in
C++20, C++23 and C++26. The result adds an interaction to the same
registered heads. The tested scope is public nonvirtual members of named
namespace-scope classes and structs on Linux x86-64. Dependent comparisons
and other overload sets remain open. Older Clang
snapshots that omitted the generated declaration need a fresh dump to
establish its callability. A cross-generation finding for a user-defaulted
equality is qualified when both snapshots confirm no export for that symbol.

```sh
python -m abiforge.run.comparison_families comparison-families-full.json --std c++20
python -m abiforge.run.comparison_families comparison-families-compact.json --std c++20 --reduced
```

### Defaulted hidden-friend equality and ADL

A hidden `friend operator==` is a namespace function that argument-dependent
lookup can find through its associated class. The fixture has callable,
implicitly deleted and absent declarations in a named namespace-scope class.
It places each declaration in a public or private section. The four clients
call the stable export, call `operator==` by ADL, use `a == b` or try
qualified namespace lookup. The compiler distinguishes success, selecting a
deleted function, an absent equality candidate and missing qualified lookup.

Lean proves a minimum of **26 out of 144** logical scenarios for the ordered
declaration states and those diagnostic classes. Keeping the stable client
and the qualified lookup failure takes two scenarios per pair. Eight pairs
need a third scenario to retain the ADL outcomes. Infix and direct ADL calls
agree for this fixture, and the public and private placements preserve the
observations. Both schedules compile all six headers and four client forms.
Abicheck compares 36 reference or nine representative release pairs and
checks both directions of the access-only edit separately.

Clang and CastXML report `func_deleted` on the exact hidden friend and retain
its owning class. Actual declaration removal reports `hidden_friend_removed`
and `inline_function_removed`. Dropping an already-deleted unexported
declaration emits neither loss finding. The saved-snapshot test keeps
`BREAKING` when the hidden friend really was exported.

The scoped certificate adds `equality-expression` in C++20, C++23 and C++26.
That head was already registered for builtin constant expressions.
The tested hidden-friend case is a directly declared, non-template equality
in a named namespace-scope record on Linux x86-64. Hidden ordering friends,
generated hidden equality and their interactions have a separate replay below.
Dependent overload sets remain open.

```sh
python -m abiforge.run.hidden_friend_equality hidden-friend-full.json --std c++20
python -m abiforge.run.hidden_friend_equality hidden-friend-compact.json --std c++20 --reduced
```

### Hidden ordering and generated hidden equality

A defaulted `friend operator<=>` generates a hidden `operator==` when the
class does not declare one. The fixture independently toggles the
subobject's ordering and equality and crosses each state with both ways
of declaring the enclosing equality. Direct ADL calls and rewritten
`<` and `!=` exercise the two families. The checker keeps the exact
namespace symbols and their associated class in both declaration origins.
If only one operation becomes uncallable, the other reports no deletion.

For this fixture the existing comparison-family theorem applies to the
same ordered release pair, declaration origins, operation family and client
acceptance. Lean proves **128 of 256** logical scenarios. GCC and Clang
confirm the proof's acceptance projection in C++20, C++23 and C++26.
Both schedules compare all 64 release pairs. An independent removal
control keeps a hand-written ordering operator while removing equality.
Saved snapshots also preserve the binary-breaking verdict when a
previously exported hidden equality or ordering symbol disappears.

This extends the verified `compare-expression`, `operator` and
`equality-expression` obligations for named namespace-scope records on
Linux x86-64. Dependent overload sets and interactions with ordinary
namespace declarations remain open.

```sh
python -m abiforge.run.comparison_families hidden-comparisons-full.json --std c++20 --hidden-friends
python -m abiforge.run.comparison_families hidden-comparisons-compact.json --std c++20 --hidden-friends --reduced
```

### C++23 static lambda call operators

For a public alias of a direct lambda expression, taking the address of
`operator()` yields a member function pointer or a function pointer
depending on whether the operator is static. CastXML's unnamed closure
type has the same spelling in both variants. Clang's compiler AST
records staticness on the operator itself. The checker takes this fact
from that node and attributes `typedef_base_changed` to the stable alias,
including after snapshot reload. A second namespace's same-named alias
stays fixed, and the binary exports only the stable anchor.

Lean proves a minimum of **10 of 48** logical scenarios preserving the
ordered pointer categories and the acceptance of frozen clients. For
each identity pair, one client succeeds and one fails. Each changing
pair needs three scenarios covering both rejection directions and the
client that succeeds on both releases. The static variants permute
`static constexpr` and `constexpr static`. The member variants use an
ordinary and a mutable lambda. GCC and Clang check the four headers
against every client, and abicheck compares 16 reference or four
representative pairs, with spelling controls checked separately.

An independent client calls `callback.operator()(1)` on a const
closure. It distinguishes the two nonstatic variants even though both
yield a member function pointer. That observation stays outside the
10-scenario reduction. Strict C++20 rejects the static lambda. This
adds `lambda-specifier` and `lambda-specifier-seq` in C++23 and C++26.
Generic lambdas and indirect closure aliases remain open. The next
replay covers a directly declared explicit object parameter.

```sh
python -m abiforge.run.lambda_static lambda-static-full.json --std c++23
python -m abiforge.run.lambda_static lambda-static-compact.json --std c++23 --reduced
```

### C++23 explicit-object lambda call operators

The three forms in this fixture are an implicit-object member, a static
operator, and a nonstatic operator with `this const Receiver&`. The last
two yield ordinary function pointers. Their tested signatures are
`int (*)(int)` and `int (*)(const Receiver&, int)`, respectively. The
member yields `int (Callback::*)(int) const`. An unchanged client can
call the stable anchor in every release. A separate namespace supplies
a same-named alias that remains unchanged.

Lean proves a minimum of **30 out of 144** logical scenarios for the
ordered forms and the old and new results of the four frozen clients.
Each of the three identity pairs needs one accepted and one rejected
client. Each of the six changing pairs needs both regression directions,
a client accepted by both and one rejected by both. The tested cv
spellings and static specifier permutations preserve these observations.
GCC and Clang verify every source variant in C++23 and C++26. Abicheck
compares 36 reference or nine representative pairs and checks the
spelling controls separately. Both compilers reject the explicit object
parameter in strict C++20 mode.

Both frontends attribute the declaration-form change to the public
alias through saved snapshots. The earlier staticness table still
provides evidence for ordinary and static operators. It leaves an
explicit-object operator unobserved. This extends existing
`lambda-declarator` and `parameter-declaration` obligations. The next
replay covers forwarding object templates. Other templates, receiver-type
changes within the same form, and indirect closure aliases remain open.

```sh
python -m abiforge.run.lambda_explicit_object explicit-object-full.json --std c++23
python -m abiforge.run.lambda_explicit_object explicit-object-compact.json --std c++23 --reduced
```

### C++23 forwarding explicit-object lambda templates

The fixture switches a named direct lambda alias between
`this const Receiver&` and a forwarding object parameter. The forwarding
form uses either `this auto&&` or `<class Self>(this Self&&, int)`. The
compiler clients take the address of the concrete operator and check the
exact `Receiver&` and `Receiver&&` function pointer specializations.
A fourth client calls the same stable export in every release.

Lean proves a minimum of **10 out of 64** logical scenarios for the ordered
forms and both release-acceptance results. Within this fixture, the lvalue
and rvalue specialization clients have the same acceptance pair, so one
represents both. The compiler still checks every client. Abicheck compares
16 reference or four representative release pairs and checks the spelling
controls separately. GCC and Clang confirm the projection in C++23 and
C++26. Strict C++20 rejects the forwarding declaration.

Both header frontends retain the compiler's primary call template and
attribute `typedef_base_changed` to the exact alias when the form changes.
Saved snapshots carry the form even when the header instantiates the
template. Plain and named template spellings have the same recorded form.
Clang's separate comparison of printed typedef spellings can still report
a generic typedef change for that edit.

An independent `this const auto&` control accepts the lvalue client and
rejects the rvalue client. The next replay covers that form and its
interactions with the concrete and forwarding forms.

```sh
python -m abiforge.run.lambda_deduced_object deduced-object-full.json --std c++23
python -m abiforge.run.lambda_deduced_object deduced-object-compact.json --std c++23 --reduced
```

### C++23 const lvalue explicit-object lambda templates

The fixture adds `this auto const&` and `<class Self>(this Self const&, int)`
to the concrete and forwarding forms above. With the explicit template
argument `Receiver`, the forwarding form yields a `Receiver&&` function
pointer and the const lvalue form yields a `const Receiver&` function
pointer. Clients using `Receiver&` or `const Receiver&` as the explicit
template argument compile against both templates.

Lean proves that **30 of 216** scenarios are necessary and sufficient
for the ordered receiver forms and the two compiler acceptance results.
Each of the three same-form release pairs has two distinct outcomes.
Each of the six changed-form pairs has four. The two shared lvalue
clients reproduce outcomes already represented for each pair. AbiForge
still compiles all six clients against both spellings of every form. The
full and compact schedules compare 36 and nine release pairs respectively,
and both check the spelling controls. GCC 14.2 and Clang 19.1.7 confirm full
and compact results in C++23 and C++26 using both header frontends.
Strict C++20 rejects the syntax.

Both frontends persist the newly observed form. The saved-snapshot CLI
reports the exact alias transition between each form, including after the
const lvalue template has been instantiated. A same-named template whose
object type is the unrelated identifier `constSelf` remains unclassified.
The certificate covers client acceptance, with each compiler separately
checking the exact pointer type required by each client. Mutable lvalue
and volatile lvalue receivers are covered by the expanded replay below.
Clang can still report a separate change in the printed typedef spelling
between equivalent declarations.

```sh
python -m abiforge.run.lambda_const_object const-object-full.json --std c++23
python -m abiforge.run.lambda_const_object const-object-compact.json --std c++23 --reduced
```

### C++23 lvalue qualifiers on explicit-object lambda templates

The expanded replay adds `this auto&`, `this volatile auto&` and
`this const volatile auto&` and their named template spellings. Combined
with the earlier concrete, forwarding and const lvalue forms, this gives
six forms and two spellings each. One frozen client calls the stable
export. Six clients each recognize a single form by the exact operator
pointer type. The four remaining clients use explicit lvalue reference
template arguments with every cv combination. Reference collapsing
makes each of those four clients compile against all five templates.

Lean proves **132 of 1584** logical scenarios are necessary and sufficient
to preserve the ordered forms and compiler acceptance against each
release. The six same-form pairs have two possible acceptance pairs each.
The 30 changed-form pairs have four each. The four clients with a
reference template argument can share an acceptance representative for
each ordered pair. AbiForge compiles all 11 clients against each of the
12 headers and checks the exact pointer types. It compares 144 reference
release pairs or 36 representative pairs, with additional spelling
controls in both modes.

GCC 14.2 and Clang 19.1.7 confirm full and compact results in C++23 and
C++26 with both header frontends. Saved snapshots retain qualifier
changes and the CLI reports them on the exact alias. The next replay
also covers by-value and cv-qualified rvalue receivers.

```sh
python -m abiforge.run.lambda_const_object lvalue-full.json --std c++23 --all-lvalue-qualifiers
python -m abiforge.run.lambda_const_object lvalue-compact.json --std c++23 --all-lvalue-qualifiers --reduced
```

### C++23 by-value and cv-qualified rvalue explicit-object lambda templates

The replay adds `this auto`, `this const auto&&`, `this volatile auto&&`
and `this const volatile auto&&` and their named template spellings.
Clients using the explicit template argument `Receiver` distinguish
each form by the exact operator pointer signature. Clients using
`Receiver&` or a cv-qualified lvalue reference as the template argument
still obtain the reference pointer parameter from all nine template forms.

Lean proves **380 of 6000** logical scenarios are necessary and
sufficient for ordered forms and frozen-client acceptance. Every
same-form pair has two distinct observations and every changed-form pair
has four. The shared Lean schedule establishes coverage and verifies
distinct observations within each ordered form pair. Different ordered
pairs are already distinguished by their keys. AbiForge checks all 15
clients on all 20 headers, including exact pointer types, and compares
400 full or 100 representative release pairs plus spelling controls.

GCC 14.2 and Clang 19.1.7 confirm the projection in C++23 and C++26
with both frontends. The saved-snapshot CLI reports exact alias transitions,
including for templates with an already-instantiated specialization.
The next replay covers top-level cv qualifiers on a by-value receiver.
The constraint replays below cover direct aliases with one or two
ordinary template type parameters, a type paired with an integer
template parameter, and unary logical constraints on trailing type and
integer packs.
Indirect aliases remain open.

```sh
python -m abiforge.run.lambda_const_object value-full.json --std c++23 --value-and-rvalue-forms
python -m abiforge.run.lambda_const_object value-compact.json --std c++23 --value-and-rvalue-forms --reduced
```

### C++23 top-level cv on by-value explicit-object lambda templates

The fixture varies the four cv combinations and two spellings of a
deduced value receiver. The client checks five exact operator pointer
types with a fixed `int` return type. It calls each specialization and
records the overload selected by the named `self` inside the body. With
the `Receiver` template argument, the result identifies the declaration's
cv qualifiers. With an explicit lvalue reference template argument,
the result identifies the qualifiers of that reference's referent.

Lean proves two minima over the same 64 ordered release pairs.

| Preserved observation | Minimum |
| --- | ---: |
| The five exact pointer types when the rest of the signature is fixed | 1 |
| The overload selected by the by-value `self` in both releases | 16 |

AbiForge compiles and runs the client against all eight headers in both
modes. It compares the 64 or 16 release pairs for the body schedule and
checks each declaration against a forwarding receiver. Abicheck persists
every top-level cv combination as the same by-value receiver category
and reports that category's transitions to and from forwarding.
The category records the receiver component of the signature. The
replay measures body overload selection with the compiler, and a separate
control shows that a cv-dependent return type can change the full
operator pointer type. Clang may still emit a generic finding for
different printed typedef spellings.

GCC 14.2 and Clang 19.1.7 confirm both projections in C++23 and C++26
with both header frontends.

```sh
python -m abiforge.run.lambda_value_cv value-cv-full.json --std c++23
python -m abiforge.run.lambda_value_cv value-cv-compact.json --std c++23 --reduced
```

### C++23 constraints on explicit-object lambda aliases

The fixture varies the requirements of one forwarding explicit-object
call template among no constraint, `HasA`, `HasB` and `HasA && HasB`.
Each form has two spellings. The constrained forms place the clause
before the parameter list or after it. Each frozen client presents a
receiver with neither fact, only A, only B or both and tests that the
operator's address has the exact pointer type.

Lean proves **39 of 256** logical scenarios are necessary and sufficient
for the ordered requirement sets and compiler acceptance on both
releases. Replacing `HasA` with `HasB` yields all four acceptance pairs.
Adding `HasB` to `HasA` yields three. AbiForge still compiles all four
clients against all eight headers. It compares 64 full or 16 representative
release pairs. Independent spelling controls also check a named
type-constraint and a constrained `auto` placeholder.

Abicheck records the primary template's associated constraints under the
qualified closure alias. Both frontends report tightening on the alias,
and report relaxation or an incomparable edit as a constraint change.
Equivalent clauses and an older snapshot without alias constraint evidence
produce no alias constraint finding. Independent aliases with identical
operator signatures remain distinct. CastXML reads these entries through
its existing Clang sidecar.

GCC 14.2 and Clang 19.1.7 confirm the projection for C++23 and C++26
with both frontends. The certificate covers the two independent named
requirements and the frozen receiver set. The next replay applies the
same schedule to a requirement on each of two different parameters.

```sh
python -m abiforge.run.lambda_constraints lambda-constraints-full.json --std c++23
python -m abiforge.run.lambda_constraints lambda-constraints-compact.json --std c++23 --reduced
```

### C++23 constraints on both receiver and ordinary argument

The two-parameter fixture applies the same concept `HasA` to either the
receiver, the ordinary argument, both or neither. Four clients supply a
qualifying type in the corresponding positions and check the exact
specialized operator pointer type. A release that constrains only the
receiver accepts a different pair of clients from a release that
constrains only the argument.

Lean's `role_acceptance` theorem connects the two positions to the
independent requirement bits in the existing certificate. The resulting
minimum stays **39 of 256** for ordered requirement positions and
compiler acceptance. Both full and compact runs compile all clients
with both declaration spellings. Additional controls compile constrained
named parameters and constrained `auto` in each position and in both.

Abicheck keeps the concept's argument position in the stored atom. Adding
the other requirement is a tightening. Moving the existing requirement
from one position to the other reports a constraint change on the exact
alias. Both frontends report the same constraints for equivalent
spellings and preserve the two atoms when both positions are constrained.
GCC 14.2 and Clang 19.1.7 verify these observations in C++23 and C++26.
The next replay covers a type and an integer template parameter.
Pack constraints, dependent overload sets and indirect aliases remain open.

```sh
python -m abiforge.run.lambda_constraints lambda-two-parameters-full.json --std c++23 --two-parameters
python -m abiforge.run.lambda_constraints lambda-two-parameters-compact.json --std c++23 --two-parameters --reduced
```

### C++23 constraints on a type and an integer template parameter

The mixed fixture independently requires `HasA<Self>` on the explicit
object type and `Enabled<N>` on the integer template argument. Each
frozen client supplies one of the four combinations of a qualifying
or unqualified receiver and `N = 0` or `N = 1`. Each accepted client
checks the exact specialized operator pointer type.

Lean's `mixed_acceptance` theorem connects the integer argument's two
tested values to the shared requirement schedule. The minimum remains
**39 of 256** for ordered sets of requirements and compiler acceptance.
Both schedules compile all four clients against both spellings of all
four releases. A named constrained template parameter is checked
separately with and without the integer requirement.

Both frontends persist the associated constraints under the exact
alias. Renaming the integer parameter or moving its requires-clause
between the tested spellings preserves the recorded constraint.
Independent literal controls switch between `Enabled<N, 0>` and
`Enabled<N, 1>` in both directions. They accept complementary clients,
and abicheck reports a constraint change. The defaulted spelling
`Enabled<N>` matches `Enabled<N, 1>` in both the compiler observations
and the stored constraint. The literal controls are outside the
minimum schedule.

GCC 14.2 and Clang 19.1.7 verify full and compact runs for C++23 and
C++26 with both frontends. Other integer predicates and values,
template-template parameters and indirect aliases remain open.

```sh
python -m abiforge.run.lambda_constraints lambda-mixed-full.json --std c++23 --mixed-parameters
python -m abiforge.run.lambda_constraints lambda-mixed-compact.json --std c++23 --mixed-parameters --reduced
```

### C++23 unary logical constraints on a type pack

The fixture compares no constraint, `(HasA<Args> && ...)`,
`(HasA<Args> || ...)` and their conjunction. Eight clients exercise
the empty pack and packs with only marked, only unmarked or mixed
elements. Each accepted client checks the exact operator pointer type.
The empty pack satisfies the conjunction over all elements and fails
the disjunction over at least one. A mixed pack does the reverse.

Lean proves the two Boolean folds depend only on whether all or any
elements satisfy the predicate. Their four observations all have a
representative, including the empty pack. For the eight frozen packs
and two declaration spellings, **39 of 512** logical scenarios are
necessary and sufficient for the ordered constraints and per-release
client acceptance. AbiForge compiles all eight clients against eight
headers and compares 64 full or 16 representative release pairs.

Abicheck recovers the fold operator from the source range when Clang's
JSON omits it, then stores independent atoms for conjunction and
disjunction under the exact alias. The named constrained type pack
matches the explicit conjunction. Left and right unary spellings of
the tested concept fold preserve their atom. Macro-spelled operators
and binary folds with unsupported initializer expressions lack a
confirmed atom. These controls are verified separately.

GCC 14.2 and Clang 19.1.7 confirm both schedules in C++23 and C++26
with both frontends. The following replay covers integer packs.
Other lambda fold operands and operators remain open.

```sh
python -m abiforge.run.lambda_pack_constraints lambda-pack-full.json --std c++23
python -m abiforge.run.lambda_pack_constraints lambda-pack-compact.json --std c++23 --reduced
```

### C++23 unary logical constraints on an integer pack

The fixture applies `Enabled<Values>` to an `int...` pack and varies
whether all, any, both or neither of the folds are required. Each
client takes the address of the exact specialization with a pack
containing only zeroes, only ones, a mix or no elements. Lean's
`value_pack_acceptance` theorem maps integer equality to the Boolean
fold model. The required minimum remains **39 of 512** logical scenarios
for the ordered constraints and client acceptance on the two releases.

A separate schedule holds the operator fixed and replaces the comparison
target between zero and one. Lean proves **4 of 8** clients are necessary
and sufficient for each operator and direction. The empty pack, a
zero-only pack, a one-only pack and a mixed pack distinguish the four
acceptance pairs. Both schedules compile every client, including packs
with repeated elements and both orders of the mixed pair.

Clang and CastXML preserve the operator, resolved concept name and
literal argument in the recorded constraint atom. The saved comparison
reports changing either the operator or literal on the exact lambda alias.
`Enabled<Values>` and `Enabled<Values, 1>` retain the same atom and
compiler observations. An unresolved concept identity is treated as
unavailable constraint evidence. GCC 14.2 and Clang 19.1.7 verify both
schedules in C++23 and C++26 with both frontends.

The compiler witness covers equality to zero or one. Other value
predicates, template-template packs and macro operators remain open.

```sh
python -m abiforge.run.lambda_pack_constraints lambda-value-pack-full.json --std c++23 --value-pack
python -m abiforge.run.lambda_pack_constraints lambda-value-pack-compact.json --std c++23 --value-pack --reduced
```

### C++23 binary logical folds with a Boolean initializer

The fixture combines `&&` or `||` with a `bool` template initializer
`Seed` or `!Seed`. Each client supplies one of eight type packs and
a Boolean seed, then checks the exact pointer type of its specialization.
The two declaration spellings put the same binary fold in a leading
or trailing requires-clause.

Lean proves **48 of 1024** logical scenarios are necessary and
sufficient for the ordered fold forms and the two client acceptance
results. The compiler checks all 16 clients against all eight headers.
AbiForge compares 64 full or 16 representative release pairs.
For lists of Booleans, Lean also proves the left and right conjunctions
have the same truth result and the left and right disjunctions have
the same truth result.

Abicheck stores the binary operator, initializer and operand order.
The saved comparison detects changes to any of those components on
the exact alias. Independent controls change a literal `true` to
`false` and back, and compile unary and binary forms with a neutral
initializer. An independent receiver alternative keeps the absorbing
false conjunction satisfiable. The compiler controls verify acceptance
for that receiver and for the frozen pack clients. The checker retains
distinct binary and unary atoms, including when their acceptance
results agree.

GCC 14.2 and Clang 19.1.7 confirm both schedules in C++23 and C++26
with both frontends. More complex initializers and macro operators
remain open.

```sh
python -m abiforge.run.lambda_binary_pack lambda-binary-pack-full.json --std c++23
python -m abiforge.run.lambda_binary_pack lambda-binary-pack-compact.json --std c++23 --reduced
```

### C++23 single edits to binary logical folds over integer packs

The reference combines `&&` or `||`, `Seed` or `!Seed`, and
`Enabled<Values, 0>` or `Enabled<Values, 1>`. It admits identity
and changing one component at a time. Each of the eight forms has
a leading requires-clause and a trailing version with extra parentheses
around the Boolean initializer. The 16 clients combine eight integer
packs over zero and one with each seed value.

For each directed old/new form pair, Lean proves the minimum client
count needed to retain all possible pairs of acceptance results.

| Edit | Directed form pairs | Minimum per pair | Total |
| --- | ---: | ---: | ---: |
| Same form | 8 | 2 | 16 |
| `&&` ↔ `||` | 8 | 3 | 24 |
| `Seed` ↔ `!Seed` | 8 | 3 | 24 |
| Literal `0` ↔ `1` | 8 | 4 | 32 |
| All admitted pairs | 32 | | **96** |

The full schedule has 2048 rows. Both schedules compile all 16
header spellings against all 16 clients and verify the callable's
exact pointer type. AbiForge compares 128 full or 32 representative
release pairs, with separate clause spelling controls. Abicheck preserves
the constraint across the equivalent spellings and attributes each
single-component change to the exact alias. The saved comparison covers
the literal edit in both directions and keeps a sibling with the same
signature as a control.

The Lean certificate preserves the ordered forms and whether each client
accepts the old and new declarations. The next replay extends this
observation to simultaneous edits and arbitrary integer packs.

```sh
python -m abiforge.run.lambda_binary_pack lambda-binary-value-pack-full.json --std c++23 --value-pack
python -m abiforge.run.lambda_binary_pack lambda-binary-value-pack-compact.json --std c++23 --value-pack --reduced
```

### C++23 simultaneous edits to binary logical folds over integer packs

With the same eight forms, Lean proves that an integer pack's acceptance
depends only on which of three classes occur: zero, one and other
integers. This applies to any pack length and either initial seed value.
The reference compiles one pack for each subset of classes with each
seed, including the empty pack. It uses `2` to represent the third
class. Separate compiler controls exercise a negative integer, repeats
and reordering.

The ordered pairs of 16 header spellings and the 16 representative
clients give 4096 reference rows. The following minima apply to each
fixed directed form pair. Each row in the table describes eight pairs.

| Components changed | Minimum per directed pair | Total |
| --- | ---: | ---: |
| None | 2 | 16 |
| Literal | 4 | 32 |
| Seed polarity | 3 | 24 |
| Operator | 3 | 24 |
| Literal and seed polarity | 3 | 24 |
| Literal and operator | 3 | 24 |
| Seed polarity and operator | 4 | 32 |
| Literal, seed polarity and operator | 3 | 24 |
| All pairs | | **200** |

The certificate covers the ordered forms and both acceptance outcomes.
Clients drawn only from zero and one cover 192 of the 200 outcomes.
In each of the eight pairs that change all three components, an integer
outside zero and one is necessary to observe rejection on both releases.
For example, with `Seed = true` and pack `[2]`, both
`(Enabled<Values, 0> && ... && Seed)` and
`(Enabled<Values, 1> || ... || !Seed)` reject.

AbiForge checks the Lean-exported acceptance results against GCC 14.2
and Clang 19.1.7 in C++23 and C++26. The full and compact schedules
compare 256 and 64 release pairs, respectively, on Clang and CastXML.
The saved snapshot comparison verifies exact alias attribution for the
three-component edit in both directions. The certificate covers equality
with the two fixed literals. Other predicates, arbitrary initializer
expressions and constraint subsumption are open.

```sh
python -m abiforge.run.lambda_binary_pack lambda-binary-value-edits-full.json --std c++23 --all-edits
python -m abiforge.run.lambda_binary_pack lambda-binary-value-edits-compact.json --std c++23 --all-edits --reduced
```

### C++23 plain and negated Boolean literal initializers

AbiForge crosses `&&` and `||` with `false`, `true`, `!false` and
`!true`. Each form has a leading requires-clause and a trailing
spelling with parentheses around the literal. The clients use eight
type packs and two receiver types. One receiver satisfies an
independent alternative so even a conjunction with a false
initializer can have valid specializations.

Lean proves that the receiver alternative and the pack's `all` and
`any` results determine acceptance at any pack length. The exact
minimum is **156 of 4096** rows for the ordered forms and the before
and after acceptance results.

| Minimum per directed form pair | Directed pairs |
| ---: | ---: |
| 1 | 4 |
| 2 | 36 |
| 3 | 16 |
| 4 | 8 |

For example, both `|| true` and `|| !false` accept every modeled
client, so one client covers their directed comparison. Changing
`&& false` to `&& true` requires three clients. Comparing
`&& true` with `|| false` requires four.

Lean proves that negating the opposite literal preserves acceptance
for every pack and receiver in this model. Abicheck keeps the authored
literal and its unary operator in the constraint fingerprint. Thus
`false` and `!true` have the same acceptance and distinct constraint
atoms. The saved comparison attributes this difference to the alias
and verifies that equivalent parenthesized spellings keep the same
atom. GCC 14.2 and Clang 19.1.7 check the exported acceptance results in
C++23 and C++26. Both schedules compile all 256 header and client
combinations. The full schedule compares 256 release pairs, and the
compact schedule compares 64, with both header frontends. Longer initializer
expressions, macro operators and overload ordering have separate open
coverage obligations.

```sh
python -m abiforge.run.lambda_binary_pack lambda-binary-literal-seeds-full.json --std c++23 --literal-seeds
python -m abiforge.run.lambda_binary_pack lambda-binary-literal-seeds-compact.json --std c++23 --literal-seeds --reduced
```

### How many scenarios a rule needs

Each certificate names the observations it preserves and proves a lower
bound on the required number of rows. When a row has one observation
key, a minimum schedule needs one representative per key. For keys that
retain the exact release pair, count its distinct outcomes. For a row
that covers several obligations, such as a compile outcome and a directed
regression, the proof uses the joint obligations. Compiler and checker
replays verify the selected observations on the stated toolchain profiles.

The shared two-state models supply explicit contracts for 51 rules. The four C++14
rules cover binary digits, binary literals and both capture forms.
The C++17 fixtures also cover folds, initializer scope, lookup, type
specifiers, floating literals and preprocessing. The renamed
`hexadecimal-floating-point-literal` production has a separate C++20 witness. Seventeen C++20
rules cover forms of `requires`, concepts, constrained placeholders and
template constraints. Three more witnesses exercise macro-expanded header names,
attribute queries and `__VA_OPT__`.

The 43 exact fixtures each define two concrete header states and two
unchanged clients. GCC and Clang check that each client accepts exactly its
matching state. The five monotone fixtures each have a common client accepted
by both states and a stricter client accepted only by the permissive state.
The three preserving fixtures check equivalent attribute
namespace spellings, hexadecimal-prefix case and template-template
parameter keywords. Lean proves the following minima within those models.

| Observation | Minimum per rule |
| --- | ---: |
| Preservation for one fixed client that accepts both states | 1 |
| Valid-client preservation and one regression direction in a monotone rule | 2 |
| Valid-client preservation and both regression directions in an exact rule | 3 |
| Pairwise coverage of releases and clients, all acceptance transitions, and each directed regression, for either rule | 5 |

The two- and three-row theorems in `AbiLean/ClientTypeMatrix.lean` preserve
the stated valid-client events. The five-row theorem preserves the full
pairwise projection and exhaustively rules out a smaller schedule. With
each rule run at its introduction edition, the detailed schedule reduces
396 logical comparisons to 243. The C++20, C++23 and C++26 schedules each reduce
380 to 233. The checked-in Lean export supplies the acceptance expectations.
Both schedules still compile each used header/client combination per
compiler. The reduction counts logical comparisons and checker observations.

```sh
python -m formal.experiments.modern_client_matrix full.json
python -m formal.experiments.modern_client_matrix compact.json --reduced
python -m formal.experiments.modern_client_matrix audit.json --audit-schedules full.json compact.json
```

Use the same `--std` on all three invocations to select one edition. Use the
same `--cc` and `--backend` when generating both schedules. The audit checks
the expected reference and compact row sets and compares retained observations.
It records the verified and reduced heads for that replay alongside the
registration inventory.

The replay asks the checker to attribute each valid-to-rejected client
with both compilers. It also records the static header verdict. Changes to
binary enumerators already produce `enum_member_value_changed`. For the
two lambda-capture fixtures, the static header verdict is `NO_CHANGE`
on the measured CastXML lane. The paired client probe produces
`consumer_probe_rejected` and `API_BREAK` in both directions.
The three named equivalence fixtures require `NO_CHANGE` from both frontends.
Clang and the CastXML Clang join report `concept_tightened` for the constrained
alias and variable templates and `concept_constraint_changed` for the reverse
edits. A concept-name replacement reports `concept_removed` for the old
public name. The finding remains distinct from any change to a surviving
template's constraint. The CastXML join collects an empty concept table
after a successful explicit C++20 or newer parse, including when the only
concept was removed. An unavailable concept table is inconclusive.

The certificate covers these two-state fixtures. Additional alternatives,
parameters, expression environments, module graphs, runtime behavior and
ABI targets each need a corresponding observation and a new proof or a
reference replay. The open registration inventory includes modules, newer
literal forms and preprocessing.

### Constraint subsumption and overload selection

The separate overload replay fixes the baseline and varies the preferred
overload's constraints over two edits and an identity control. A replacement
concept with the same truth value can make the call ambiguous, because its
atomic constraint has a different identity. Raising the size threshold can
instead make a still-valid call select the ordinary overload. GCC and Clang
observe the selected declaration through its return type and distinguish an
ambiguous call from a call with no viable overload. A paired abicheck probe
checks the old return-type contract even when an untyped call still compiles.

Lean proves that 10 of the 12 scenarios are necessary and sufficient to
observe each edit's old and new resolution outcomes. The count omits one
duplicate preferred-overload outcome and one duplicate ambiguity. Argument
size coverage per edit, other overload sets and changes that preserve the
return type are separate observations.

```sh
python -m formal.experiments.constraint_overload overload-full.json
python -m formal.experiments.constraint_overload overload-compact.json --reduced
```

### C++26 fold-expanded constraint subsumption

This overload set fixes the short-returning candidate to a conjunction
over a base concept. The long-returning candidate varies two components
independently. Its fold uses conjunction or disjunction, and its concept
either includes the same base atom or an independently declared atom
with identical satisfaction. The preferred clause has equivalent leading
and trailing spellings with different template parameter names.

The C++26 ordering selects the `long` overload when conjunctions share
the base atom and both candidates are viable. With a different atom or
operator, both viable candidates make the call ambiguous. Clang 19.1.7
replays that ordering in C++26. GCC 14.2 and Clang 19.1.7 replay the
earlier rule under C++20 and C++23. The GCC 14.2 C++26 profile is an
explicit control for the earlier behavior.

Lean proves that three presence bits determine the result for a pack of
any length. They record whether a pack contains a type satisfying both
concepts, only the base concept, or neither concept. The exact minimum
per ordering profile is **76 of 512** rows for the ordered forms and
the two resolution results. Each result distinguishes the selected
return type, ambiguity and the absence of a viable candidate.

| Old and new preferred fold operators | Minimum per directed pair |
| --- | ---: |
| Both `&&` | 3 |
| Both `\|\|` | 4 |
| One `&&` and one `\|\|` | 6 |

AbiForge compiles typed consumers for both return types and checks the
failure diagnostics directly. Abicheck attributes the header constraint
edit to the long-returning overload. It also attributes loss of a
previously compiling client through `consumer_probe_rejected`, including
when the untyped call still resolves to the other overload. The operator
comes from the source span around Clang's concept operand. Older
snapshots still compare on the recorded atom when they lack operator
evidence. Both header frontends check the exact finding on saved
snapshots. The fixture fixes the fallback operator to `&&`. Other
fallback clauses, macro operators and ambiguous
snapshot identities for overloads with the same return type remain open.

```sh
python -m formal.experiments.fold_expanded_subsumption fold-full.json --cc clang++ --std c++26
python -m formal.experiments.fold_expanded_subsumption fold-compact.json --cc clang++ --std c++26 --reduced
python -m formal.experiments.fold_expanded_subsumption fold-legacy.json --cc g++ --std c++26 --legacy-ordering
```

### Compound operands in fold-expanded overload ordering

The compound fixture keeps the short-returning base conjunction and
crosses three components of the long-returning candidate. The outer
fold and the inner Boolean comparison can each use conjunction or
disjunction. The inner expression can refer to the same base atom or
to an independently declared atom with the same type satisfaction.

With the shared base atom and an outer conjunction, Clang's C++26
ordering selects `long` for the inner conjunction and `short` for
the inner disjunction when both candidates are viable. The selected
overload changes even though both calls compile.
The typed consumer probe observes this as loss of the original
return type. Replacing the shared base atom with its independent
counterpart can instead make the call ambiguous.

The Lean certificate covers the same three type classes and both
ordering profiles. For the eight forms, **276 of 2048** scenarios are
necessary and sufficient per profile for the ordered forms and both
overload-resolution results. Four directed pairs need two clients,
12 need three, 24 need four, eight need five and 16 need six.

Both header frontends record the inner Boolean operators from the AST
and recover the outer operator from source spans. The saved comparison
checks distinct atoms for all eight forms, equivalent requires-clause
placement, exact attribution and legacy snapshots that lack the outer
operator. The example uses resolved concept leaves joined by logical
operators. Other expression leaves and outer operators expanded by
macros need separate evidence.

```sh
python -m formal.experiments.fold_expanded_subsumption compound-full.json --cc clang++ --std c++26 --compound-operands
python -m formal.experiments.fold_expanded_subsumption compound-compact.json --cc clang++ --std c++26 --compound-operands --reduced
```

### Disjunctive base folds and alternative operator tokens

The disjunctive base needs at least one element that satisfies the base
concept. With a matching preferred disjunction and the shared base
atom, Clang C++26 selects `long` for the stricter inner conjunction and
`short` for the broader inner disjunction. Under the earlier ordering,
two viable candidates remain ambiguous in those cases.

Lean proves **68 of 512** scenarios for named operands and **268 of
2048** for compound operands, per ordering profile. For named
operands with a disjunctive base, two preferred disjunctions need
three clients, two conjunctions need four, and changing the operator
needs five. For compound operands, the 64 directed pairs need two,
three, four, five or six clients in 4, 12, 24, 16 and 8 cases,
respectively. The observations are the ordered forms and both
overload-resolution results.

The reference compiles symbolic and word operator spellings. Abicheck
recognizes `and` and `or` as whole tokens and normalizes them to `&&`
and `||`. The first witness for the `operator-or-punctuator` head
covers these two alternatives in C++20, C++23 and C++26. A saved
lambda comparison also checks a binary fold that mixes word and
symbol spellings. Other alternative tokens and outer operators
produced by macros have separate coverage obligations.

```sh
python -m formal.experiments.fold_expanded_subsumption base-or-named.json --cc clang++ --std c++26 --base-disjunction --reduced
python -m formal.experiments.fold_expanded_subsumption base-or-compound.json --cc clang++ --std c++26 --base-disjunction --compound-operands
```

### Inline coroutine bodies

AbiForge registers separate edits for `co_await`, `co_yield` and `co_return`
from C++20 through C++26. Each changes an expression in a public inline coroutine.
The fixture ABI has no dynamic exports, and both header frontends report
`NO_CHANGE`. Clang source replay reads the authored coroutine body and
reports `inline_body_changed` for `fixture::produce` in both directions.
For each rule, a renamed local keeps the L4 body fingerprint and runtime
values. The receipt records any separate declaration rename from the source graph.

The reference runs three input values across four ordered release pairs per
rule. GCC and Clang independently compile and run each client. Lean proves a
minimum of six scenarios per rule to retain every reachable result-equality
outcome for each ordered pair. The compact schedule retains one input for
each identity pair and two for each changing pair. Across the three rules,
36 logical comparisons reduce to 18, with the rename controls run separately.
The proof concerns equality of the old and new results on the named inputs.
Each retained numeric result is checked by execution. Asynchronous suspension,
frame lifetime changes and other awaiters require separate witnesses.

```sh
python -m formal.experiments.coroutine_bodies coroutine-full.json --std c++23
python -m formal.experiments.coroutine_bodies coroutine-compact.json --std c++23 --reduced
```

### Ordered preprocessor branches

The C++20 fixture changes an `#elif defined` test to `#elif !defined`. The
C++23 fixture makes the same edit with `#elifdef` and `#elifndef`. The two
selectors are independently set and cleared. Both compilers confirm the
selected arm and execute the ordinary paired-probe comparison with the same
frozen source contract. The first arm takes precedence over the alternate
test, so either setting of the alternate selector gives the same observation
when the first arm wins.

Lean proves that three scenarios per ordered release pair are necessary and
sufficient to retain each reachable old/new arm pair. Across the four release
pairs, 16 comparisons reduce to 12. The reference also checks the graph
conditions against declarations from a real Clang AST. Each condition on a
later arm includes the failed tests of the preceding arms. Both selector nodes
are supplied to this graph check. The production graph attaches edges to
existing nodes. A `dump --depth source` regression also checks both guard
polarities in a saved graph. The scanner folds continued lines and ignores
directive-like text in comments and raw strings. Compound expressions and
continuations that form comment delimiters remain open.

Five directive examples also replay the production heads reintroduced in
C++20. These have one fixed-client observation per edition. Macro-expanded
include names and attribute queries use the exact acceptance model above.
The `__VA_OPT__` witness uses an empty tail accepted by both bodies and a
nonempty tail whose value changes.

```sh
python -m formal.experiments.conditional_branches branches-full.json --std c++23
python -m formal.experiments.conditional_branches branches-compact.json --std c++23 --reduced
```

Both commands also replay the `#elifdef` and `#elifndef` forms in C++26.

### C++26 pack-index types

The `pack-index-specifier` rule instantiates a public alias from
`T...[index]`. Two index values select `int` and `long`. Each value has a
literal spelling and an equivalent additive spelling. Fixed compiler clients
assert the exact function type independently for a value, a pointer, an
array reference and a callback. The shared ELF export set stays stable.
Clang and CastXML recover the selected type for the concrete named alias and
report `typedef_base_changed` for changes to that alias. They also report
`func_params_changed` on each affected stable C export. The saved comparison
checks the exact old and new types for all four exports. An unchanged callback
in the same binary uses a same-named alias from another namespace.

Lean proves that **four scenarios per parameter shape** suffice and are
necessary to retain every ordered type pair. The four shapes give
**16 of 64 logical scenarios**. Both spellings are compiled in the reference
replay. The projection retains the exact selected types, the alias finding
and each per-export parameter finding. Pack-index template names and other
selected types require separate witnesses. For
wrapped uses, the Clang replay uses qualified aliases in file-scope C-linkage
declarations. Clang 19.1.7 and GCC 15.3.0 both replayed the compiler assertions
and checker findings on both frontends. GCC 14.2 lacks `__cpp_pack_indexing`.

```sh
python -m abiforge.run.pack_indexing pack-clang.json --backend clang
python -m abiforge.run.pack_indexing pack-castxml.json --backend castxml
python -m abiforge.run.pack_indexing pack-compact.json --backend castxml --reduced
```

The compact replay compiles all four spelling states to check their type
equivalence and compares only the pairs using the literal spellings.
Pass `--cc g++-15` to replay with an installed GCC 15 producer.
The resolved parameter types are optional declarations evidence, stored
alongside the written types. Comparison uses them where both snapshots
recorded them. Fresh snapshots on both sides also capture the resolved alias
targets. Older dumps can carry the opaque CastXML type or the original Clang
spelling.

#### Pack selections inside callable signatures

The `callable_pack_index_slots` replay indexes a type pack inside four
callable profiles. It covers parameters and results of both function and
member-function pointers. The selected types include references, scalar
returns, callbacks and pointers to records. A fixed neighboring callback
keeps the enclosing type nested. Each release independently varies index,
literal or additive spelling, and direct or named alias use. The compiler
checks the exact enclosing type in each release and its equality or
inequality across releases.

Clang and CastXML recover the concrete selected type and compare it in the
enclosing signature. Live and saved CLI comparisons recompile the reported
types. Repeated pack elements preserve the enclosing type and report neither
an alias change nor an opaque-handle change in the CLI controls.

The [Lean proof](../../../formal/lean/AbiLean/CallablePackIndexSlots.lean#minimum_rows)
uses the four tagged profiles and the ordered selected type pair. Four pairs
per profile give **16 of 256 comparisons per frontend** for that observation
and its alias finding. The reference replay verifies the compiler types
under every spelling and compares the reference findings with their compact
representatives. Both Clang 19.1.7 and 22.1.8 reproduce the matrix on Linux
x86-64.

```sh
python -m abiforge.run.callable_pack_index_slots pack-slots.json --backend clang
python -m abiforge.run.callable_pack_index_slots pack-slots-compact.json --backend castxml --reduced
```

#### Pack selection of a whole callable pointer

The `pack_index_callable` replay selects entire function pointers and
member-function pointers that return a named record. The four profiles vary
the return type, a nested callback parameter, the member reference qualifier
or the exception specification. Clang checks the selected type and rejects
identity with the other type in each profile. Both header frontends report
`typedef_base_changed` for changed selections. The live and saved CLI
comparisons recompile the reported old and new types against each release.
Repeated elements and an alias template that ignores its indexed argument
serve as unchanged controls.

The compiler establishes that the two selected types are distinct within each
profile and independent of the index spelling. The [Lean schedule proof](../../../formal/lean/AbiLean/PackIndexing.lean#minimum_rows)
therefore gives **four ordered pairs per profile**, or **16 of 64 scenarios**,
when the projection retains the profile, ordered types and alias finding. The
compact replay compiles all four release states and compares 16 rows per
frontend. This covers concrete whole-pointer selections on Linux x86-64
with Clang 22.1.8. Selections inside a callable return or parameter declarator
need separate witnesses.

```sh
python -m abiforge.run.pack_index_callable pack-callable-clang.json --backend clang
python -m abiforge.run.pack_index_callable pack-callable-castxml.json --backend castxml
python -m abiforge.run.pack_index_callable pack-callable-compact.json --backend castxml --reduced
```

#### Pack-indexed C export returns

The `pack_index_returns` replay uses a qualified pack alias in a file-scope
C-linkage return declaration. It covers scalar value, pointer, lvalue
reference and rvalue reference returns. Both header frontends retain the
resolved return alongside the written type and compare it when both operands
recorded it. Live and saved CLI tests compile the reported old and new
types. A same-named alias in a different namespace supplies a stable control.

Clang 19.1.7 and 22.1.8 verify every release state on Linux x86-64. The
[Lean schedule](../../../formal/lean/AbiLean/PackIndexing.lean#minimum_rows)
preserves the return shape, ordered resolved types and return finding with
**16 of 64 comparisons per frontend**. The compiler still checks all four
release states in the compact replay.

```sh
python -m abiforge.run.pack_index_returns pack-returns.json --backend clang
python -m abiforge.run.pack_index_returns pack-returns-compact.json --backend castxml --reduced
```

With `--callbacks`, the replay checks C exports that return a function
pointer. Four signatures place the selected scalar type in the inner result,
the inner parameter, both slots, and both slots with a literal `noexcept`.
CastXML uses the Clang type spelling when its XML return graph reaches a
pack-index slot. The live and saved CLI comparisons compile the reported
pointer types, including their exception specifications. The same-named
alias in the control namespace selects a fixed type.

The same [Lean schedule](../../../formal/lean/AbiLean/PackIndexing.lean#minimum_rows)
gives **16 of 64 comparisons per frontend** for the tagged callback
signature, ordered resolved return types and return finding. Clang
19.1.7 and 22.1.8 validate those four profiles.

```sh
python -m abiforge.run.pack_index_returns pack-callback-returns.json --callbacks --backend clang
python -m abiforge.run.pack_index_returns pack-callback-returns-compact.json --callbacks --backend castxml --reduced
```

With `--selected-callbacks`, the return alias selects the entire callable
pointer. The four profiles change the result of a free function pointer, a
nested callback parameter, the reference qualifier of a member function
pointer, and its exception specification. A same-named alias in a separate
namespace selects an identical pointer in both releases. Both frontends
retain the compiler's selected type for the exact alias. Live and saved CLI
comparisons compile the printed old and new types. Clang 19.1.7 and 22.1.8
verify all four profiles on Linux x86-64. The
[Lean schedule](../../../formal/lean/AbiLean/PackIndexing.lean#minimum_rows)
retains **16 of 64 comparisons per frontend** for these four profiles, the
ordered concrete return types, and `FUNC_RETURN_CHANGED`. All four release
states still go through the compiler. Lean enumerates both index spellings
independently in the two releases and proves that each reference row has
a canonical row with the same observations.

```sh
python -m abiforge.run.pack_index_returns pack-selected-callbacks.json --selected-callbacks --backend clang
python -m abiforge.run.pack_index_returns pack-selected-callbacks-compact.json --selected-callbacks --backend castxml --reduced
```

With `--wrapped-callbacks`, the export adds one pointer, lvalue-reference
or rvalue-reference layer around the selected callable pointer. The four
profiles cover pointer and lvalue-reference returns of free function
pointers, an rvalue-reference return with a nested callback parameter and
an lvalue-reference return of a member function pointer whose `noexcept`
changes. Both header readers retain the full callable declaration. Clang
19.1.7 and 22.1.8 verify the four release states. The
[Lean schedule](../../../formal/lean/AbiLean/PackIndexing.lean#minimum_rows)
retains **16 of 64 per-export observations** for these profiles, the ordered
return types, and `FUNC_RETURN_CHANGED`. The checker compares four release
pairs in the compact replay and sixteen in the reference replay.

```sh
python -m abiforge.run.pack_index_returns pack-wrapped-callbacks.json --wrapped-callbacks --backend clang
python -m abiforge.run.pack_index_returns pack-wrapped-callbacks-compact.json --wrapped-callbacks --backend castxml --reduced
```

With `--cv-callbacks`, the four profiles cover a const pointer under an
lvalue reference, a volatile pointer chosen directly from the pack under an
lvalue reference, a const volatile member function pointer under an rvalue
reference, and a const pointer returned by value. Both frontends retain the
qualifiers on the pointer itself and the separate qualifiers on the member
function. Clang 19.1.7 and 22.1.8 check the declared export type with
`decltype(&export)`. Separate assertions check that `decltype(export())`
drops the const on the by-value result and retains it under an lvalue
reference. A change confined to const and volatile on the same control
pointer preserves the checker's return verdict.

The [Lean schedule](../../../formal/lean/AbiLean/PackIndexing.lean#minimum_rows)
retains **16 of 64 per-export observations** for the profile, declared old
and new return types, and `FUNC_RETURN_CHANGED`. Dependent callbacks and
multiple added declarator layers remain open.

```sh
python -m abiforge.run.pack_index_returns pack-cv-callbacks.json --cv-callbacks --backend clang
python -m abiforge.run.pack_index_returns pack-cv-callbacks-compact.json --cv-callbacks --backend castxml --reduced
```

With `--template-owners`, pack indexing selects a pointer to a member of
a class-template specialization. Four profiles use a direct owner, a
namespace-qualified nested owner, an owner with a nested function-pointer
template argument, and an owner with a character non-type template
argument. Both header readers preserve the owner, the pointer's qualifiers,
and the method signature through a pointer or reference return. Clang 19.1.7
and 22.1.8 verify the declared export type. A fixed owner in a separate
namespace supplies the control.

The [Lean schedule](../../../formal/lean/AbiLean/PackIndexing.lean#minimum_rows)
retains **16 of 64 per-export observations** for these four profiles, the
ordered declared return types, and `FUNC_RETURN_CHANGED`. The checker
compares sixteen release pairs in the full run and four in the compact run.
Both runs still compile every release state.

```sh
python -m abiforge.run.pack_index_returns pack-template-owners.json --template-owners --backend clang
python -m abiforge.run.pack_index_returns pack-template-owners-compact.json --template-owners --backend castxml --reduced
```

With `--alias-chains`, the return alias reaches the selected callable
through a chain of `using` and `typedef` declarations. The four profiles
cover a pointer returned by value, a pointer to a selected pointer, a const
lvalue reference with a nested callback parameter, and an rvalue reference
to a member function pointer. CastXML follows typedef and elaborated type
nodes by identity to the joined pack selection. Both frontends recognize
traditional typedef declarations. A same-named chain in another namespace
retains a fixed callback.

The [Lean schedule](../../../formal/lean/AbiLean/PackIndexing.lean#minimum_rows)
retains **16 of 64 per-export observations** for these four profiles, the
ordered declared return types, and `FUNC_RETURN_CHANGED`. Clang 19.1.7 and
22.1.8 verify all four release states. Live and saved comparisons
recompile the exact reported types.

```sh
python -m abiforge.run.pack_index_returns pack-alias-chains.json --alias-chains --backend clang
python -m abiforge.run.pack_index_returns pack-alias-chains-compact.json --alias-chains --backend castxml --reduced
```

With `--decorated-aliases`, an intermediate alias contributes one type
modifier. Four profiles cover a const-qualified callback pointer returned
by reference, an aliased pointer to the selected callback pointer, and
reference and pointer returns through a fixed-size array alias. Both
readers compose the modifier with the selected type, placing outer
indirection inside parentheses before the array bound. A separate
namespace provides an unchanged callback array as a control.

The [Lean schedule](../../../formal/lean/AbiLean/PackIndexing.lean#minimum_rows)
retains **16 of 64 per-export observations** for these four profiles, the
ordered declared return types, and `FUNC_RETURN_CHANGED`. Clang 19.1.7 and
22.1.8 compile all four release states. Live and saved comparisons
recompile the exact return spellings.

```sh
python -m abiforge.run.pack_index_returns pack-decorated-aliases.json --decorated-aliases --backend clang
python -m abiforge.run.pack_index_returns pack-decorated-aliases-compact.json --decorated-aliases --backend castxml --reduced
```

With `--stacked-aliases`, two intermediate modifiers are applied in alias
order. Four profiles distinguish a pointer to a const-qualified pointer
from a const-qualified outer pointer, and an array of pointers from a
pointer to an array. The compiler checks the declared export type, including
the placement of qualifiers and array bounds. Live and saved comparisons
recompile the exact checker spellings. A same-named alias in a separate
namespace supplies an unchanged pointer to a callback array.

The [Lean schedule](../../../formal/lean/AbiLean/PackIndexing.lean#minimum_rows)
retains **16 of 64 per-export observations** for the four modifier orders,
the ordered declared return types, and `FUNC_RETURN_CHANGED`. The full and
compact runs both compile every release state. Other modifier orders and
dependent or incomplete array bounds have separate coverage obligations.

```sh
python -m abiforge.run.pack_index_returns pack-stacked-aliases.json --stacked-aliases --backend clang
python -m abiforge.run.pack_index_returns pack-stacked-aliases-compact.json --stacked-aliases --backend castxml --reduced
```

With `--reference-aliases`, the written return names an alias containing
references to a pack-selected callback. The four profiles cover every
inner and outer lvalue or rvalue reference pair. The lvalue-lvalue
profile uses a fixed callback array and verifies the parentheses before
its bound. Clang and CastXML retain the compiler's collapsed reference
kind. A same-named alias in a separate namespace supplies an unchanged
rvalue reference. Live and saved comparisons recompile each reported
type against the declaration.

The [Lean schedule](../../../formal/lean/AbiLean/PackIndexing.lean#minimum_rows)
retains **16 of 64 per-export observations** for the tagged reference
profiles, the ordered declared return types, and `FUNC_RETURN_CHANGED`.
Both schedules compile every release state. The four profile tags retain
each written reference pair even where they yield the same reference
kind. C++-linkage overloads and dependent array bounds have separate
coverage obligations.

```sh
python -m abiforge.run.pack_index_returns pack-reference-aliases.json --reference-aliases --backend clang
python -m abiforge.run.pack_index_returns pack-reference-aliases-compact.json --reference-aliases --backend castxml --reduced
```

#### Pack-selected callbacks in arrays with an unknown outer bound

C++26 pack indexing selects a callback returning `int` or `long`. A
two-dimensional array alias holds the callbacks. The outer bound is either
unknown or `3` and the inner bound is `2`. Each release exports a pointer,
lvalue reference and rvalue reference to the array under stable C symbols.
Clang and CastXML retain both dimensions and the complete callable type.
The compiler checks each type and rejects exact identity with the types for
either single-axis edit. A separate namespace supplies a same-named array
alias with a fixed type and unknown bound.

The [Lean proof](../../../formal/lean/AbiLean/PackIndexArrayReturns.lean#minimum_rows)
requires **16 of 64 ordered release comparisons per frontend**, each covering
all three exports. Four type-and-bound states give four identities, four
callback-only edits, four bound-only edits and four joint edits. Keeping
only identities and single-axis edits leaves four ordered pairs uncovered.
The compact schedule drops equivalent index spellings. Both schedules
compile all eight release spellings and verify the exact ordered types and
return findings. Live and saved CLI comparisons recompile the reported
types. A changed bound here distinguishes the exposed C++ function type.
The experiment observes declaration compatibility and stable ELF symbol
names. It leaves runtime calling behavior, other targets and dependent
bounds outside the observation.

```sh
python -m abiforge.run.pack_index_array_returns pack-array-returns.json --backend clang
python -m abiforge.run.pack_index_array_returns pack-array-returns-compact.json --backend castxml --reduced
```

#### Independent pack selections on C++ overload returns

Two overloads, `api::probe(short)` and `api::probe(long)`, independently
return pointers to arrays of callbacks selected by C++26 pack indexing.
The compiler checks each return separately. The compiled client imports and
the shared library exports keep the same three Itanium symbols in every
release. A `char` overload returns through a shadowing alias and serves as
the unaffected control. Both header readers report the exact changed
symbol, and live and saved comparisons recompile the reported types.

The [Lean proof](../../../formal/lean/AbiLean/PackIndexOverloadReturns.lean#minimum_rows)
uses the same ordered four-state schedule as the callable-array replay.
Here the two coordinates identify the two overload returns. It retains
**16 of 64 ordered comparisons per frontend** for the exact old and new
types and per-overload findings. Swapping two different returns changes both
overloads even though the same two types remain present. All eight release
spellings are compiled. The default Clang profile uses globally anchored alias
names. CastXML uses the XML return type chain.

With `--members`, the same proof maps the two coordinates to the
`const &` and `&&` overloads of one class member. A mutable `&` overload
uses a class-local shadowing alias as the control. The qualifiers are fixed for
each symbol and both selected returns vary independently. Typed client calls
verify the exact qualified overload, and the ELF import and export names stay
fixed throughout the matrix.

With `--relative`, each function or method resolves a relative qualified name
(`types::ShortGrid`) and an unqualified name (`LongGrid`) through aliases
declared earlier in its own namespace or class. The control is declared before
the local `types` scope appears. It binds to the outer `types::Keep` and keeps
returning `int *`, even though the later local `Keep` changes with the pack.
The same Lean schedule applies to each fixed lookup profile. Its hypotheses
are checked by compiling the actual declarations and client for all eight
release spellings in each profile. The full and compact replays compare
observations separately for each profile and frontend.

With `--namespace-lookup`, two free-function overloads in `api::inner` use
aliases from `api::types`. The first return finds `types::ShortGrid` through
the enclosing namespace. The second uses `LongGrid` introduced by an explicit
`using` declaration in `api::inner`. Direct Clang follows the imported
alias's AST declaration ID. The control is declared after a local namespace
alias named `types` appears. It always returns `int *` through that nearer
binding, while the same-spelled `Keep` in the enclosing namespace changes
with the pack. The compiler checks each type and import independently.
This profile preserves the same two return observations and validates the
same 16-row Lean schedule against all 64 comparisons.

With `--base-using`, both bases of `Owner` declare `ShortGrid`, `LongGrid`
and `Keep`. The `const &` overload returns through `using First::ShortGrid`
and the `&&` overload through `using Second::LongGrid`. The mutable `&`
overload imports `Second::Keep`, so it keeps returning `int *` even though
`First::Keep` follows the selected callback. Direct Clang matches each written
return to the earlier using-declaration in that exact class and follows its
AST target ID. Typed clients check the three overloads and their unchanged ELF
imports. The full and compact runs check the same scoped 16-row proof as the
other overload profiles.

These runs cover declarations and ELF linkage on Linux x86-64 with Clang 19
and 22 and the Clang and CastXML header readers. Clang's enclosing-scope
lookup here is limited to qualified names in ordinary namespaces. Explicit
imports use an unqualified name introduced in the function's own namespace
or class. Using directives, inherited lookup without a local using-declaration,
templates and out-of-line definitions need separate evidence, along with
other target ABIs and runtime calling behavior.

```sh
python -m abiforge.run.pack_index_overload_returns pack-overload-returns.json --backend clang
python -m abiforge.run.pack_index_overload_returns pack-overload-returns-compact.json --backend castxml --reduced
python -m abiforge.run.pack_index_overload_returns pack-member-returns.json --backend clang --members
python -m abiforge.run.pack_index_overload_returns pack-relative-returns.json --backend clang --relative
python -m abiforge.run.pack_index_overload_returns pack-relative-members.json --backend castxml --members --relative --reduced
python -m abiforge.run.pack_index_overload_returns pack-namespace-returns.json --backend clang --namespace-lookup --reduced
python -m abiforge.run.pack_index_overload_returns pack-base-using-returns.json --backend clang --base-using --reduced
```

#### Pack-selected returns across method symbol replacement

One target method varies its selected callback and its receiver qualifier
independently. Changing `&` to `const &&` replaces its Itanium symbol.
Another class loses a same-named method as an unrelated class gains one.
A third class replaces two overloads with the same explicit parameters.
abicheck attaches cv/ref findings to the uniquely paired target and records
the exact symbol removals and additions in all classes. A return-only edit
keeps the target symbol and reports its exact old and new return types.

Clang checks the typed consumer call and the produced ELF import. The
live and saved tests relink the frozen consumer object against the new
library. Its old reference resolves for a return-only edit and fails for a
qualifier edit, including the joint edit. The experiment observes type
identity and symbol resolution on Linux x86-64. It covers fixed examples
of same-owner replacement, cross-owner collision and multiple candidates.

The [Lean proof](../../../formal/lean/AbiLean/PackIndexMethodReplacements.lean#minimum_rows)
requires **16 of 64 comparisons per frontend** to retain the ordered exact
returns, exported identities and corresponding findings. Equivalent index
spellings share a comparison. Both schedules still compile all eight
release spellings. Other qualifier transitions, library ABIs and runtime
call transport have separate coverage obligations.

```sh
python -m abiforge.run.pack_index_method_replacements method-replacements.json --backend clang
python -m abiforge.run.pack_index_method_replacements method-replacements-compact.json --backend castxml --reduced
```

### C++26 pack-index expressions

The `pack-index-expression` fixture changes the index in a direct
`consteval` pack projection. The caller still spells `pick(7, 11)`. GCC
15.3.0 and Clang 19.1.7 check the exact selected value with
`static_assert`. Abicheck reports `constant_changed` with `7` and `11`
on `fixture::distinct` in both header frontends, including on saved
snapshots. The selected value is stored as optional evidence. Comparisons
use it when both releases recorded it.

Lean proves a minimum of **five of 32 logical scenarios** to preserve
the ordered pair of selected values. The distinct pack needs four pairs
`(7,7)`, `(7,11)`, `(11,7)` and `(11,11)`. The repeated pack
`(17,17)` needs one. Both index spellings compile in each producer
profile. The checker replay confirms the corresponding value-change
finding. The fixture also keeps a same-named constant in another namespace
and checks that a computed return and a fixed leading argument do not
qualify for direct-selection evidence.

The implemented check covers namespace-scope `constexpr int` initializers
that call a direct selector of an `int` literal pack. Other initializer
shapes and pack-index template names remain open.

```sh
python -m abiforge.run.pack_index_expression expression-full.json --backend castxml
python -m abiforge.run.pack_index_expression expression-compact.json --backend castxml --reduced
```

### Namespace-scope `using enum`

The C++20 `using-enum-declaration` witness switches between importing both
enumerators, importing only `ready` with an ordinary using-declaration,
and importing neither. Both compilers verify qualified client lookup.
Abicheck reports the exact lost names as `constant_removed` on both
header frontends. The ELF exports and the original qualified enumerators
stay available. Saved snapshots carry the import table as optional
evidence.

For C++23 and C++26, a `using-enum-declarator` control checks the qualified
and unqualified spelling of the same enumeration. Both spellings yield the
same client outcomes and checker findings. Individual using-declarations
and ordinary constants also keep both names available to these clients.
A using-directive control exercises the checker's conservative fallback.

Lean proves that **14 of 18 logical scenarios** are sufficient and
necessary to preserve the pair of client-acceptance results for every
ordered release pair. All nine release pairs need one client. Five pairs
involve the selective-import state and need both clients. The replay also
checks the exact surviving and removed names for each release pair
independently of the reduction.

The retargeting replay keeps both enum declarations, both imported
names and their numeric values fixed. A change from `api::first` to
`api::second` rejects clients that require the original enum type.
Abicheck reports `constant_changed` with the two qualified targets on
each changed import. A mixed control redirects only `busy` and checks
that `ready` stays unaffected. Both namespace-level enum declarations
must be present in both snapshots for the checker to attribute the change.

Lean proves that **8 of 32 logical retargeting scenarios** suffice to
preserve each imported name and the ordered pair of enum types. Each of
the two names needs all four ordered type pairs. The compilers confirm
the same type identities with relative and absolute qualification.

These lanes cover namespace-scope imports in single-translation-unit
header captures. An unresolved alternative lookup path leaves the
import change unconfirmed.

```sh
python -m abiforge.run.using_enum using-enum-full.json --std c++23
python -m abiforge.run.using_enum using-enum-compact.json --std c++23 --reduced
python -m abiforge.run.using_enum_retarget retarget-full.json --std c++23
python -m abiforge.run.using_enum_retarget retarget-compact.json --std c++23 --reduced
```

### Class-scope `using enum` access

The class witness follows two directly imported names through four states:
`public`, `protected`, `private` and absent. GCC and Clang compile the same
qualified use from an unrelated client and from a subclass, and verify
that the record size, original enum and ELF export stay available. On both
header frontends abicheck reports access narrowing as `constant_changed`
and loss of an accessible import as `constant_removed`. A promotion keeps
both previously valid clients. Separate controls cover default struct
and class access, ordinary constants and individual using-declarations.

Lean proves a minimum of **23 out of 32** logical scenarios for preserving
client acceptance on both sides of each ordered release pair. Sixteen
pairs require one client each. In the seven pairs involving `protected`,
an unrelated client and a subclass have distinct results, so both
are required. AbiForge independently checks the exact abicheck findings
for all sixteen pairs. Each compiler run checks both clients for each
header once and reuses those observations across release pairs.

```sh
python -m abiforge.run.using_enum_access enum-access-full.json --std c++23
python -m abiforge.run.using_enum_access enum-access-compact.json --std c++23 --reduced
```

The class retargeting witness changes the enum owner while keeping the
enumerator name and numeric value fixed. It crosses the two original
and replacement enum types with all ordered public and protected access
pairs. A change of type can reject a previously valid client even when
the import is promoted from protected to public. Abicheck emits one
`constant_changed` per affected name with its old and new access and
qualified target. Both enum declarations must appear in both releases
for a type change to be attributed to the import.

Lean proves a minimum of **32 out of 128** logical scenarios for the
projection that retains the name, ordered access pair and ordered enum
type pair. There are two names, four ordered access pairs and four
ordered type pairs. The relative and absolute spellings preserve those
observations. The reference checker run compares 64 release pairs and
the compact run compares 16. GCC and Clang confirm the resolved type with
both external and derived clients, and both header frontends check the
exact findings. Additional controls change one name, rename an enum
declaration, or change a private import.

```sh
python -m abiforge.run.using_enum_class_retarget class-retarget-full.json --std c++23
python -m abiforge.run.using_enum_class_retarget class-retarget-compact.json --std c++23 --reduced
```

These class lanes extend the already registered enum-import heads for
C++20 through C++26. The checker uses direct members of public, non-final
classes and structs without bases in single-translation-unit header
captures. Class templates, nested classes, alternative inherited
bindings, block scope and module imports remain open.

| Inventory | Denominator | Meaning of a populated row |
|---|---|---|
| [Grammar](grammar.csv) | Unique production heads extracted from each draft's informative Annex A | A 1 means the draft lists the production. [Observations](observations.csv) link an executed edit to its primary production. |
| [Options](options.csv) | Spellings listed by the installed driver's help for this target | An observed variant was passed to a real build. Other values of an option can have different effects. Driver aliases can describe the same behavior. |
| [Profiles](profiles.csv) | One producer, dialect, target and checker frontend | Counts distinguish measured changes, completed header comparisons and comparisons recovered with DWARF. |

The existing Forge edit-space model has 170 named edit classes with at least
one mapped operator each on the baseline of this campaign. Its operator/seed
matrix contains 421 distinct operators. That measures generator registration.
The grammar index provides a separate external denominator. Mapping one example
to a production gives a lower bound on direct representation in this campaign.
The same production can have many alternatives, semantic constraints and
relevant contexts. The index covers six draft snapshots. Library clauses,
implementation extensions, other targets and other toolchain versions remain open.

## Two coverage metrics from the initial pilot

The figures here describe the earlier measured profiles in `profiles.csv`.
The current registration inventory is above.

| Question | Unit and denominator | C++23 result on each measured x86-64 profile |
|---|---|---|
| How much of the grammar has a recorded disposition in this campaign? | Distinct heads with a direct witness or a reviewed scoped reduction, divided by all heads in the edition. A head in both sets counts once. | **39 / 351 (11.1%)**. There are 35 heads with witnesses, four with the literal rule, zero in both sets, and 312 awaiting either. See [profiles.csv](profiles.csv). |
| How many scenario cells must the generator retain for a particular observation? | Distinct representative cells divided by all reference cells in the named rule, for one compiler and target. | **256 / 1,024 (25% retained)** for the fixed-int template argument; 768 redundant cells in this grid. See [scenario-reduction.csv](scenario-reduction.csv). |

The first metric credits a head only for the documented scope. Every head stays
in the edition inventory. A witness can expose a missed checker finding and
still count toward this metric. A single new rule can raise grammar coverage,
reduce the required cell count, or do both. The second metric has no global
denominator yet. Combining rules requires identifying overlapping cells and
showing that each representative preserves the same client observations when
the rules are composed.

For a new reduction, record the edition, affected heads, declaration context,
compiler assumptions, old-client observations, representative mapping and
argument for equivalence. Replay the reference cells and include a control
that distinguishes a pair when a precondition is removed. Keep API and ABI
observations explicit; the literal rule measures both.

## What runs

* **Parameter edits.** Both sides build a shared library. A typed client takes
  the address of the old function. Compile it against both headers and link its
  old object against both libraries. C++20/23 has 39 edits, including the
  standard scalar spellings listed in the model, pointers, references, arrays,
  function and member pointers, enums, records, templates and four preserving
  controls. Here the compatibility observation is the typed function pointer
  and its import. Other uses of a changed public type alias can differ.
* **Header edits.** Change one declaration and compile the old source client
  against both headers. Examples include overload visibility via a using
  declaration, access, inheritance, constant evaluation, deduction and
  constraints. Build both provider artifacts and compare them with their headers.
  A stable exported anchor allows the source tests to run independently of a
  change to an exported function. An unreferenced declaration can fall outside
  the checker's default public surface. A compiler/checker disagreement therefore
  needs scope and attribution review before it is classified as a checker bug.
* **Options.** Freeze the client and change a single producer argument. Record
  nine scalar/layout observations from the loaded provider, the compiler
  diagnostics and the checker findings. Controls establish equivalence only for
  those observations. The optional GCC sweep attempts a toggle for every
  boolean optimizer spelling with a reported enabled/disabled state at the
  baseline. An accepted flag can be ineffective at the current optimization
  level. Unsupported trials and frontend failures stay visible. In the sweep,
  stripped artifacts with matching headers and binaries with matching DWARF
  come from the same producer builds. A DWARF result retains the original
  header-extraction failure in the receipt.

On C++23 both profiles reported BREAKING for all 35 parameter link failures.
Each report named the exact symbol imported by the frozen client with a
signature-change or removal finding. All four preserving controls returned
NO_CHANGE. Earlier fixtures introduced a public type alias purely to spell the
parameter; those comparisons included a second API edit. The current fixtures
declare the parameter directly. The observations table includes the import and
attribution for each parameter comparison.

On the same profiles, 21 of 27 header clients stopped compiling. The verdicts
on those 21 clients were:

| Producer / frontend | API_BREAK or BREAKING | Risk | COMPATIBLE | NO_CHANGE |
|---|---:|---:|---:|---:|
| GCC 14.2 / CastXML | 16 | 0 | 1 | 4 |
| Clang 19.1.7 / Clang | 12 | 2 | 0 | 7 |

Removing function `constexpr` breaks old clients using static assertion, an
enumerator initializer, a non-type template argument or a case label. Both
profiles report FUNC_CONSTEXPR_REMOVED on the old function in all four contexts
and all five dialects. An ordinary runtime call still compiles for the same
library edit. Its API_BREAK verdict concerns the broader public declaration.
Equivalent body rewrites and adding constexpr produce no removal. CastXML
uses its optional Clang semantic join; absence of compiler evidence leaves the
specifier unknown. Historical pre-fix results had four additional NO_CHANGE
verdicts on rejected clients in each profile.

The seven new client scenarios add five distinct primary grammar heads. The
C++23 campaign now directly exercises 35 of 351 heads (previously 30).
These counts include client-side syntax. They measure neither alternatives
within a production nor completeness of the compatibility rules.

## Reproduce

Run from the repository root, using an installed GCC or Clang, binutils and
the selected header frontend.

```sh
python -m abiforge.run.single_factors gcc23.json --std c++23 --cc g++ --backend castxml --sweep-optimizers
python -m abiforge.run.single_factors clang23.json --std c++23 --cc clang++ --backend clang
```

Repeat for c++11, c++14, c++17 and c++20 without the optimizer sweep.
Use a separate receipt filename for each profile. To regenerate the three
summary tables, pass all ten files to
`python research/standard-space/single-factors/summarize.py`.
Each full JSON receipt also retains exact compiler observations, switch
diagnostics, header failures and finding subjects.

The five grammar inputs are the Annex A renderings for
[N3337](https://timsong-cpp.github.io/cppwp/n3337/gram),
[N4140](https://timsong-cpp.github.io/cppwp/n4140/gram),
[N4659](https://timsong-cpp.github.io/cppwp/n4659/gram),
[N4861](https://timsong-cpp.github.io/cppwp/n4861/gram) and
[N4950](https://timsong-cpp.github.io/cppwp/n4950/gram).
Save them as `<draft>.html` and pass their directory to `import_grammar.py`.

## Reduction audit

For the same producer, dialect and backend run the command once normally and
once with `--reference`. Both JSON receipts contain a `reduction` ledger with
every reviewed factor, its contract, evidence source, immediate and final
representative, execution status and counts. Reference mode executes the
additional variants and rejects a disagreement in the measured projection.
Checker verdicts remain attached to executed inputs only. Untested spellings
in the driver inventory remain unclassified.

On GCC 14.2.0 / Linux x86-64 / C++23 the reviewed set adds eight concrete
diagnostic arguments and two additional rename controls. Default mode covers
them via existing representatives. Reference mode executes the ten additional
comparisons. This saving is relative to the expanded reference plan. The
previously measured layout and header cases stay in the default campaign.

Documented GCC 14.2 diagnostic presentation rules ground the option decisions.
The generator supplies one changed driver argument, fixes the public fixture
and does not read stderr into its build. Source diagnostic contents, debug
metadata and checker-finding equality have separate observables. The reference
run compares the fixture's observed values and source acceptance; it supports
the implementation check for the scoped rule. A layout trial with unchanged
values only earns `no_effect_observed` and remains scheduled. A frontend
failure retains its separate evidence status. The `__OPTIMIZE__` integration
test exercises a header that changes the imported name under optimization.

The [reference results](reduction-reference.csv) record the observed agreement
and actual CastXML verdict for each reviewed variant. GCC accepted
`-fno-diagnostics-show-caret` and the nine values matched the baseline. The
checker frontend could not acquire that header snapshot. Its status remains
UNAVAILABLE for this input. Other GCC versions schedule the presentation
candidates until their rules are reviewed.

## Factorial configuration experiment

GCC 14.2.0 on x86_64-linux-gnu compiled all 64 cells of a six-factor grid.
Each axis has two explicit levels in `configuration_grid.py`: C++11/C++23,
O0/O2, enum width, packing, RTTI and char signedness. The
[reference CSV](configuration-grid.csv) records five scalar/layout measurements
and two demangled symbol names. For each observation the experiment compares
all 32 edges of every axis, including contexts in which other switches differ.

| Observation | Axes with a distinguishing edge | Required projected cells |
|---|---|---:|
| Row layout, enum width and char signedness | enum, pack, character | 8 |
| Function selected by optimization and RTTI macros | opt, rtti | 4 |
| Function selected by the language mode | dialect | 2 |

Eight actual configurations cover all three sets of projected cells at once.
Eight is minimal for that criterion because the layout observation alone has
eight distinct outcomes. The two switches for the joint function each preserve
the baseline when changed alone. Together they change the exported spelling.
The compact replay checks the three observations in every selected cell against
the full reference. Run the full grid to detect new dependencies in omitted
cells after changing the fixture, toolchain or contract.

```sh
python research/standard-space/single-factors/configuration_grid.py /tmp/grid.csv
python research/standard-space/single-factors/configuration_grid.py /tmp/grid-compact.csv --compact
```

The existing single-factor option campaign also records a SHA-256 digest for
each stripped provider. For the replay key it masks only the GNU build-ID
descriptor, which the fixture never reads, and compares all remaining bytes.
The actual provider and its metadata remain intact for both execution and
checking. Its client, dependencies and contract stay fixed
within the run. Each option still gets its own header comparison and original
evidence disposition. Reference mode reruns each client and checks agreement
even for matching replay keys. GCC sweep builds remap the temporary directory in
debug info so build IDs do not depend on per-cell directory names.

GCC 14.2.0 / C++23 / CastXML measured 253 scheduled option cells including
the baseline. With stable debug paths but raw stripped bytes there were 252
distinct providers. Masking the build-ID descriptor yielded 20 replay keys.
All 253 common cells matched individual reference executions on the nine
client values, header findings or acquisition failure, and DWARF fallback.
Reference mode executed all 261 trials including eight diagnostic candidates.
The [per-option receipt](provider-replay.csv) records the original and replay
hashes, representative, values and verdicts. These counts measure client
executions saved, not total build time or checker comparisons removed.

## Scoped reduction of literal spellings (N4950)

For a public declaration of exactly the form `void f(Tag<L>)`, with
`template<int N> struct Tag {};`, let L be an unsuffixed built-in integer
literal of value 0 through 255 directly in the preprocessed declaration.
Every value in this domain fits in int. Under [lex.icon], each of decimal,
octal, hexadecimal and binary notation therefore produces the same int for
a fixed value. Under [temp.arg.nontype] and [temp.type], the converted argument
then denotes the same specialization. The function type is identical and the
same Itanium target encodes the same parameter type in its linkage name.
This reasoning covers arbitrary valid digit spellings in this domain,
including allowed separators. One representative per **value** suffices for
this source declaration and frozen import. Different values remain distinct.

The four production heads decimal-literal, octal-literal, hexadecimal-literal
and binary-literal share this conditional rule only at this use site. They
remain in the inventory. Preprocessor stringization can expose spelling;
deduced template parameters can expose a literal's type. The argument also
requires fixed flags, target, toolchain, template, and surrounding interface.
It says nothing about debug information, diagnostics or a checker that parses
raw source text incorrectly.

Replay with `python research/standard-space/single-factors/literal_reduction.py g++`
and repeat with `clang++`. To regenerate the scenario table, pass both drivers
and `--out research/standard-space/single-factors/scenario-reduction.csv`. On Linux x86-64 GCC 14.2 and Clang 19.1.7 each
linked and ran the old decimal client against all four providers, across all
256 parameter types. This tests 1,024 spelling/value cells per compiler.
The script also compiles the two counterexamples. The argument above licenses
a 1,024 to 256 reduction in this grid; the replay tests its implementation.

[N4950 integer literals](https://timsong-cpp.github.io/cppwp/n4950/lex.icon) ·
[Non-type arguments](https://timsong-cpp.github.io/cppwp/n4950/temp.arg.nontype) ·
[Template type equivalence](https://timsong-cpp.github.io/cppwp/n4950/temp.type)

## N3337 witness scope

The original campaign represented 30 heads directly. The additional 235
primary witnesses bring the selected baseline to 265. Registry order breaks
ties between edits that share a head. The measured CSV identifies the
representative by name, so additional variants in the full campaign can be
traced to the same primary rule without counting the head twice.

* Literal and constant-expression clients observe values through static
  assertions and types through typed pointers. Changing a raw-string
  delimiter while preserving the payload is a positive control.
* Declaration clients resolve names, call functions, instantiate templates,
  convert base and member pointers, and check complete types and array bounds.
  The empty throw specification and noexcept control preserves a nonthrowing
  call. The runner limits edits to their stated editions when a grammar
  head disappears or the syntax becomes ill-formed.
* Statement, lambda and preprocessing clients expand a public macro in a
  fixed use site. This exposes changes in scope, capture rules, handler order
  or conditional compilation. The include-name pairs select from identical
  local include trees in both builds. The skipped directive and reordered
  captures are preserving controls.
* The Linux attribute clients use alignment observations where GCC implements
  the attribute. Other controls exercise parsing of ignored attributes and
  empty assembler directives. These observations are scoped to the recorded
  producer and target.

The [checker investigation](checker-triage.md) replays the header clients
with Clang source evidence, measures which gaps it explains, and identifies
the remaining detector and consumer-probe work.
