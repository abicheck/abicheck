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
from pathlib import Path
from typing import Any

from ....storage.derived_ast import carries_superseded_ast
from ..ast_config import clang_aggregate_text
from .ast_inner import ast_inner
from .context import node_file
from .explicit_specialization_records import SpecializationContext
from .template_param_indexes import build_template_param_indexes

__all__ = ["complete_named_specializations", "named_specializations"]

log = logging.getLogger(__name__)

#: Clang reruns allowed per header set, rejected-line retries included.
_MAX_ROUNDS = 6

_SPECIALIZATION = "ClassTemplateSpecializationDecl"
_PARTIAL = "ClassTemplatePartialSpecializationDecl"

#: A closure or an unnamed type has no spelling another declaration can use. An
#: enumerator argument does: ``Q<E(1)>``.
_UNSPELLABLE = re.compile(r"`|\((?:lambda|unnamed|anonymous)")

_Node = dict[str, Any]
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


def complete_named_specializations(
    root: _Node,
    headers: list[Path],
    aggregate: Path,
    run: Callable[[], subprocess.CompletedProcess[str]],
    parse: Callable[[subprocess.CompletedProcess[str]], _Node],
) -> _Node:
    """*root*, or a rerun of the same parse with named specializations complete.

    *run* parses *aggregate*, which is rewritten here; *parse* reads and caches
    a successful run, so the cache stores what is returned.
    """
    accepted: tuple[str, ...] = ()
    refused: set[str] = set()
    line = re.compile(re.escape(str(aggregate)) + r":(\d+):")
    for _ in range(_MAX_ROUNDS):
        found = [
            name
            for name in named_specializations(root, headers)
            if name not in refused and name not in accepted
        ]
        if not found:
            break
        wanted = (*accepted, *found)
        while wanted:
            aggregate.write_text(
                clang_aggregate_text(headers)
                + "".join(f'static_assert(sizeof({n}) > 0, "");\n' for n in wanted),
                encoding="utf-8",
            )
            result = run()
            if result.returncode == 0:
                break
            named = {
                int(number) - len(headers) - 1
                for number in line.findall(result.stderr or "")
            }
            rejected = {wanted[i] for i in named if 0 <= i < len(wanted)}
            if not rejected:
                log.debug("specialization completion stopped: %s", result.stderr)
                return root
            refused |= rejected
            wanted = tuple(name for name in wanted if name not in rejected)
        if set(wanted) <= set(accepted):
            continue
        accepted = wanted
        root = parse(result)
    return root
