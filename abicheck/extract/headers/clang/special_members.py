# SPDX-License-Identifier: Apache-2.0
"""Which special member operations a class offers, from a Clang AST record.

Clang writes an implicit member as a declaration only once something uses it,
so the clang backend's function records do not say that ``S b = a;`` compiles.
``definitionData`` does: ``simple`` marks an operation that is implicit and
not deleted. A default constructor has no such mark, so it is judged from the
fields ([class.default.ctor]/2) and stays unknown where they do not decide.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from .ast_inner import ast_inner

DECLARED, IMPLICIT, UNKNOWN = "declared", "implicit", "unknown"
DEFAULTED = "defaulted"

#: ``definitionData`` key -> the operation's name in a row.
_IMPLICIT = {
    "copyCtor": "copy",
    "moveCtor": "move",
    "copyAssign": "copy-assign",
    "moveAssign": "move-assign",
    "dtor": "destroy",
}


def _operation(member: Mapping[str, Any], record: str) -> str | None:
    """The special operation a declared *member* provides."""
    kind = member.get("kind")
    if kind == "CXXDestructorDecl":
        return "destroy"
    parameters = [
        p
        for p in ast_inner(member)
        if isinstance(p, dict) and p.get("kind") == "ParmVarDecl"
    ]
    required = [p for p in parameters if not p.get("init")]
    if kind == "CXXConstructorDecl" and not required:
        return "default"
    if len(required) > 1 or not parameters:
        return None
    constructs = kind == "CXXConstructorDecl"
    if not constructs and member.get("name") != "operator=":
        return None
    form = _transfer_form(parameters[0], record)
    return form if constructs or form is None else f"{form}-assign"


def _transfer_form(parameter: Mapping[str, Any], record: str) -> str | None:
    """``copy`` or ``move`` when *parameter* takes the class itself."""
    spelled = str((parameter.get("type") or {}).get("qualType") or "")
    named = spelled.replace("&", " ").replace("const ", " ").split()
    if not named or named[-1].rsplit("::", 1)[-1] != record:
        return None
    return "move" if spelled.endswith("&&") else "copy"


def _materialized_default(record: Mapping[str, Any]) -> str | None:
    """Clang's own word on the implicit default constructor, where it wrote one.

    Overload resolution declares an implicit constructor the first time the
    translation unit default-constructs the class and clears ``needsImplicit``.
    The class did not change, so the declaration answers the same question.
    """
    for member in ast_inner(record):
        if (
            isinstance(member, dict)
            and member.get("isImplicit")
            and member.get("kind") == "CXXConstructorDecl"
            and _operation(member, str(record.get("name"))) == "default"
        ):
            return str(member.get("explicitlyDefaulted") or "default")
    return None


def _implicit_default(
    record: Mapping[str, Any], known: Mapping[str, Mapping[str, str]]
) -> str | None:
    """How the implicit default constructor fares: ``None`` when deleted."""
    status = IMPLICIT
    if record.get("tagUsed") == "union" and (
        (record.get("definitionData") or {}).get("defaultCtor") or {}
    ).get("nonTrivial"):
        return None  # a variant member with a non-trivial one ([class.default.ctor]/2)
    parts = [
        (str((b.get("type") or {}).get("qualType")), False)
        for b in record.get("bases") or ()
    ]
    for field in ast_inner(record):
        if not isinstance(field, dict) or field.get("kind") != "FieldDecl":
            continue
        if field.get("hasInClassInitializer"):
            continue
        written = field.get("type") or {}
        spelled = str(written.get("desugaredQualType") or written.get("qualType") or "")
        if spelled.endswith("&"):
            return None
        parts.append((spelled, True))
    for spelled, is_field in parts:
        if spelled.endswith("*") or "(*" in spelled:
            continue
        element = spelled.partition("[")[0].strip()
        const = is_field and element.startswith("const ")
        element = element.removeprefix("const ").removeprefix("volatile ").strip()
        if element in _SCALARS:
            if const:
                return None
            continue
        # An instance is made as its template says.
        member = known.get(element) or known.get(element.partition("<")[0])
        if member is None or const or member.get("default", UNKNOWN) == UNKNOWN:
            status = UNKNOWN
    return status


def _members(record: Mapping[str, Any]) -> Iterator[tuple[str, Mapping[str, Any]]]:
    """The members of *record*, each with its access."""
    access = "private" if record.get("tagUsed") == "class" else "public"
    for member in ast_inner(record):
        if isinstance(member, dict):
            if member.get("kind") == "AccessSpecDecl":
                access = str(member.get("access") or access)
            elif not member.get("isImplicit"):
                yield access, member


def _usable_types(record: Mapping[str, Any]) -> Iterator[str]:
    """The types of what a caller, a derived class or a friend uses of *record*."""
    for access, member in _members(record):
        if member.get("kind") == "FriendDecl":
            yield from (_written(m) for m in ast_inner(member))
        elif access == "private":
            continue
        elif member.get("kind") == "CXXRecordDecl":
            yield from _usable_types(member)
        else:
            yield _written(member)


def _written(member: Any) -> str:
    type_ = member.get("type") if isinstance(member, dict) else None
    return str(type_.get("qualType") or "") if isinstance(type_, dict) else ""


def handed_out_classes(record: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The private member classes of *record* that a usable member names: ``auto``
    copies and destroys what the caller cannot name."""
    private = [
        member
        for access, member in _members(record)
        if access == "private"
        and member.get("kind") == "CXXRecordDecl"
        and member.get("completeDefinition")
        and member.get("name")
    ]
    if not private:
        return []
    words = {
        w for spelled in _usable_types(record) for w in re.findall(r"\w+", spelled)
    }
    return [member for member in private if member["name"] in words]


def own_constructors(record: Mapping[str, Any]) -> str:
    """What the constructors of *record* say about its being an aggregate
    ([dcl.init.aggr]/1), as an ``OWN_CONSTRUCTORS`` row states it."""
    inherited = False
    for member in ast_inner(record):
        if not isinstance(member, dict):
            continue
        kind = member.get("kind")
        if kind == "FunctionTemplateDecl":
            inner = (c for c in ast_inner(member) if isinstance(c, dict))
            if any(c.get("kind") == "CXXConstructorDecl" for c in inner):
                return "provided"
        elif kind == "UsingDecl":
            # Clang writes ``using B::B;`` in class S as ``B::S``.
            leaf = str(member.get("name") or "").rpartition("::")[2]
            inherited |= leaf == record.get("name")
        elif kind == "CXXConstructorDecl" and not member.get("isImplicit"):
            # ``S::S() = default;`` outside the class is a definition the library
            # provides, and the declaration in the class does not carry the mark.
            if not (
                member.get("explicitlyDefaulted") or member.get("explicitlyDeleted")
            ):
                return "provided"
    return "inherited" if inherited else ""


_SCALARS = frozenset(
    {
        "bool", "char", "signed char", "unsigned char", "wchar_t", "char8_t",
        "char16_t", "char32_t", "short", "unsigned short", "int", "unsigned int",
        "long", "unsigned long", "long long", "unsigned long long", "__int128",
        "unsigned __int128", "float", "double", "long double",
    }
)  # fmt: skip


def special_members(
    record: Mapping[str, Any], known: Mapping[str, Mapping[str, str]]
) -> dict[str, str]:
    """``{operation: how}`` of the operations a client may use on *record*.

    ``how`` is ``declared``, ``defaulted`` (declared ``= default`` and not
    deleted), ``implicit`` or ``unknown``; an operation that is
    deleted, not public or not there is left out. *known* holds the answers of
    the classes before it, by qualified name.
    """
    data = record.get("definitionData") or {}
    offered = {
        name: IMPLICIT
        for key, name in _IMPLICIT.items()
        if (data.get(key) or {}).get("simple")
    }
    default = data.get("defaultCtor") or {}
    written = _materialized_default(record)
    if written == "default":
        offered["default"] = IMPLICIT
    elif written is None and default.get("exists") and default.get("needsImplicit"):
        if (how := _implicit_default(record, known)) is not None:
            offered["default"] = how
    access = "private" if record.get("tagUsed") == "class" else "public"
    for member in ast_inner(record):
        if not isinstance(member, dict):
            continue
        if member.get("kind") == "AccessSpecDecl":
            access = str(member.get("access") or access)
        if (
            access != "public"
            or member.get("isImplicit")
            or member.get("explicitlyDeleted")
            or member.get("explicitlyDefaulted") == "deleted"
        ):
            continue
        if (operation := _operation(member, str(record.get("name")))) is not None:
            defaulted = member.get("explicitlyDefaulted") == "default"
            offered[operation] = DEFAULTED if defaulted else DECLARED
    # Overload resolution falls back to the copy where no move is declared.
    for move, copy, key in (
        ("move", "copy", "moveCtor"),
        ("move-assign", "copy-assign", "moveAssign"),
    ):
        if not (data.get(key) or {}).get("userDeclared") and copy in offered:
            offered.setdefault(move, offered[copy])
    return offered
