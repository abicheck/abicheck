# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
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

"""The one whole-AST traversal the template-parameter indexes share.

Split out of :mod:`.templates` (which imports everything here back) so that
module stays within its size budget; :data:`_SCOPE_NODE_KINDS` moved with it
because the walk is its first user here.
"""

from __future__ import annotations

from typing import Any

from .tree_index import shared_tree_index

#: The declaration kinds a ``FunctionTemplateDecl`` can wrap as its pattern.
FUNCTION_NODE_KINDS = frozenset(
    {
        "FunctionDecl",
        "CXXMethodDecl",
        "CXXConstructorDecl",
        "CXXDestructorDecl",
        "CXXConversionDecl",
    }
)


#: Shared with ``dumper_clang._ClangAstParser._walk``'s own public-surface
#: qualified-name building and ``dumper_clang_expr.py``'s own scope
#: tracking (both import it back from here) — kept as ONE definition
#: rather than independently-drifting copies. C tags declared within a
#: record body belong to the enclosing C scope (C17 6.2.1), so a
#: RecordDecl introduces no scope for tags.
_SCOPE_NODE_KINDS = frozenset({"NamespaceDecl", "CXXRecordDecl", "LinkageSpecDecl"})


#: Every named ``ClassTemplateDecl`` of one AST with its scope-qualified
#: name, in document order -- see :func:`class_template_decls`.
ClassTemplateDecls = list[tuple[str, dict[str, Any]]]


def is_template_parameter_pack(node: dict[str, Any]) -> bool:
    """Clang's JSON template-parameter nodes emit the flag only for packs."""
    return node.get("isParameterPack") is True


def class_template_decls(root: dict[str, Any]) -> ClassTemplateDecls:
    """``(qualname, node)`` for every named ``ClassTemplateDecl`` under
    *root*, in document order, scope-tracked the way every template-param
    index below tracks it.

    The three indexes used to walk the whole AST once each (four times,
    counting the names walk the defaults index ran internally) only to act
    on these nodes. They now replay their own registration over this list:
    each walk's only state was its own index/ambiguity set, which is kept
    per index, and it visited these nodes in this order -- so the result is
    the same, for one whole-document traversal instead of four.
    """
    out: ClassTemplateDecls = []
    paths = shared_tree_index(root).paths({"ClassTemplateDecl"})

    pending: list[tuple[int, tuple[str, ...]]] = [(0, ())]
    while pending:
        position, scope = pending.pop()
        node = paths.nodes[position]
        kind = node.get("kind")
        # Clang nests friend declarations under the befriending record,
        # including instantiated copies before the namespace definition.
        # They cannot supply class template defaults and do not own this scope.
        if kind == "FriendDecl":
            continue
        name = str(node.get("name") or "")
        if kind == "ClassTemplateDecl" and name:
            out.append(("::".join((*scope, name)) if scope else name, node))
        child_scope = (*scope, name) if kind in _SCOPE_NODE_KINDS and name else scope
        pending += [
            (child, child_scope) for child in reversed(paths.children(position))
        ]
    return out
