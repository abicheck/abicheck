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

"""Built-in record layout for the direct-clang L2 backend, from clang itself.

``-ast-dump=json`` carries no computed layout, and the optional LibTooling
companion (:mod:`.layout_tool`) is rarely installed, so a clang snapshot's
record sizes and offsets otherwise come only from DWARF backfill. GCC emits a
dynamic class without a key function in the TU, or a class template reached
only through ``extern template``, as a ``DW_AT_declaration`` stub, so those
records stayed without layout and ``type_size_changed`` /
``type_field_offset_changed`` went missing (known-gaps, 2026-11-04).

This module asks the same clang driver for the layout it computes: a probe
translation unit includes the headers and takes ``sizeof(::Name)`` of every
record the snapshot names, compiled with ``-Xclang -fdump-record-layouts``.
``-fdump-record-layouts-complete`` is deliberately not used: clang 18 crashes
in ``getASTRecordLayout`` on dependent class templates in libstdc++ headers.

A probe the compiler rejects (an incomplete, private nested or unnamed record)
just yields no layout for that record; clang still dumps every layout it did
compute, and those are exact. Output is the same per-record dict shape the
companion tool emits, so :func:`.layout_tool.apply_layout_facts` consumes it
and only ever fills a field that is still empty.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from ....model.specialization_spelling import split_top_level

#: Stand-alone layout entry header line.
_HEADER = "*** Dumping AST Record Layout"
_SIZE_RE = re.compile(r"sizeof=(\d+)")
_DSIZE_RE = re.compile(r"dsize=(\d+)")
_ALIGN_RE = re.compile(r"\balign=(\d+)")
#: ``  <offset> | <indent><text>`` where offset is ``N`` or ``N:a-b``.
_LINE_RE = re.compile(r"^\s*(\d+)(?::(\d+)-(\d+))?\s\|(\s+)(\S.*)$")
_EMPTY_TAG_RE = re.compile(r"\s+\(empty\)$")
#: A base subobject line (its ``(empty)`` tag already removed).
_BASE_RE = re.compile(
    r"^(?:class|struct|union)\s+(.+?)\s+"
    r"\((primary base|base|primary virtual base|virtual base)\)$"
)
_VPTR_RE = re.compile(r"^\((.+) vtable pointer\)$")
#: The tag keyword that opens an entry's record line (``struct ns::X``); in C a
#: typedef naming an unnamed struct prints as the bare typedef name, with none.
_RECORD_KEYWORD_RE = re.compile(r"^(?:class|struct|union)\s+")
#: An unnamed member aggregate (``union X::(anonymous at a.h:3:5)``) with no
#: field name after it: its members are members of the enclosing record. Clang
#: 23 qualifies a nested one by its unnamed parent
#: (``struct X::(anonymous union)::(anonymous at a.h:3:9)``), so only the last
#: parenthesized group is the member's own.
_ANON_MEMBER_RE = re.compile(
    r"^(?:class|struct|union)\s+.*\((?:anonymous|unnamed)\b[^()]*\)$"
)
_PROBE_NAMESPACE = "__abicheck_layout_probe"
_PROBE_RECORD = "__abicheck_record_"
_PROBE_FIELD = "__abicheck_target"
_PROBE_RECORD_RE = re.compile(rf"{_PROBE_NAMESPACE}::{_PROBE_RECORD}([0-9]+)")


def probeable_record_name(name: str) -> bool:
    """Whether ``sizeof(::name)`` can name the record unambiguously."""
    if not name or name.startswith("::"):
        return False
    lowered = name.lower()
    return not any(
        marker in lowered
        for marker in ("(anonymous", "(unnamed", "(lambda", "<lambda", "::(", " at ")
    )


def probe_source(include_lines: str, names: list[str], *, c_mode: bool = False) -> str:
    """The probe TU: the header includes plus one ``sizeof`` per record.

    C has no scope operator, and a record name there is either a tag
    (``struct P``) or a typedef (``typedef struct {...} P``), which the
    snapshot does not tell apart -- so a C probe names each record all three
    ways. The two that do not resolve are compile errors that cost nothing:
    clang still lays out the one that does.
    """
    if c_mode:
        body = "".join(
            f"static const unsigned long __abicheck_layout_{i}_{j} = sizeof({spelled});\n"
            for i, n in enumerate(names)
            for j, spelled in enumerate((f"struct {n}", f"union {n}", n))
        )
        return f"{include_lines}{body}"
    body = "".join(
        f"constexpr unsigned long __abicheck_layout_{i} = sizeof(::{n});\n"
        for i, n in enumerate(names)
    )
    # Clang can print an enumerator or type alias in a specialization layout
    # where the snapshot uses a numeric cast or desugared type. The wrapper
    # associates both spellings without interpreting either.
    wrappers = "".join(
        f"struct {_PROBE_RECORD}{i} {{ ::{n} {_PROBE_FIELD}; }};\n"
        f"constexpr unsigned long __abicheck_record_size_{i} = "
        f"sizeof({_PROBE_RECORD}{i});\n"
        for i, n in enumerate(names)
        if "<" in n
    )
    return f"{include_lines}namespace {_PROBE_NAMESPACE} {{\n{body}{wrappers}}}\n"


def _field_name(text: str) -> str | None:
    tokens = text.split()
    if len(tokens) < 2:
        return None
    name = tokens[-1]
    return name if re.fullmatch(r"[A-Za-z_]\w*", name) else None


def _parse_entry(lines: list[str]) -> dict[str, Any] | None:
    record: dict[str, Any] | None = None
    member_indent: int | None = None
    # Indents whose lines are the record's own members: its direct member
    # indent, then -- while inside one -- the member indent of each unnamed
    # member aggregate, whose fields castxml and the clang AST both flatten
    # into the record. A stack, so a later by-value member's own members at
    # the same depth are not read as the record's.
    member_indents: list[int] = []
    anon_parent: int | None = None
    fields: list[dict[str, Any]] = []
    bases: list[dict[str, Any]] = []
    vptr: int | None = None
    sizes: dict[str, int] = {}
    for line in lines:
        if "sizeof=" in line or "align=" in line:
            for key, rx in (
                ("size", _SIZE_RE),
                ("dsize", _DSIZE_RE),
                ("align", _ALIGN_RE),
            ):
                m = rx.search(line)
                if m and key not in sizes:
                    sizes[key] = int(m.group(1))
            continue
        m = _LINE_RE.match(line)
        if m is None:
            continue
        byte_off, bit_start, bit_end, indent, text = m.groups()
        offset_bits = int(byte_off) * 8 + int(bit_start or 0)
        if record is None:
            # ``struct Tag (empty)`` names ``Tag``; ``T`` (C typedef) names ``T``.
            record_name = _EMPTY_TAG_RE.sub(
                "", _RECORD_KEYWORD_RE.sub("", text.strip())
            )
            record = {"qualified_name": record_name.strip()}
            continue
        depth = len(indent)
        if member_indent is None:
            member_indent = depth
            member_indents.append(depth)
        if anon_parent is not None:
            # First line after an unnamed member aggregate: its members'
            # indent, when it is deeper (an empty one has no members).
            if depth > anon_parent:
                member_indents.append(depth)
            anon_parent = None
        while len(member_indents) > 1 and depth < member_indents[-1]:
            member_indents.pop()
        if depth != member_indents[-1]:
            continue  # a nested base's or by-value member's own members
        # clang tags an empty base or by-value member ``(empty)`` after it.
        text = _EMPTY_TAG_RE.sub("", text.strip())
        if depth == member_indent:
            vm = _VPTR_RE.match(text)
            if vm is not None:
                vptr = offset_bits if vptr is None else vptr
                continue
            bm = _BASE_RE.match(text)
            if bm is not None:
                bases.append(
                    {
                        "name": bm.group(1).strip(),
                        "offset_bits": offset_bits,
                        "is_virtual": "virtual" in bm.group(2),
                    }
                )
                continue
        if _ANON_MEMBER_RE.match(text):
            anon_parent = depth
            continue
        name = _field_name(text)
        if name is not None:
            declared = text[: -len(name)].strip()
            field = {"name": name, "offset_bits": offset_bits, "type": declared}
            if bit_end is not None:
                field["bitfield_bits"] = int(bit_end) - int(bit_start) + 1
            fields.append(field)
    if record is None or "size" not in sizes:
        return None
    record["size_bits"] = sizes["size"] * 8
    if "align" in sizes:
        record["alignment_bits"] = sizes["align"] * 8
    if "dsize" in sizes:
        record["data_size_bits"] = sizes["dsize"] * 8
    if vptr is not None:
        record["vptr_offset_bits"] = vptr
    record["fields"] = fields
    record["bases"] = bases
    return record


def _probe_member_name(lines: list[str]) -> str | None:
    # The wrapper's only direct member comes immediately after the record.
    rows = (m for line in lines if (m := _LINE_RE.match(line)) is not None)
    next(rows, None)
    member = next(rows, None)
    if member is None or member[1] != "0" or member[2] is not None:
        return None
    text = _EMPTY_TAG_RE.sub("", member[5].strip())
    tag = _RECORD_KEYWORD_RE.match(text)
    suffix = f" {_PROBE_FIELD}"
    if tag is None or not text.endswith(suffix):
        return None
    return text[tag.end() : -len(suffix)]


def parse_record_layout_dump(
    text: str, probe_names: Sequence[str] = ()
) -> list[dict[str, Any]]:
    """Parse ``-fdump-record-layouts`` stdout into per-record layout facts.

    Records clang laid out more than once keep the first entry. A generated
    wrapper only associates the requested spelling with an unambiguous
    standalone record. Its own layout is never returned.
    """
    records: dict[str, dict[str, Any]] = {}
    ambiguous: set[str] = set()
    probe_requests = {str(i): name for i, name in enumerate(probe_names)}
    probe_targets: dict[str, set[str]] = {}
    chunks = text.split(_HEADER)
    for chunk in chunks[1:]:
        lines = chunk.splitlines()
        entry = _parse_entry(lines)
        if entry is None:
            continue
        name = entry["qualified_name"]
        if probe := _PROBE_RECORD_RE.fullmatch(name):
            request = probe_requests.get(probe[1])
            if request is not None and (member := _probe_member_name(lines)):
                probe_targets.setdefault(request, set()).add(member)
        else:
            if records.setdefault(name, entry) != entry:
                ambiguous.add(name)

    for name, targets in probe_targets.items():
        if len(targets) != 1:
            continue
        target = next(iter(targets))
        if target in records and target not in ambiguous and name not in records:
            records[target].setdefault("probe_aliases", []).append(name)
    return list(records.values())


def normalized_record_name(name: str) -> str:
    """Spelling-insensitive key: whitespace dropped, ``class``/``struct`` tags removed."""
    return re.sub(r"\s+", "", re.sub(r"\b(?:class|struct|union|enum)\s+", "", name))


def unscoped_record_name(name: str) -> str:
    """Last-resort key with every scope qualifier dropped, inside template
    arguments too: newer clang prints an explicit instantiation's arguments
    as written (``B<task::tag>``) where the AST spelling is canonical
    (``B<lib::task::tag>``). Used only for a match unique on both sides."""
    return re.sub(r"\b\w+::", "", normalized_record_name(name))


def _split_specialization(name: str) -> tuple[str, list[str]] | None:
    """``(head including '<', arguments)`` of normalized *name*'s own
    trailing template argument list, or ``None``."""
    key = normalized_record_name(name)
    if not key.endswith(">"):
        return None
    depth = 0
    for i in range(len(key) - 1, -1, -1):
        depth += {">": 1, "<": -1}.get(key[i], 0)
        if depth == 0:
            break
    else:
        return None
    head, body = key[: i + 1], key[i + 1 : -1]
    args, depth, start = [], 0, 0
    for j, c in enumerate(body):
        depth += {"<": 1, "(": 1, ">": -1, ")": -1}.get(c, 0)
        if c == "," and depth == 0:
            args.append(body[start:j])
            start = j + 1
    args.append(body[start:])
    return head, args


_OWN_PARAM = re.compile(r"type-param-(\d+)(?![-\d])")


def proven_default_elisions(name: str, defaults: dict[str, Any] | None) -> list[str]:
    """The :func:`default_elided_names` of *name* whose dropped arguments are
    exactly the template's declared defaults (``cxx_template_defaults``),
    longest first, stopping at the first that is not proven. Without that
    proof ``Box<double>`` could be another specialization's elision
    (``Box<double, long>`` when *name* is ``Box<double, int>``).
    """
    split = _split_specialization(name)
    if split is None or not defaults:
        return []
    head, args = split
    row = defaults.get(f"class {head[:-1]}")
    if not isinstance(row, (list, tuple)) or len(row) != len(args):
        return []
    out = []
    for n in range(len(args) - 1, -1, -1):
        default = row[n]
        if not isinstance(default, str):
            break
        # clang spells a default as written, relative to the template's
        # scope (``minkowski_distance<T>`` inside ``mylib``): resolve its own
        # leading name innermost scope first, *before* substituting, so a
        # substituted argument (``a::Tag``) is never scope-prefixed.
        scope = split_top_level(head[:-1], "::")[:-1]
        written = default.strip()
        forms = [written]
        if not _OWN_PARAM.match(written):
            forms += [
                "::".join([*scope[:k], written]) for k in range(1, len(scope) + 1)
            ]
        candidates: set[str] = set()
        for form in forms:
            spelled = _OWN_PARAM.sub(
                lambda m: args[int(m.group(1))] if int(m.group(1)) < n else "\0", form
            )
            if "\0" in spelled or "type-param" in spelled:
                candidates = set()
                break
            candidates.add(normalized_record_name(spelled))
        if args[n] not in candidates:
            break
        out.append(f"{head}{','.join(args[:n])}>")
    return out


def default_elided_names(name: str) -> list[str]:
    """Normalized spellings of record *name* with 1..n trailing template
    arguments of its own argument list dropped, longest first.

    ``-fdump-record-layouts`` prints a specialization with its defaulted
    trailing arguments elided (``descriptor<double>`` for
    ``descriptor<double, minkowski_distance<double>>``), while the AST names
    every argument. The caller accepts such a key only when it is unique on
    both sides, so an elided spelling never captures another record.
    """
    split = _split_specialization(name)
    if split is None:
        return []
    head, args = split
    return [f"{head}{','.join(args[:n])}>" for n in range(len(args) - 1, -1, -1)]
