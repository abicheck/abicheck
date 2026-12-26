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
from collections.abc import Iterable, Mapping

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
#: Present when the two families above were collected.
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


def family_rows(table: Mapping[str, str], family: str) -> dict[str, str]:
    """The rows of one *family*, keyed without its prefix."""
    return {
        key[len(family) :]: value
        for key, value in table.items()
        if key.startswith(family)
    }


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
