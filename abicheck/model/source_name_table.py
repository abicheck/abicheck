# SPDX-License-Identifier: Apache-2.0
"""Row keys of ``AbiSnapshot.cxx_source_names``.

The table holds what a caller's source can spell but no function, type or
typedef record carries: a using-declaration, a namespace alias, the base
members a derived class hides, a deleted overload, and the declarations of a
template pattern with their parameters spelled by position. A key is
``<family><qualified name>``; a value is the fact, or ``""`` for bare presence.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence

#: ``<scope>::<name>`` -> JSON list of the :func:`encode_member` targets.
USING = "using "
#: ``<scope> <nominated namespace>``.
USING_DIRECTIVE = "using-directive "
#: ``<alias>`` -> the namespace it names.
NAMESPACE_ALIAS = "namespace-alias "
#: ``<class>::<name>`` -> JSON list of the base members the class's own
#: declaration of that name hides from its users.
HIDDEN = "hidden "
#: ``<class>::<name>`` -> JSON list of the class's own parameter lists, for a
#: name a base also declares and for the constructors of a derived class.
OWN = "own "
#: ``<class>`` -> JSON list of its bases that are not publicly inherited.
NONPUBLIC_BASES = "nonpublic-bases "
#: ``<function><parameters>`` -> its qualified name, a newline, its symbol.
DELETED = "deleted "
#: ``<mangled name>`` of an ``extern constinit thread_local`` variable.
CONSTINIT_TLS = "constinit-tls "
#: ``<mangled name>`` of an ``extern thread_local`` variable without it.
PLAIN_TLS = "plain-tls "
#: ``<mangled name>`` -> comma-separated contract attributes.
ATTRIBUTES = "attributes "
#: ``<qualified name>`` of a pattern's function -> JSON list of
#: ``[return type, [parameter, ...], qualifiers]``; a parameter with a default
#: argument ends in ``=``.
TEMPLATE_FUNCTION = "template-function "
#: ``<qualified name>`` -> the aliased type.
TEMPLATE_ALIAS = "template-alias "
#: ``<class template>`` -> JSON ``[bases, [[field, type], ...]]`` in order.
TEMPLATE_CLASS = "template-class "
#: ``<class or alias template>`` -> JSON list of its parameters: ``type``,
#: ``template`` or a constant's type, then ``...`` for a pack, ``=`` for a default.
TEMPLATE_PARAMETERS = "template-params "
#: ``<class template>`` -> JSON ``{arguments: members}`` of the partial and
#: explicit specializations the headers define; members are a JSON list of
#: ``[kind, name, spelling]``, and :data:`HIDDEN_MEMBER` precedes the kind of one that is
#: not public. An ``other`` member only states its name.
TEMPLATE_SPECIALIZATIONS = "template-specializations "
#: ``<class template>`` -> JSON ``{arguments: names}``: the public member names
#: of its own definition, under ``""``, and of each written specialization.
#: The name ``""`` stands for what a definition's bases bring.
TEMPLATE_MEMBERS = "template-members "
HIDDEN_MEMBER = "hidden "
#: ``<function template, or member of a class template>`` -> ``"1"`` when the
#: header defines it, so a client instantiates it, ``""`` when it only declares it.
TEMPLATE_DEFINED = "template-defined "
#: ``<symbol>`` -> ``<the TEMPLATE_DEFINED name>`` of each ``template <>``
#: specialization of one that the header writes, with one of the marks below
#: when it is deleted or a member class.
FUNCTION_SPECIALIZATION = "function-specialization "
DELETED_SPECIALIZATION = " = delete"
CLASS_SPECIALIZATION = " {}"
#: ``<function template, or member of a class template>`` -> JSON
#: ``{parameters: [[template parameters, flags], ...]}`` of its overloads, the
#: template parameters as in :data:`TEMPLATE_PARAMETERS`, the flags of
#: ``constrained``, ``static`` and ``noexcept`` (``noexcept?`` for a condition).
TEMPLATE_HEAD = "template-head "
#: ``<class template>`` -> JSON ``{arguments: digest}`` over everything that
#: decides the layout of an instance of the primary definition (arguments ``""``)
#: and of each written specialization. One whose layout depends on something the
#: headers do not show has no entry.
TEMPLATE_LAYOUT = "template-layout "
#: ``<name>`` without its namespace, of the types a class template can have as an
#: argument -> a digest over what the template can ask of it, ``""`` when that is
#: not known.
TYPE_LAYOUT = "type-layout "
#: ``<class template>`` -> JSON list of the alignment and packing its primary
#: definition states for itself and its members. Only when it states some.
TEMPLATE_ALIGNMENT = "template-alignment "
#: ``<class template>`` -> JSON ``{member: width}`` of its bit-fields, if any.
TEMPLATE_BIT_FIELDS = "template-bit-fields "
#: ``<class template>`` -> JSON list of the virtual bases and functions its
#: primary definition introduces, in order. Only when it introduces some.
TEMPLATE_VIRTUAL = "template-virtual "
#: ``<function or member of a template>`` -> JSON ``{parameters: fingerprint}``
#: of each overload the headers define.
TEMPLATE_BODIES = "template-bodies "
#: ``<qualified name>`` of a variable template -> JSON ``{arguments: value}``
#: of its partial and explicit specializations.
TEMPLATE_VARIABLE = "template-variable "
#: ``<family> <qualified name>`` of a class, function, alias or variable
#: template -> JSON of its template parameters (``extract/headers/clang/
#: template_shape.template_head``); a function's value is a list of
#: ``[signature row, head, explicit]``, one per overload.
TYPED_HEAD = "typed-head "
#: ``<class template>`` -> JSON object of the class-level and member facts
#: :data:`TEMPLATE_CLASS` leaves out (``template_shape.class_member_facts``).
PATTERN_FACTS = "pattern-facts "
#: ``<class template><arguments>`` of a written explicit specialization.
TEMPLATE_SPECIALIZATION = "template-specialization "
#: ``<class>``, or a class template's name -> JSON: ``{"members": [name, ...]}``
#: of an aggregate (of the pattern, for a template), or
#: ``{"constructors": true}`` of a class that a declared or inherited
#: constructor keeps from being one.
AGGREGATE = "aggregate "
#: ``<class>`` -> JSON ``{operation: "declared" | "implicit" | "unknown"}`` of
#: the special member operations a client may use.
SPECIAL_MEMBERS = "special-members "
#: The same of a class template, as an instance with scalar arguments has them.
TEMPLATE_SPECIAL_MEMBERS = "template-special-members "
#: ``<private member class>`` -> the same as :data:`SPECIAL_MEMBERS`, where a member
#: a caller may use, or a friend, gives it an object of the class.
HANDED_OUT_MEMBERS = "handed-out-members "
#: ``<class or class template>`` -> which of its constructors keep it from being an aggregate:
#: ``provided`` (one the library writes the body of) or ``inherited``
#: (``using B::B;``, from C++17 on). ``""`` when each is ``= default`` or
#: deleted on its first declaration, or there is none.
OWN_CONSTRUCTORS = "own-constructors "
#: ``<qualified name>`` of a type, alias, variable, template or concept a named
#: module's primary interface declares -> ``+<module>`` when the interface
#: exports it, ``-<module>`` when it does not.
MODULE_EXPORT = "module-export "
#: ``<class>`` -> JSON list of the classes it befriends, by qualified name where
#: a public header declares them outside the declaration itself.
FRIEND = "friend "
#: ``<qualified name>`` of a public variable declared ``constexpr`` or ``const``
#: outside a template -> ``"constexpr"``, or ``"const "`` and its type; the type
#: is left out when the declaration has no initializer.
CONSTANT_VARIABLE = "constant-variable "
#: ``<symbol>`` of a ``consteval`` function that is not a template pattern ->
#: ``<class>(<parameter>, ...)`` for a constructor, else ``""``.
CONSTEVAL = "consteval "
#: ``<symbol>`` of an inline function whose body a header gives to every client:
#: each program that needs the function compiles its own copy. Not recorded for
#: an implicit template instance, which ``extern template`` can keep in the
#: library, for ``gnu_inline`` or ``dllimport``, whose copy is the library's, or
#: for a C name, because C gives ``inline`` that meaning too.
CLIENT_BODY = "client-body "
#: ``<qualified name>`` of a pattern's function -> JSON list of
#: ``[[parameter, ...], qualifiers, specifier]`` for its ``constexpr`` and
#: ``consteval`` overloads. An overload with neither is only a
#: ``TEMPLATE_FUNCTION`` signature.
TEMPLATE_EVALUATION = "template-evaluation "
#: ``<slot>`` -> the canonical type the compiler reads there
#: (``model/canonical_type_spelling``), for a slot whose written type names a
#: declaration. A slot is ``result <mangled name>``, ``variable <mangled name>``,
#: ``field <class>::<name>`` or ``typedef <qualified name>``. JSON rows hold
#: ``parameters <mangled name>`` as ``[type, ...]``, ``bases <class>`` as
#: ``[[type, access, virtual], ...]`` and ``constructors <class>`` as
#: ``[[[[parameter type, has default], ...], access, [property, ...]], ...]``.
#: No row means that the type is not known.
CANONICAL_TYPE = "canonical-type "
#: ``<function><parameters>`` of a function template -> its contract attributes,
#: comma separated; ``""`` for none.
TEMPLATE_ATTRIBUTES = "template-attributes "
#: Present when the two evaluation families above were collected.
EVALUATION_MODELLED = "evaluation-modelled"
#: Present when the template declaration families were collected.
TEMPLATES_MODELLED = "templates-modelled"
#: Its value in a table that also holds the template heads and member facts.
HEADS_MODELLED = "heads"
#: ``<namespace>::<name>`` a namespace-scope using-declaration or an alias of a
#: plain class or enumeration introduces -> JSON list of what it names.
SCOPE_NAME = "scope-name "
#: ``<namespace>`` whose names its enclosing namespace also offers -> JSON list
#: of the types and type templates it declares; empty in older snapshots.
NAMESPACE_TYPES = "inline-namespace-types "
#: ``<qualified name>`` of a C-linkage function or variable declared in a
#: namespace -> its symbol. The global name has a row only beside another one.
C_LINKAGE_NAME = "c-linkage-name "
#: ``<class>::<type>`` -> ``protected`` or ``private``, the narrowest access on
#: the way to it.
NONPUBLIC_TYPE = "nonpublic-type "
#: ``<class>::<enumerator>`` of a protected or private unscoped enumeration ->
#: its access.
NONPUBLIC_ENUMERATOR = "nonpublic-enumerator "
#: ``type <qualified name>`` or ``symbol <mangled name>`` of a private member
#: that no public declaration, inline body or by-value storage refers to;
#: ``values <qualified name>`` of an enumeration that only such storage names;
#: ``closed <class>`` when only the class's own plain bodies reach its private
#: constructors and mutable members.
UNUSED_PRIVATE = "unused-private "
#: Present when the scope families above were collected.
SCOPE_NAMES_MODELLED = "scope-names-modelled"
#: Present when parameter lists, class template specializations and bodies were.
SPECIALIZATIONS_MODELLED = "template-specializations-modelled"
#: ``<qualified namespace>`` declared ``inline``: its parent offers its names.
INLINE_NAMESPACE = "inline-namespace "
#: ``<class> <befriended class>`` -> ``defined`` when the headers define the
#: befriended class, :data:`FRIEND_ONLY` when nothing else declares it, else
#: ``""``.
FRIEND_CLASS = "friend-class "
#: A name only friend declarations mention: ordinary lookup does not find it.
FRIEND_ONLY = "friend-only"
#: Present when the two families above, same-parameter :data:`HIDDEN` members
#: and the attribute vocabulary in its value were collected.
SCOPES_MODELLED = "scopes-modelled"
#: ``<class, enumeration or class template>`` declared ``[[nodiscard]]``: every
#: call that returns one by value warns when the caller drops it.
NODISCARD_TYPE = "nodiscard-type "
#: Beside the attributes in the value of :data:`SCOPES_MODELLED` when these rows
#: were collected.
NODISCARD_TYPES_MODELLED = "nodiscard-type"
#: ``<typedef>`` -> JSON of what its declaration adds to the type it names:
#: ``{"aligned": bytes, "may_alias": 1, "address_space": n}``.
TYPEDEF_ATTRIBUTES = "typedef-attributes "
#: As :data:`NODISCARD_TYPES_MODELLED`, for these rows.
TYPEDEF_ATTRIBUTES_MODELLED = "typedef-attributes"
#: The :data:`ATTRIBUTES` tokens of a table without :data:`SCOPES_MODELLED`.
FIRST_ATTRIBUTES = frozenset({"warn_unused_result", "noreturn", "pure", "const"})

#: The leaf a constructor is recorded under.
CONSTRUCTOR = "{ctor}"

#: ``[kind, qualified owner, name, parameters, symbol, base access]``.
Member = tuple[str, str, str, str, str, str]


def encode_members(members: Iterable[Member]) -> str:
    return json.dumps(sorted(set(members)))


def decode_members(value: str | None) -> frozenset[Member]:
    return frozenset(
        (str(m[0]), str(m[1]), str(m[2]), str(m[3]), str(m[4]), str(m[5]))
        for m in json.loads(value or "[]")
    )


def decode_strings(value: str | None) -> frozenset[str]:
    return frozenset(str(item) for item in json.loads(value or "[]"))


def decode_mapping(value: str | None) -> dict[str, str]:
    return {str(k): str(v) for k, v in json.loads(value or "{}").items()}


def decode_member_names(value: str | None) -> dict[str, frozenset[str]]:
    """A :data:`TEMPLATE_MEMBERS` row."""
    rows = json.loads(value or "{}").items()
    return {str(k): frozenset(map(str, names)) for k, names in rows}


def decode_parameters(value: str) -> list[str]:
    """A :data:`TEMPLATE_PARAMETERS` row, in declaration order."""
    return [str(item) for item in json.loads(value)]


def parameter_marks(parameter: str) -> tuple[str, bool, bool]:
    """``(spelling, pack, defaulted)`` of a parameter of a :data:`TEMPLATE_PARAMETERS`
    or :data:`TEMPLATE_FUNCTION` row."""
    spelled = parameter.removesuffix("=")
    bare = spelled.removesuffix("...")
    return bare.rstrip(), bare != spelled, spelled != parameter


_TYPE_PARAMETER = re.compile(r"\btype-param-(\d+)\b(?!-)")


#: Clang's spelling: ``type-parameter-0-1``, ``non-type-parameter-0-1``, and
#: ``auto-non-type-parameter-0-1`` for a value of a deduced type.
_CLANG_PARAMETER = re.compile(r"(?<![\w-])(?:[a-z]+-)*type-parameter-0-(?=\d)")


def positional_parameters(spelled: str) -> str:
    """*spelled* with the parameters of the outermost level, types and values
    alike, named as the rows name them."""
    return _CLANG_PARAMETER.sub("type-param-", spelled)


def type_parameters(spelled: str) -> list[int]:
    """The template parameters of the outermost level *spelled* names, in order."""
    return [int(index) for index in _TYPE_PARAMETER.findall(spelled)]


def with_arguments(spelled: str, arguments: Sequence[str]) -> str:
    """*spelled* with every such parameter replaced by its argument."""
    return _TYPE_PARAMETER.sub(lambda match: arguments[int(match[1])], spelled)


def any_parameter(spelled: str) -> str:
    """*spelled* with every such parameter written alike."""
    return _TYPE_PARAMETER.sub("type-param", spelled)


def binds_an_lvalue(parameter: str) -> bool:
    """Whether *parameter* is ``T &`` or ``T &&`` of a deduced ``T``, which takes
    an lvalue as it is."""
    spelled, pack, _ = parameter_marks(parameter)
    return not pack and any_parameter(spelled) in ("type-param &", "type-param &&")


def specialized_name(value: str) -> tuple[str, bool, bool]:
    """``(the TEMPLATE_DEFINED name, deleted, member class)`` of a
    :data:`FUNCTION_SPECIALIZATION` row."""
    name = value.removesuffix(DELETED_SPECIALIZATION)
    template = name.removesuffix(CLASS_SPECIALIZATION)
    return template, name != value, template != name


def specialization_members(body: str) -> list[tuple[str, str, str]]:
    """``(kind, name, spelling)`` of each member in a body of a
    :data:`TEMPLATE_SPECIALIZATIONS` row."""
    return [(kind, name, spelled) for kind, name, spelled in json.loads(body)]


def public_members(body: str) -> tuple[set[str], bool]:
    """``(public names, whether there are bases)`` of a body in a
    :data:`TEMPLATE_SPECIALIZATIONS` row."""
    members = [(kind, name) for kind, name, _ in specialization_members(body)]
    return (
        {n for k, n in members if k not in ("base", "body") and HIDDEN_MEMBER not in k},
        any(kind == "base" for kind, _ in members),
    )


def is_partial(arguments: str) -> bool:
    """Whether the *arguments* of a :data:`TEMPLATE_SPECIALIZATIONS` entry name
    a template parameter."""
    return "type-param-" in arguments


def mandatory_parameters(parameters: Iterable[str]) -> int:
    """How many of *parameters* a use has to spell: no default and no pack."""
    return sum(not any(parameter_marks(p)[1:]) for p in parameters)


def family_rows(table: Mapping[str, str], family: str) -> dict[str, str]:
    """The rows of one *family*, keyed without its prefix."""
    return {
        key[len(family) :]: value
        for key, value in table.items()
        if key.startswith(family)
    }


def merged_canonical_types(
    tables: Iterable[Mapping[str, str] | None],
) -> list[dict[str, str] | None]:
    """*tables* without the canonical rows that two of them state differently.

    A type two translation units read differently is not known. The other
    families keep their own rule for a disagreement.
    """
    tables = list(tables)
    stated: dict[str, str] = {}
    disputed: set[str] = set()
    for table in tables:
        for key, value in (table or {}).items():
            if key.startswith(CANONICAL_TYPE):
                if stated.setdefault(key, value) != value:
                    disputed.add(key)
    return [
        None if t is None else {k: v for k, v in t.items() if k not in disputed}
        for t in tables
    ]


def templates_with_a_head(table: Mapping[str, str]) -> frozenset[str]:
    """The templates a public header declares; a constructor under its class."""
    names = (key.partition(" ")[2] for key in family_rows(table, TYPED_HEAD))
    return frozenset(name.removesuffix(f"::{CONSTRUCTOR}") for name in names)


def attribute_vocabulary(table: Mapping[str, str]) -> frozenset[str]:
    """The contract attributes *table* would record on a function."""
    listed = table.get(SCOPES_MODELLED)
    return FIRST_ATTRIBUTES if listed is None else frozenset(listed.split(","))


def without_inline_namespaces(inline: Iterable[str]) -> Callable[[str], str]:
    """Reads the names in a text as a caller may write them, without the
    components of the *inline* namespaces."""
    spaces = sorted(inline, key=len, reverse=True)
    if not spaces:
        return lambda text: text

    def outer(match: re.Match[str]) -> str:
        space = match[1]
        while space in spaces:
            space = space.rpartition("::")[0]
        return f"{space}::" if space else ""

    pattern = re.compile(rf"(?<!\w)(?<!\w::)({'|'.join(map(re.escape, spaces))})::")
    return lambda text: pattern.sub(outer, text)


def friend_only_classes(table: Mapping[str, str]) -> frozenset[str]:
    """The classes no declaration but a friend's names, so no caller sees them."""
    rows = family_rows(table, FRIEND_CLASS).items()
    return frozenset(
        row.partition(" ")[2] for row, state in rows if state == FRIEND_ONLY
    )


def module_export_value(module: str, exported: bool) -> str:
    """The value of a :data:`MODULE_EXPORT` row."""
    return ("+" if exported else "-") + module


def module_export_state(value: str) -> tuple[str, bool]:
    """``(module, exported)`` of a :data:`MODULE_EXPORT` row's value."""
    return value[1:], value.startswith("+")


def module_private_names(table: Mapping[str, str] | None) -> frozenset[str]:
    """The names a module's primary interface declares and does not export."""
    return frozenset(
        name
        for name, value in family_rows(table or {}, MODULE_EXPORT).items()
        if not module_export_state(value)[1]
    )


def merge_disagreeing(key: str, first: str, second: str) -> str | None:
    """The row of *key* when two translation units state it differently, or
    ``None`` when no single row holds for both.

    What a template names can resolve to more declarations in the unit that
    includes more, so its layout is known only where the digests agree. A
    template one unit only declares is defined when another one defines it.
    """
    if key.startswith(TEMPLATE_DEFINED):
        return first or second
    if key.startswith(TYPE_LAYOUT):
        return ""
    if key.startswith(TEMPLATE_LAYOUT):
        known, other = json.loads(first), json.loads(second)
        shared = {k: v for k, v in known.items() if other.get(k) == v}
        return json.dumps(shared, sort_keys=True)
    return None
