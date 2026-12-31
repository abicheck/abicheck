# SPDX-License-Identifier: Apache-2.0
"""Complete the class-template specializations the public headers only name.

``int f(Vec<int> *);`` names ``Vec<int>`` without instantiating it, so CastXML
writes the specialization ``incomplete="1"``: no field, base or vtable. Its
definition is in the header all the same, and a client that dereferences the
pointer compiles that layout into itself. Read as an opaque handle, a moved
field compared as ``NO_CHANGE``, and the opaque-handle rule discarded the same
change where DWARF had reported it.

The fix asks the compiler. After a parse that leaves such records, CastXML runs
again with one ``_Static_assert(sizeof(X) > 0, "")`` per record appended to the
driver file, which is what a client's first dereference does: it instantiates
the class and nothing else (no member body). The assertion declares nothing, so
the document gains the records and no other element.

A specialization that cannot be completed stays incomplete. The compiler
rejects a template that is only declared, a private one, or one whose
instantiation is ill-formed; the driver line each error names is dropped and
the rest is tried again. A completed record can name further specializations,
so the pass repeats until it finds none it follows
(:mod:`..specialization_nesting`), within :data:`_MAX_ROUNDS`.

Only templates from the scanned headers' own directories take part. The layout
of a dependency's template (``std::vector<int> *``) belongs to that dependency.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from xml.etree.ElementTree import Element

from ....errors import SnapshotError
from ....storage.ast_handoff import current_ast_handoff
from ...castxml_header_compat import AGGREGATE_DIR_PREFIX
from ..specialization_nesting import CompletedNames, followed_names

__all__ = [
    "complete_named_specializations",
    "complete_specializations",
    "incomplete_specializations",
]

log = logging.getLogger(__name__)

#: CastXML reruns allowed per header set, rejected-line retries included.
_MAX_ROUNDS = 6

_RECORD_TAGS = frozenset({"Struct", "Class", "Union"})
_DRIVER_LINE = re.compile(
    re.escape(AGGREGATE_DIR_PREFIX) + r"[^\s:]*?aggregate\.hpp:(\d+):"
)


#: What clang prints for an entity without a name: ``(lambda at f.h:3:5)``,
#: ``(anonymous namespace)``, ``(unnamed struct at ...)``. Any other parenthesis
#: belongs to a template argument, as in ``Slot<int (*)(int)>``.
_UNSPELLABLE = re.compile(r"\((?:lambda|anonymous|unnamed)\b|`")


def _local_file_ids(root: Element, headers: Iterable[Path]) -> frozenset[str]:
    directories = tuple(
        {
            (real if os.path.isdir(real) else os.path.dirname(real)).rstrip(os.sep)
            + os.sep
            for real in map(os.path.realpath, headers)
        }
    )
    return frozenset(
        el.get("id", "")
        for el in root.iter("File")
        if os.path.realpath(el.get("name") or "").startswith(directories)
    )


def _spelling(el: Element, by_id: dict[str, Element]) -> str | None:
    """The global qualified spelling of *el*, ``None`` where it has none."""
    parts: list[str] = []
    node: Element | None = el
    while node is not None:
        name = node.get("name", "")
        if node.tag == "Namespace" and name == "::":
            # clang prints ``decltype(nullptr)`` by a name that only <cstddef>
            # declares.
            return "::" + "::".join(reversed(parts)).replace(
                "std::nullptr_t", "decltype(nullptr)"
            )
        # A closure, an unnamed scope or a function-local class has no spelling
        # another declaration can use.
        if (
            node.tag not in _RECORD_TAGS | {"Namespace"}
            or not name
            or _UNSPELLABLE.search(name)
            or node.get("access") in {"private", "protected"}
        ):
            return None
        parts.append(name)
        node = by_id.get(node.get("context", ""))
    return None


def incomplete_specializations(
    root: Element, headers: Iterable[Path]
) -> tuple[str, ...]:
    """Spellings of the scanned headers' specializations *root* leaves incomplete.

    A member class of a specialization (``Vec<int>::Node``) counts: naming it
    instantiates the enclosing class, not the member.
    """
    return _specializations(root, headers, incomplete=True)


def complete_specializations(root: Element, headers: Iterable[Path]) -> tuple[str, ...]:
    """The same for those *root* has complete."""
    return _specializations(root, headers, incomplete=False)


def _specializations(
    root: Element, headers: Iterable[Path], *, incomplete: bool
) -> tuple[str, ...]:
    pending = [
        el
        for tag in sorted(_RECORD_TAGS)
        for el in root.iterfind(tag)
        if (el.get("incomplete") == "1") is incomplete
    ]
    if not pending:
        return ()
    local = _local_file_ids(root, headers)
    by_id = {el.get("id", ""): el for el in root if el.get("id")}
    spelled = {
        text
        for el in pending
        if el.get("file") in local
        and (text := _spelling(el, by_id)) is not None
        and "<" in text
    }
    return tuple(sorted(spelled))


def _rejected(error: SnapshotError, first_line: int, count: int) -> set[int]:
    """Indexes of the appended lines *error*'s compiler output names."""
    text = str(getattr(error, "stderr", None) or error)
    named = {int(line) - first_line for line in _DRIVER_LINE.findall(text)}
    return {index for index in named if 0 <= index < count}


def complete_named_specializations(
    root: Element,
    headers: list[Path],
    out_xml: Path,
    attempt: Callable[..., Element],
    accepted_out: list[str] | None = None,
) -> Element:
    """*root*, or a rerun of the same parse with named specializations complete.

    *attempt* is the backend's own CastXML run with every input bound except
    the output path and ``completions``. The document at *out_xml* is replaced
    together with the returned root, so the cache stores what was returned.
    *accepted_out* receives the names this completed.
    """
    accepted: tuple[str, ...] = ()
    refused: set[str] = set()
    # The driver file holds the preamble include, then one line per header.
    first_line = len(headers) + 2
    trial_xml = out_xml.with_suffix(".completed.xml")
    # The header graph's clang, which runs beside this parse.
    graph = current_ast_handoff()
    try:
        for _ in range(_MAX_ROUNDS):
            found = [
                name
                for name in followed_names(
                    incomplete_specializations(root, headers),
                    first_parse=not accepted,
                )
                if name not in refused and name not in accepted
            ]
            if not found:
                break
            wanted = (*accepted, *found)
            if graph is not None:
                graph.completing(headers)
            lines = tuple(
                f'_Static_assert(sizeof({name}) > 0, "");\n' for name in wanted
            )
            try:
                completed = attempt(trial_xml, completions=lines)
            except SnapshotError as error:
                rejected = _rejected(error, first_line, len(wanted))
                if not rejected:
                    log.debug("specialization completion stopped: %s", error)
                    break
                refused.update(wanted[index] for index in rejected)
                accepted = tuple(n for n in accepted if n not in refused)
                # Rerun with what is left, even when it only repeats *found*.
                continue
            accepted = wanted
            root = completed
            os.replace(trial_xml, out_xml)
            if graph is not None:
                # A later round seldom adds a name. When one does, the join
                # parses again with it.
                graph.completed(
                    CompletedNames(accepted, complete_specializations(root, headers))
                )
    finally:
        if graph is not None:
            graph.completed()
        trial_xml.unlink(missing_ok=True)
    if accepted_out is not None:
        accepted_out.extend(accepted)
    return root
