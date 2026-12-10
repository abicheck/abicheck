# SPDX-License-Identifier: Apache-2.0
"""Recover concrete template names omitted from clang's JSON partial specializations."""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ..backend_protocol import HeaderParseRequest
from .ast_inner import ast_inner
from .explicit_instantiation_pass import ClangAstRunner, text_ast_command

_Site = tuple[str, int, int, str]
_EMPTY_ARGUMENT = {"kind": "TemplateArgument"}
_PARTIAL = "ClassTemplatePartialSpecializationDecl"
_TEXT_PARTIAL = re.compile(
    rf"^{_PARTIAL} 0x[0-9a-f]+(?: (?:parent|prev) 0x[0-9a-f]+)* "
    r"<((?:[A-Za-z]:)?[^:<>\n]+):(\d+):(\d+)(?:, [^>]+)?> "
    r"(?:line:(\d+):|col:)(\d+) (?:class|struct|union) (\w+) definition\b"
)
_TEXT_ARGUMENT = re.compile(r"^(?:\|-|`-)TemplateArgument\s+(.*)$")
_TEXT_NAME = re.compile(r"template '((?:\w+::)*\w+)'")
TEMPLATE_ARGUMENT_GAP = "clang concrete template arguments could not all be joined"


def _candidates(root: dict[str, Any]) -> dict[_Site, dict[int, int]]:
    """Index empty slots by exact physical declaration site and direct argument index."""
    found: dict[_Site, list[dict[int, int]]] = defaultdict(list)
    todo = [root]
    while todo:
        node = todo.pop()
        children = ast_inner(node)
        todo.extend(
            child
            for child in children
            if isinstance(child, dict)
            and child.get("kind", "").endswith("Decl")
            and child.get("kind") != "UsingShadowDecl"
        )
        if (
            node.get("kind") != _PARTIAL
            or not node.get("completeDefinition")
            or node.get("isImplicit")
            or _EMPTY_ARGUMENT not in children
            or any(
                child.get("kind") == "TemplateTemplateParmDecl" for child in children
            )
        ):
            continue
        loc = node.get("loc") or {}
        file, line, column = loc.get("file"), loc.get("line"), loc.get("col")
        name = node.get("name", "")
        if not (
            isinstance(file, str)
            and os.path.isabs(file)
            and type(line) is int
            and type(column) is int
            and isinstance(name, str)
            and name.isidentifier()
        ):
            continue
        args = [child for child in children if child.get("kind") == "TemplateArgument"]
        found[os.path.normcase(os.path.normpath(file)), line, column, name].append(
            {
                index: id(child)
                for index, child in enumerate(args)
                if child == _EMPTY_ARGUMENT
            }
        )
    return {site: rows[0] for site, rows in found.items() if len(rows) == 1}


def _text_arguments(lines: Iterable[str]) -> Iterable[tuple[_Site, dict[int, str]]]:
    """Read direct arguments of source-located roots in a filtered clang text dump."""
    site: _Site | None = None
    arguments: dict[int, str] = {}
    index = 0
    for line in lines:
        if line.startswith("Dumping "):
            if site is not None:
                yield site, arguments
            site, arguments, index = None, {}, 0
        elif match := _TEXT_PARTIAL.match(line):
            file, begin_line, _, decl_line, column, name = match.groups()
            site = (
                os.path.normcase(os.path.normpath(file)),
                int(decl_line or begin_line),
                int(column),
                name,
            )
        elif site is not None and (match := _TEXT_ARGUMENT.match(line)):
            if template := _TEXT_NAME.fullmatch(match[1].strip()):
                arguments[index] = template[1]
            index += 1
    if site is not None:
        yield site, arguments


def probe_concrete_template_arguments(
    request: HeaderParseRequest,
    root: dict[str, Any],
    *,
    clang_bin: str,
    run_ast: ClangAstRunner,
) -> tuple[dict[int, str], bool]:
    """Join the two dumps by physical file, line, column, declaration and slot."""
    sites = _candidates(root)
    if not sites:
        return {}, True
    found: dict[_Site, list[dict[int, str]]] = defaultdict(list)
    deadline = time.monotonic() + 120
    with text_ast_command(request, clang_bin, True) as cmd:
        for name in sorted({site[3] for site in sites}):
            paths: list[Path] = []
            try:
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    break
                result = run_ast(
                    [*cmd, "-Xclang", "-ast-dump-filter", "-Xclang", name],
                    timeout=timeout,
                    on_created=paths.append,
                )
                if result.returncode or not paths:
                    continue
                with paths[-1].open(encoding="utf-8", errors="replace") as stream:
                    for site, args in _text_arguments(stream):
                        if site in sites and site[3] == name:
                            found[site].append(args)
            except (OSError, subprocess.SubprocessError):
                continue
            finally:
                for path in paths:
                    path.unlink(missing_ok=True)
    resolved = {}
    for site, ids in sites.items():
        witnesses = found[site]
        if len(witnesses) == 1:
            resolved.update(
                {
                    node_id: witnesses[0][index]
                    for index, node_id in ids.items()
                    if index in witnesses[0]
                }
            )
    return resolved, len(resolved) == sum(map(len, sites.values()))
