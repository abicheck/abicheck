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
#: ``<namespace>`` that an alias names and that is inline.
INLINE_NAMESPACE = "inline-namespace "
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
#: ``<function><parameters>`` of a function template, parameters spelled by
#: position -> JSON ``{"attributes": [...], "constrained": bool}``;
#: ``constrained`` when its head can remove it from an overload set.
TEMPLATE_HEAD = "template-head "
#: ``<qualified name>`` -> the aliased type.
TEMPLATE_ALIAS = "template-alias "
#: ``<class template>`` -> JSON ``[bases, [[field, type], ...]]`` in order.
TEMPLATE_CLASS = "template-class "
#: ``<qualified name>`` of a variable template -> JSON ``{arguments: value}``
#: of its partial and explicit specializations.
TEMPLATE_VARIABLE = "template-variable "
#: ``<class>`` -> JSON ``{operation: "declared" | "implicit" | "unknown"}`` of
#: the special member operations a client may use.
SPECIAL_MEMBERS = "special-members "
#: ``<qualified name>`` of a type, alias, variable, template or concept a named
#: module's primary interface declares -> ``+<module>`` when the interface
#: exports it, ``-<module>`` when it does not.
MODULE_EXPORT = "module-export "
#: ``<slot>`` -> the canonical type the compiler reads there
#: (``model/canonical_type_spelling``), for a slot whose written type names a
#: declaration. A slot is ``result <mangled name>``, ``variable <mangled name>``,
#: ``field <class>::<name>`` or ``typedef <qualified name>``. JSON rows hold
#: ``parameters <mangled name>`` as ``[type, ...]``, ``bases <class>`` as
#: ``[[type, access, virtual], ...]`` and ``constructors <class>`` as
#: ``[[[[parameter type, has default], ...], access, [property, ...]], ...]``.
#: No row means that the type is not known.
CANONICAL_TYPE = "canonical-type "
#: Present when the template families above were collected.
TEMPLATES_MODELLED = "templates-modelled"
#: ``<qualified name>`` of a function with C linkage in a namespace: its symbol
#: does not say which.
C_FUNCTION = "c-function "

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


def split_parameter(spelled: str) -> tuple[str, bool]:
    """``(type, has a default)`` of a :data:`TEMPLATE_FUNCTION` parameter."""
    return (spelled[:-1], True) if spelled[-1:] == "=" else (spelled, False)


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
