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
from collections.abc import Callable, Iterable, Mapping
from typing import NamedTuple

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
#: ``[kind, name, spelling]``.
TEMPLATE_SPECIALIZATIONS = "template-specializations "
#: ``<class template>`` -> JSON ``{arguments: names}``: the public member names
#: of its own definition, under ``""``, and of each written specialization.
#: The name ``""`` stands for what a definition's bases bring.
TEMPLATE_MEMBERS = "template-members "
#: ``<function or member of a template>`` -> JSON ``{parameters: fingerprint}``
#: of each overload the headers define.
TEMPLATE_BODIES = "template-bodies "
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
#: Present when the template families above were collected.
TEMPLATES_MODELLED = "templates-modelled"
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


_POSITION = re.compile(r"\btype-param(?:-\d+)+")


class Parameter(NamedTuple):
    """One item of a template's parameter list, or of a function's."""

    form: str
    pack: bool
    defaulted: bool

    @property
    def optional(self) -> bool:
        return self.pack or self.defaulted

    @property
    def shape(self) -> str:
        """The form without the positions of the parameters it names."""
        return _POSITION.sub("type-param", self.form)


def decode_parameter(text: str) -> Parameter:
    """``int=`` has a default and ``type...`` is a pack."""
    form = text.removesuffix("=")
    pack = form.endswith("...")
    return Parameter(form.removesuffix("..."), pack, form != text)


def decode_parameters(value: str) -> list[Parameter]:
    """A :data:`TEMPLATE_PARAMETERS` row, in declaration order."""
    return [decode_parameter(str(item)) for item in json.loads(value)]


def family_rows(table: Mapping[str, str], family: str) -> dict[str, str]:
    """The rows of one *family*, keyed without its prefix."""
    return {
        key[len(family) :]: value
        for key, value in table.items()
        if key.startswith(family)
    }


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
