# SPDX-License-Identifier: Apache-2.0
"""Complete the class-template specializations the headers only name.

``int f(Box<int> *);`` names ``Box<int>`` without instantiating it, so the AST
holds no fields for it. Its definition is in the header, and a client that
dereferences the pointer compiles that layout into itself. This is the clang
side of ``extract/headers/castxml/specialization_completion``: clang parses the
aggregate again with one ``static_assert(sizeof(X) > 0)`` per such
specialization, which instantiates the class and declares nothing.

An assertion clang rejects (a private template, an ill-formed instantiation) is
dropped and the rest is tried again. Only templates from the scanned headers'
own directories take part.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ....storage.cache_integrity import evict_with_derived
from ....storage.derived_ast import carries_superseded_ast
from ..ast_config import clang_aggregate_text
from ..completion_rejections import rejected_driver_lines
from ..specialization_nesting import CompletedNames, followed_names
from .ast_inner import ast_inner
from .context import node_file
from .explicit_specialization_records import SpecializationContext
from .template_param_indexes import build_template_param_indexes

__all__ = [
    "Completion",
    "dropped_uncompleted",
    "named_specializations",
    "parse_completed",
    "uncompleted_names",
]

log = logging.getLogger(__name__)

#: Clang reruns allowed per header set, rejected-line retries included.
_MAX_ROUNDS = 6

_SPECIALIZATION = "ClassTemplateSpecializationDecl"
_PARTIAL = "ClassTemplatePartialSpecializationDecl"

#: A closure or an unnamed type has no spelling another declaration can use. An
#: enumerator argument does: ``Q<E(1)>``.
_UNSPELLABLE = re.compile(r"`|\((?:lambda|unnamed|anonymous)")

_Node = dict[str, Any]
_Finished = subprocess.CompletedProcess[str]
_Candidate = tuple[_Node, tuple[str, ...]]


def _children(node: _Node, access: str) -> Iterator[tuple[_Node, str]]:
    """The declarations of a scope with the access each one has."""
    for child in ast_inner(node):
        if not isinstance(child, dict):
            continue
        if child.get("kind") == "AccessSpecDecl":
            access = str(child.get("access") or access)
        else:
            yield child, access


def _incomplete(root: _Node) -> list[_Candidate]:
    """Specializations without a definition whose template has one."""
    found: list[_Candidate] = []
    complete: set[str] = set()
    partials: set[tuple[str, ...]] = set()
    defined: set[tuple[str, ...]] = set()
    stack: list[tuple[_Node, tuple[str, ...], str]] = [(root, (), "public")]
    while stack:
        scope_node, scope, default = stack.pop()
        for node, access in _children(scope_node, default):
            kind, name = node.get("kind"), str(node.get("name") or "")
            if kind == "LinkageSpecDecl":
                stack.append((node, scope, "public"))
            elif access != "public" or not name:
                continue
            elif kind == "NamespaceDecl":
                stack.append((node, (*scope, name), "public"))
            elif kind == "CXXRecordDecl" and node.get("completeDefinition"):
                inner = "private" if node.get("tagUsed") == "class" else "public"
                stack.append((node, (*scope, name), inner))
            elif kind == _SPECIALIZATION and node.get("completeDefinition"):
                complete.add(str(node.get("id")))
            elif kind == _PARTIAL and node.get("completeDefinition"):
                partials.add((*scope, name))
            elif kind == "ClassTemplateDecl":
                for member in ast_inner(node):
                    if not isinstance(member, dict):
                        continue
                    if member.get("kind") == _SPECIALIZATION:
                        if member.get("completeDefinition"):
                            complete.add(str(member.get("id")))
                        else:
                            found.append((member, scope))
                    elif member.get("completeDefinition"):
                        defined.add((*scope, name))
    usable = defined | partials
    return [
        (node, scope)
        for node, scope in found
        if str(node.get("id")) not in complete and (*scope, node["name"]) in usable
    ]


def _files(root: _Node, wanted: set[int]) -> dict[int, str]:
    """The declaring file of each wanted node.

    Clang writes a file name only where it changes, so every node is visited.
    """
    files: dict[int, str] = {}
    current = ""
    stack: list[Any] = [root]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        current = node_file(node, current)
        if id(node) in wanted:
            files[id(node)] = current
        stack.extend(reversed(ast_inner(node)))
    return files


def _directories(headers: Iterable[Path]) -> tuple[str, ...]:
    return tuple(
        {
            (real if os.path.isdir(real) else os.path.dirname(real)).rstrip(os.sep)
            + os.sep
            for real in map(os.path.realpath, headers)
        }
    )


def named_specializations(root: _Node, headers: Iterable[Path]) -> tuple[str, ...]:
    """Spellings of the scanned headers' specializations *root* leaves incomplete."""
    # A derived form already answers for this document: nothing to complete.
    candidates = [] if carries_superseded_ast(root) else _incomplete(root)
    if not candidates:
        return ()
    files = _files(root, {id(node) for node, _ in candidates})
    local = _directories(headers)
    context = SpecializationContext(root, build_template_param_indexes(root))
    names: set[str] = set()
    for node, scope in candidates:
        file = files.get(id(node), "")
        if not file or not os.path.realpath(file).startswith(local):
            continue
        spelling = context.resolve(node, node["name"], scope, (), scope, file)[3]
        if spelling and not _UNSPELLABLE.search(spelling):
            names.add("::" + "::".join((*scope, spelling)))
    return tuple(sorted(names))


def _uncompleted_mark(entry: Path) -> Path:
    return entry.with_name(entry.name + ".uncompleted")


def _asked_for(entry: Path) -> set[str] | None:
    """What *entry*'s mark says its parse was asked to complete, ``None``
    without one."""
    try:
        return set(_uncompleted_mark(entry).read_text(encoding="utf-8").splitlines())
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        return set()


def dropped_uncompleted(entry: Path, known: CompletedNames | None) -> bool:
    """Drop *entry*, unread, if it surely leaves one of *known* incomplete."""
    asked = _asked_for(entry) if known is not None and known.added else None
    if known is None or asked is None or asked.issuperset(known.added):
        return False
    evict_with_derived(entry)
    return True


def uncompleted_names(
    root: _Node,
    headers: Iterable[Path],
    entry: Path,
    known: CompletedNames | None = None,
) -> tuple[str, ...]:
    """The incomplete specializations *root*, read from *entry*, still names,
    none if it was parsed for all of *known* (:func:`parse_completed`).

    Such an entry is dropped with everything derived from it, for the caller to
    parse again with them. One with nothing to complete loses its mark.
    """
    mark = _uncompleted_mark(entry)
    asked = _asked_for(entry)
    if carries_superseded_ast(root) or asked is None:
        return ()
    if known is not None and asked.issuperset(known.complete):
        return ()
    # A parse that was asked for names shows the end of their chains as well.
    names = followed_names(named_specializations(root, headers), first_parse=not asked)
    if names:
        evict_with_derived(entry)
    else:
        mark.unlink(missing_ok=True)
    return tuple(names)


@dataclass
class Completion:
    """Which specializations of one header set a rerun of its parse completes."""

    headers: list[Path]
    aggregate: Path
    #: Parses *aggregate*, which is rewritten here.
    run: Callable[[], _Finished]
    accepted: tuple[str, ...] = ()
    refused: set[str] = field(default_factory=set)
    stopped: bool = False

    def asked_for(self, names: Iterable[str]) -> bool:
        """Whether the compiler has answered for each of *names*."""
        return set(names) <= {*self.accepted, *self.refused}

    def first(self, names: Iterable[str]) -> _Finished:
        """The header set's first parse, with the *names* a stored document of it
        left incomplete already asked for: parsing it again without them would
        only read that document a second time."""
        result = self.rerun(names)
        if result is None:
            text = clang_aggregate_text(self.headers)
            self.aggregate.write_text(text, encoding="utf-8")
            result = self.run()
        return result

    def rerun(self, names: Iterable[str]) -> _Finished | None:
        """A successful parse with all *names* clang accepts complete, too.

        ``None`` when it accepts none of them, or fails for another reason:
        *stopped* then tells the two apart."""
        self.stopped = False
        line = re.compile(re.escape(str(self.aggregate)) + r":(\d+):")
        wanted = (*self.accepted, *names)
        while not set(wanted) <= set(self.accepted):
            self.aggregate.write_text(
                clang_aggregate_text(self.headers)
                + "".join(f'static_assert(sizeof({n}) > 0, "");\n' for n in wanted),
                encoding="utf-8",
            )
            result = self.run()
            if result.returncode == 0:
                self.accepted = wanted
                return result
            named = {
                number - len(self.headers) - 1
                for number in rejected_driver_lines(result.stderr or "", line)
            }
            rejected = {wanted[i] for i in named if 0 <= i < len(wanted)}
            if not rejected:
                log.debug("specialization completion stopped: %s", result.stderr)
                self.stopped = True
                return None
            self.refused |= rejected
            wanted = tuple(name for name in wanted if name not in rejected)
        return None

    def complete(self, root: _Node, parse: Callable[[_Finished], _Node]) -> _Node:
        """*root*, or a rerun of the same parse with named specializations
        complete. *parse* reads and caches a successful run, so the cache stores
        what is returned."""
        for _ in range(_MAX_ROUNDS):
            found = [
                name
                for name in followed_names(
                    named_specializations(root, self.headers),
                    first_parse=not self.accepted,
                )
                if name not in self.refused and name not in self.accepted
            ]
            if not found:
                break
            result = self.rerun(found)
            if result is not None:
                # The rerun replaces the tree: free the old one before reading
                # it, so two whole trees are never resident together.
                del root
                root = parse(result)
            elif self.stopped:
                break
        return root


def parse_completed(
    result: _Finished,
    entry: Path | None,
    completion: Completion,
    parse: Callable[[_Finished], _Node],
    known: CompletedNames | None = None,
) -> _Node:
    """The tree of *result* with its named specializations complete.

    *entry* is the cache entry *parse* writes, if any. It is marked as
    uncompleted before it exists and until a tree was completed: a consumer
    that takes a derived form of the document has no tree, so nothing
    completes the entry it leaves behind.

    With *known* the caller wants those and no others: a class only clang names
    is in no other document its facts could join. If *result* was parsed for
    them, nothing searches it, and the mark keeps the list for a consumer that
    does want the rest.
    """
    mark = None if entry is None else _uncompleted_mark(entry)
    if mark is not None:
        with suppress(OSError):
            mark.touch()
    if known is not None and completion.asked_for(known.complete):
        if mark is not None:
            with suppress(OSError):
                mark.write_text("\n".join(known.complete), encoding="utf-8")
        return parse(result)
    root = completion.complete(parse(result), parse)
    if mark is not None and not carries_superseded_ast(root):
        mark.unlink(missing_ok=True)
    return root
