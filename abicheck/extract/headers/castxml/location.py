# Copyright 2026 Nikolay Petrov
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

"""Source-location and built-in-origin resolution for the castxml backend.

Every function here takes a :class:`~.context.CastxmlParserContext`
explicitly rather than reading it off ``self`` — the D9 "entity modules ...
using shared context" shape, applied to the location-resolution
responsibility rather than a specific entity kind, since ``is_builtin_element``/
``source_location`` are read by more than one entity's parsing (functions,
variables, records, enums today; only enums have moved out of
``dumper_castxml.py`` so far).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element

from ....model import AccessLevel, ScopeOrigin, Visibility
from ....model.cc_attributes import UNAVAILABLE_ATTRIBUTE
from ....model.export_index import ExportMatch
from ....model.header_surface_inputs import ExportLookup
from ....name_classification import strip_anonymous_type_location
from ...castxml_header_compat import PREAMBLE_FILENAME
from ...declaration_provenance import (
    _is_bare_system_dir,
    _matches_any_dir,
    classify_origin,
    header_from_location,
    is_system_header,
)
from ...path_aliases import source_header_alias_segments
from ..clang.explicit_specifier import converter_source_explicit
from .context import CastxmlParserContext, HandedOutScope


def is_builtin_element(ctx: CastxmlParserContext, el: Element) -> bool:
    """Return True if element originates from a compiler built-in pseudo-file.

    Real castxml output: elements carry a ``file`` attribute (e.g. ``file="f0"``)
    pointing directly to a ``File`` element in the id-map — NOT via a separate
    ``Location`` element.  The compound ``location`` attribute (``"f0:0"``) is
    informational only and is NOT a map key.

    Known built-in file names emitted by castxml:
    - ``<builtin>``       (clang/castxml built-in declarations)
    - ``<built-in>``      (older castxml / GCC)
    - ``<command-line>``  (preprocessor command-line defines)

    plus abicheck's own castxml compatibility preamble, written to a file of
    the reserved basename ``castxml_header_compat.PREAMBLE_FILENAME``.
    """
    file_id = el.get("file", "")
    if not file_id:
        return False
    file_el = ctx.id_map.get(file_id)
    if file_el is None:
        return False
    fname = file_el.get("name", "")
    if fname in ("<builtin>", "<built-in>", "<command-line>"):
        return True
    # abicheck's own compatibility preamble (extract/castxml_header_compat.py).
    return fname.replace("\\", "/").rsplit("/", 1)[-1] == PREAMBLE_FILENAME


def source_location(ctx: CastxmlParserContext, el: Any) -> str | None:
    """Resolve a declaration's ``file:line`` source location.

    Mirrors the function-parsing path: castxml emits the location either
    directly as ``file``/``line`` attributes or as a ``location`` id
    referencing a ``Location`` element. Returns ``None`` when neither is
    present. Used to populate provenance (``source_header``/``origin``)
    on records, variables, and enums (ADR-015 v6).
    """
    file_id = el.get("file", "")
    line = el.get("line", "")
    if not (file_id and line):
        loc_id = el.get("location", "")
        loc_el = ctx.id_map.get(loc_id) if loc_id else None
        if loc_el is not None:
            file_id = loc_el.get("file", "")
            line = loc_el.get("line", "")
    file_el = ctx.id_map.get(file_id) if file_id else None
    fname = file_el.get("name", "") if file_el is not None else ""
    return f"{fname}:{line}" if fname and line else None


def optional_int_attr(el: Any, attr: str) -> int | None:
    raw = el.get(attr)
    return int(raw) if raw and raw.isdigit() else None


def deprecation_marker(el: Element) -> str | None:
    """Deprecation message for *el*, or ``None`` if not deprecated.

    castxml's ``GetDeclAttributes`` (``Output.cxx``) always adds a bare
    ``"deprecated"`` token to the compound ``attributes`` string when
    ``DeprecatedAttr`` is present, but only emits the dedicated
    ``deprecation="..."`` XML attribute when the attribute carries a
    non-empty message. A BARE ``[[deprecated]]``/
    ``__attribute__((deprecated))`` (no message) therefore has NO
    ``deprecation`` attribute at all — reading only ``el.get("deprecation")``
    missed every messageless deprecation (Codex review, PR #582, confirmed
    against castxml's own source). Falls back to ``""`` (deprecated, no
    message) when the bare token is present in ``attributes`` instead.
    """
    msg = el.get("deprecation")
    if msg is not None:
        return msg
    if re.search(r"\bdeprecated\b", el.get("attributes", "")):
        return ""
    return None


_CONTRACT_ATTRIBUTE_BASES = frozenset(
    {
        "noreturn",
        "nonnull",
        "returns_nonnull",
        "malloc",
        "format",
        "format_arg",
        "alloc_size",
        "alloc_align",
        "warn_unused_result",
        "sentinel",
        "const",
        "pure",
        UNAVAILABLE_ATTRIBUTE,
        # calling-convention selections — a flip is an ABI change on the
        # affected targets, reported via the contract-attribute kinds.
        "cdecl",
        "stdcall",
        "fastcall",
        "thiscall",
        "regparm",
        "ms_abi",
        "sysv_abi",
        "vectorcall",
    }
)


def contract_attributes(attributes: str) -> list[str]:
    """Filter a castxml ``attributes`` string down to contract attributes.

    Returns normalized, sorted tokens with any ``gnu:``/``gnu::`` namespace
    prefix stripped and argument lists preserved (``nonnull(1)``). Tokens not
    in the known contract set (``noexcept``, ``final``, …) are ignored.

    Read by function and typedef parsing alike (Codex review, PR #940) —
    the same "shared across entity kinds" rule as ``deprecation_marker``
    above, moved here rather than duplicated or left importable only from
    the still-flat, unmigrated ``dumper_castxml_typedefs.py`` sibling
    module ``abicheck/extract/AGENTS.md`` says a migrated entity module
    must not reach into.
    """
    tokens: set[str] = set()
    for raw in attributes.split():
        token = raw
        for prefix in ("gnu::", "gnu:", "__"):
            if token.startswith(prefix):
                token = token[len(prefix) :]
        token = token.strip("_")
        base = token.split("(", 1)[0]
        if base in _CONTRACT_ATTRIBUTE_BASES:
            tokens.add(token)
    return sorted(tokens)


def source_line_has_explicit(
    ctx: CastxmlParserContext,
    loc_el: Element | None,
    declaration_el: Element | None = None,
) -> bool | None:
    """Fallback for castxml Converter nodes that omit explicit="1"."""
    if loc_el is not None:
        file_id = loc_el.get("file", "")
        line_raw = loc_el.get("line", "")
    elif declaration_el is not None:
        file_id = declaration_el.get("file", "")
        line_raw = declaration_el.get("line", "")
    else:
        return None
    file_el = ctx.id_map.get(file_id)
    if file_el is None:
        return None
    fname = file_el.get("name", "")
    if not fname or not line_raw:
        return None
    try:
        line_no = int(line_raw)
        lines = ctx.source_lines_cache.get(fname)
        if lines is None:
            lines = Path(fname).read_text(encoding="utf-8").splitlines()
            ctx.source_lines_cache[fname] = lines
    except (OSError, UnicodeDecodeError, ValueError, IndexError):
        return None
    if not 1 <= line_no <= len(lines):
        return None
    start = max(0, line_no - 4)
    return converter_source_explicit(
        lines[start : line_no - 1], lines[line_no - 1], begins_file=start == 0
    )


def qualified_name(ctx: CastxmlParserContext, el: Any) -> str:
    """Namespace/class-qualified name by walking ``context`` (bare name for a
    global; stops at ``"::"``). Segments are stripped via
    :func:`~abicheck.name_classification.strip_anonymous_type_location`,
    matching :func:`~.type_resolution.qualified_type_name`.

    Read by more than one entity kind's parsing (functions, constants,
    typedefs today), so it lives here rather than in ``functions.py`` — the
    same "shared across entity kinds" rule this module's own docstring
    states for ``is_builtin_element``/``source_location``.
    """
    parts = [strip_anonymous_type_location(el.get("name", ""))]
    ctx_id = el.get("context", "")
    seen: set[str] = set()
    while ctx_id and ctx_id not in seen:
        seen.add(ctx_id)
        parent = ctx.id_map.get(ctx_id)
        if parent is None:
            break
        cname = strip_anonymous_type_location(parent.get("name", ""))
        if cname and cname != "::":
            parts.append(cname)
        ctx_id = parent.get("context", "")
    return "::".join(reversed(parts))


def enclosing_class_qualified_name(ctx: CastxmlParserContext, el: Element) -> str:
    """Fully-qualified (``ns::Outer::Class``) name of the class/struct/
    union enclosing a Constructor/Destructor element *el*.

    Distinct from calling ``qualified_name(ctx, el)`` directly on *el*: a
    Constructor/Destructor's own bare ``name`` attribute already equals
    the class's own leaf name, so walking from *el* itself would count
    that leaf twice (``Foo::Foo`` instead of ``ns::Foo``). Walking from
    *el*'s ``context`` (the class element) instead starts one level up,
    at the class's own name.
    """
    class_el = ctx.resolve(el.get("context", ""))
    if class_el is None:
        return el.get("name", "")
    return qualified_name(ctx, class_el)


def decl_is_public(ctx: CastxmlParserContext, el: Any) -> bool:
    """True if *el*'s declaring header classifies as a public header.

    Uses the shared provenance segment matcher (suffix/basename/public-dir
    containment), so build-prefixed paths and umbrella-included public
    headers match while system/private headers do not. Read by more than
    one entity kind's parsing (functions, variables/constants, typedefs
    today), same as :func:`qualified_name` above.
    """
    sh = header_from_location(source_location(ctx, el))
    if not sh:
        return False
    return (
        classify_origin(
            sh,
            ctx.pub_header_segs,
            ctx.pub_dir_segs,
            have_public_set=ctx.have_public_set,
        )
        == ScopeOrigin.PUBLIC_HEADER
    )


def decl_is_system_dependency(ctx: CastxmlParserContext, el: Any) -> bool:
    """True if *el* is declared in a toolchain/system header that is not part
    of the public set -- provably a dependency, not the library's own code.

    Needs a public-header set: without one, a library installed under a
    system prefix (``/usr/include/mylib/``) reads as a system header too, so
    provenance is unknown and nothing is a dependency. For the same reason a
    header sharing a directory with a declared public header
    (``/usr/include/mylib/detail.h`` beside ``-H /usr/include/mylib/api.h``)
    is the library's own, unless that directory is a bare system root
    (``/usr/include`` itself). A declaration with no location, or in a
    project header, is never one.
    """
    sh = header_from_location(source_location(ctx, el))
    if not (ctx.have_public_set and sh and is_system_header(sh)):
        return False
    return not decl_is_public(ctx, el) and not _beside_a_public_header(ctx, sh)


def _beside_a_public_header(ctx: CastxmlParserContext, header: str) -> bool:
    # Asked once per declaration, about a few hundred headers: the answer
    # depends only on the header and the public set, so both are memoized.
    if ctx.owned_dirs is None or ctx.owned_dirs[0] is not ctx.pub_header_segs:
        ctx.owned_dirs = (
            ctx.pub_header_segs,
            [
                p[:-1]
                for p in ctx.pub_header_segs
                if len(p) > 1 and not _is_bare_system_dir(p[:-1])
            ],
        )
        ctx.beside_public_cache.clear()
    hit = ctx.beside_public_cache.get(header)
    if hit is not None:
        return hit
    owned = ctx.owned_dirs[1]
    # Alias-aware both ways, as classify_origin is: the public set already
    # carries each root's canonical spelling, and the header contributes its
    # own, so a symlinked install (/usr/include/mylib -> /opt/mylib/include)
    # still meets its public header.
    found = any(
        _matches_any_dir(spelling, owned)
        for spelling in source_header_alias_segments(header)
    )
    ctx.beside_public_cache[header] = found
    return found


def visibility(ctx: CastxmlParserContext, mangled: str, name: str = "") -> Visibility:
    """The export-table visibility of a declaration castxml spelled *mangled*:
    the shared binding rule (``extract/header_binding.py``, ADR-097) with no
    header-evidence fallback."""
    from ...header_binding import export_visibility

    return export_visibility(
        ExportLookup((mangled,) if mangled else (), name), ctx.exports
    )


def export_match(
    ctx: CastxmlParserContext,
    mangled: str,
    name: str = "",
    linker_spelling: str | None = None,
) -> ExportMatch | None:
    """The tiered export lookup of the shared binding rule: ``None`` for a
    header-only dump. *linker_spelling* is the spelling the declaration is
    recorded under when a C-linkage rewrite made it differ from *mangled*;
    its bare-name hit is then that spelling's own hit."""
    from ...header_binding import bind_export

    lookup = ExportLookup((mangled,) if mangled else (), name, linker_spelling)
    return bind_export(lookup, ctx.exports).exported


def access_level(el: Element) -> AccessLevel:
    """Map a castxml ``access`` attribute to :class:`AccessLevel`.

    Pure function over a single element's ``access`` attribute; read by
    every entity kind that carries member/declaration access (functions,
    fields today).
    """
    raw = el.get("access", "public")
    if raw == "protected":
        return AccessLevel.PROTECTED
    if raw == "private":
        return AccessLevel.PRIVATE
    return AccessLevel.PUBLIC


_RECORD_TAGS = ("Class", "Struct", "Union")


def _mentioned_types(ctx: CastxmlParserContext, el: Element) -> set[str]:
    """The classes and typedefs *el*'s own type is made of, by id."""
    found: set[str] = set()
    pending = [el]
    while pending:
        node = pending.pop()
        attributes = [node.get(key, "") for key in ("type", "returns", "basetype")]
        attributes += [a.get("type", "") for a in node.findall("Argument")]
        for reference in attributes:
            # A qualified type's id is its target's with the qualifiers after it.
            target = ctx.id_map.get(reference)
            if target is None:
                target = ctx.id_map.get(reference.rstrip("crv"))
            ident = target.get("id", "") if target is not None else ""
            if target is not None and ident not in found:
                found.add(ident)
                if target.tag not in _RECORD_TAGS:
                    pending.append(target)
    return found


def _offers(ctx: CastxmlParserContext, scope: Element) -> HandedOutScope:
    """What a caller, or a friend, can get from *scope*'s own members. Read once:
    every private class of a library asks about the same friends."""
    ident = scope.get("id", "")
    known = ctx.handed_out_scopes.get(ident)
    if known is not None:
        return known
    records: list[Element] = []
    mentioned: set[str] = set()
    references = scope.get("members", "").split()
    references += scope.get("befriending", "").split()
    for member in map(ctx.id_map.get, references):
        # An element without children is false, so only None is tested.
        if member is None or access_level(member) is AccessLevel.PRIVATE:
            continue
        if member.tag in _RECORD_TAGS:
            records.append(member)
        else:
            mentioned |= _mentioned_types(ctx, member)
    # An instance names its arguments and links to none of them.
    names = {ctx.id_map[m].get("name", "") for m in mentioned}
    instances = "\n".join(sorted(n for n in names if "<" in n))
    found = HandedOutScope(tuple(records), frozenset(mentioned), instances)
    ctx.handed_out_scopes[ident] = found
    return found


def _handed_out(ctx: CastxmlParserContext, private: Element) -> bool:
    """Whether a member a caller may use, or a friend, gives it an object, a
    reference or another name of the *private* member class: ``auto`` then
    copies and destroys what the caller cannot name."""
    ident, leaf = private.get("id", ""), private.get("name", "")
    if ident in ctx.handed_out_cache:
        return ctx.handed_out_cache[ident]
    named = re.compile(rf"\b{re.escape(leaf)}\b")
    pending = [ctx.id_map.get(private.get("context", ""))]
    seen: set[str] = set()  # two classes can be friends of each other
    answer = False
    while pending and not answer:
        scope = pending.pop()
        if scope is None or scope.get("id", "") in seen:
            continue
        seen.add(scope.get("id", ""))
        offers = _offers(ctx, scope)
        pending += offers.records
        answer = ident in offers.mentioned or bool(
            offers.instances and named.search(offers.instances)
        )
    ctx.handed_out_cache[ident] = answer
    return answer


def in_private_class(ctx: CastxmlParserContext, el: Element) -> bool:
    """Whether *el* is a member of a class only another class's members use."""
    owner = ctx.id_map.get(el.get("context", ""))
    while owner is not None and owner.tag in _RECORD_TAGS:
        if access_level(owner) is AccessLevel.PRIVATE:
            return not _handed_out(ctx, owner)
        owner = ctx.id_map.get(owner.get("context", ""))
    return False
