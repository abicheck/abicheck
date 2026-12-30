# SPDX-License-Identifier: Apache-2.0
"""Conservative source projections for contextual SysV checks."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from abicheck.buildsource.adapters.compile_db import CompileDbAdapter
from abicheck.buildsource.call_graph import parse_clang_ast_calls
from abicheck.buildsource.clang_ast_run import dump_tu_ast
from abicheck.buildsource.source_extractors.clang_command import (
    ast_clang_binary,
    build_clang_command,
    compile_unit_invocation,
)
from abicheck.model.elf_facts import ElfMetadata, SymbolType
from abiforge.checkers.sysv_contextual_destructors import destructor_paths
from abiforge.checkers.sysv_contextual_exceptions import exception_paths
from abiforge.checkers.sysv_contextual_guards import provider_flags
from abiforge.checkers.sysv_contextual_tls import tls_paths
from abiforge.model.sysv_contextual import ConditionalFinding, observation
from abiforge.model.sysv_contextual_source_rules import SOURCE_CONDITIONS

Node = dict[str, Any]


def _walk(node: Node) -> Iterator[Node]:
    pending = [node]
    while pending:
        item = pending.pop()
        yield item
        pending.extend(reversed(item.get("inner", [])))


def _children(node: Node) -> list[Node]:
    return node.get("inner", [])


def _only(node: Node, kind: str) -> Node:
    children = _children(node)
    return children[0] if len(children) == 1 and children[0].get("kind") == kind else {}


def _type(node: Node) -> str:
    types = node.get("type", {})
    return types.get("desugaredQualType", types.get("qualType", ""))


def _body(node: Node) -> Node:
    return next(
        (child for child in _children(node) if child.get("kind") == "CompoundStmt"), {}
    )


def _function_exports(nodes: list[Node], elf: ElfMetadata) -> dict[str, Node]:
    candidates = [
        node
        for node in nodes
        if node.get("kind") == "FunctionDecl"
        and node.get("mangledName") in elf.symbol_aliases
        and _body(node)
    ]
    counts = Counter(node["mangledName"] for node in candidates)
    return {
        node["mangledName"]: node
        for node in candidates
        if counts[node["mangledName"]] == 1
    }


@dataclass(frozen=True)
class _CastTargets:
    root: str
    access: dict[str, bool]


def _factory_targets(node: Node, nodes: list[Node]) -> _CastTargets | None:
    returned = _only(_body(node), "ReturnStmt")
    converted = _only(returned, "ImplicitCastExpr")
    target = _only(converted, "UnaryOperator")
    source = _only(target, "DeclRefExpr")
    if converted.get("castKind") != "DerivedToBase" or target.get("opcode") != "&":
        return None
    if not _type(converted).endswith(" *"):
        return None
    root = _type(converted)[:-2]
    ref = source.get("referencedDecl", {})
    variables = [
        row
        for row in nodes
        if row.get("id") == ref.get("id")
        and row.get("kind") == "VarDecl"
        and row.get("storageClass") == "static"
        and _only(row, "CXXConstructExpr")
    ]
    if len(variables) != 1:
        return None
    name = _type(variables[0])
    records = [
        row
        for row in nodes
        if row.get("kind") == "CXXRecordDecl"
        and row.get("completeDefinition")
        and row.get("name") == name
        and any(child.get("kind") == "VisibilityAttr" for child in _children(row))
    ]
    if len(records) != 1:
        return None
    bases = records[0].get("bases", [])
    access = {_type(row): row.get("access") == "public" for row in bases}
    if (
        not access.get(root)
        or len(access) != len(bases)
        or any(
            row.get("isVirtual")
            or row.get("access") not in {"public", "private", "protected"}
            for row in bases
        )
    ):
        return None
    # Restrict to unique, polymorphic leaf bases to avoid indirect paths
    # making an apparently private target accessible by another route.
    for base in access:
        declarations = [
            row
            for row in nodes
            if row.get("kind") == "CXXRecordDecl"
            and row.get("completeDefinition")
            and row.get("name") == base
        ]
        if (
            len(declarations) != 1
            or declarations[0].get("bases")
            or not (declarations[0].get("definitionData", {}).get("isPolymorphic"))
        ):
            return None
    return _CastTargets(root, access)


@dataclass(frozen=True)
class SourceFacts:
    casts: dict[str, _CastTargets]
    flags: dict[tuple[str, str], int]
    paths: dict[tuple[str, str], str]
    cast_routes: frozenset[tuple[str, str, str]]
    defined_exports: frozenset[str]


def _closed_cast_routes(
    ast: Node,
    nodes: list[Node],
    exports: dict[str, Node],
    elf: ElfMetadata,
) -> frozenset[tuple[str, str, str]]:
    names = {
        node["id"]: node["mangledName"]
        for node in nodes
        if node.get("kind") == "FunctionDecl"
        and node.get("id")
        and node.get("mangledName")
    }
    candidates = set()
    for wrapper, node in exports.items():
        wrapper_symbols = elf.symbol_aliases[wrapper]
        if len(wrapper_symbols) != 1 or wrapper_symbols[0].sym_type != SymbolType.FUNC:
            continue
        # The only accepted body is return dynamic_cast<T*>(factory()).
        cast = _only(_only(_body(node), "ReturnStmt"), "CXXDynamicCastExpr")
        call = _only(cast, "CallExpr")
        ref = _only(_only(call, "ImplicitCastExpr"), "DeclRefExpr")
        factory = names.get(ref.get("referencedDecl", {}).get("id"), "")
        if cast.get("castKind") != "Dynamic" or factory not in elf.symbol_aliases:
            continue
        target = _type(cast).removesuffix(" *")
        if _type(cast) != f"{target} *":
            continue
        aliases = elf.symbol_aliases[factory]
        if (
            len(aliases) != 1
            or aliases[0].visibility != "protected"
            or aliases[0].sym_type != SymbolType.FUNC
        ):
            continue
        candidates.add((wrapper, factory, target))
    if not candidates:
        return frozenset()
    edges = {
        (edge.caller, edge.callee)
        for edge in parse_clang_ast_calls(ast)
        if (edge.call_kind, edge.resolution) == ("direct", "exact")
    }
    return frozenset(row for row in candidates if row[:2] in edges)


def _unit_facts(ast: Node, elf: ElfMetadata) -> SourceFacts:
    nodes = list(_walk(ast))
    exports = _function_exports(nodes, elf)
    imports = {row.name for row in elf.imports}
    casts = {
        export: targets
        for export, node in exports.items()
        if (targets := _factory_targets(node, nodes)) is not None
    }
    return SourceFacts(
        casts,
        provider_flags(nodes, exports, imports),
        exception_paths(nodes, exports, imports)
        | tls_paths(ast, nodes, exports, elf)
        | destructor_paths(nodes, exports, elf),
        _closed_cast_routes(ast, nodes, exports, elf),
        frozenset(exports),
    )


def collect_source(database: Path, elf: ElfMetadata, clang: str) -> SourceFacts:
    if not database.is_file():
        raise ValueError(f"{database}: expected compilation database")
    units = CompileDbAdapter(database).collect().compile_units
    if not units:
        raise ValueError(f"{database}: no compiler actions")
    casts: dict[str, _CastTargets] = {}
    ambiguous: set[str] = set()
    flags: dict[tuple[str, str], int] = {}
    conflicting_flags: set[tuple[str, str]] = set()
    paths: dict[tuple[str, str], str] = {}
    conflicting_paths: set[tuple[str, str]] = set()
    routes: set[tuple[str, str, str]] = set()
    definitions: set[str] = set()
    duplicate_exports: set[str] = set()
    for unit in units:
        source, cwd = compile_unit_invocation(unit)
        driver = ast_clang_binary(clang, unit.language)
        cmd = build_clang_command(unit, source, clang_bin=driver)
        result = dump_tu_ast(cmd, cwd=cwd, timeout=120, unit_label=str(source))
        if result.ast is None or result.returncode != 0:
            raise ValueError(
                f"{source}: incomplete Clang source evidence ({result.error or result.stderr.strip()})"
            )
        projection = _unit_facts(result.ast, elf)
        result.release()
        ambiguous.update(casts.keys() & projection.casts.keys())
        casts.update(projection.casts)
        conflicting_flags.update(flags.keys() & projection.flags.keys())
        flags.update(projection.flags)
        conflicting_paths.update(paths.keys() & projection.paths.keys())
        paths.update(projection.paths)
        duplicate_exports.update(definitions & projection.defined_exports)
        definitions.update(projection.defined_exports)
        routes.update(projection.cast_routes)
    casts = {key: val for key, val in casts.items() if key not in ambiguous}
    return SourceFacts(
        casts,
        {key: val for key, val in flags.items() if key not in conflicting_flags},
        {key: val for key, val in paths.items() if key not in conflicting_paths},
        frozenset(
            (wrapper, factory, target)
            for wrapper, factory, target in routes
            if wrapper not in duplicate_exports
            and factory not in duplicate_exports
            and factory in casts
            and target in casts[factory].access
        ),
        frozenset(definitions),
    )


def source_contextual_findings(
    component: str,
    before: SourceFacts,
    after: SourceFacts,
) -> Iterator[ConditionalFinding]:
    yield from _path_findings(component, before.paths, after.paths)
    yield from _cast_findings(component, before.casts, after.casts)
    for export, projection in before.flags.keys() & after.flags.keys():
        old = before.flags[export, projection]
        new = after.flags[export, projection]
        for rule in SOURCE_CONDITIONS[projection]:
            if (old, new) == (rule.before, rule.after):
                yield observation(
                    rule.check,
                    component,
                    export,
                    f"{projection} = {old}",
                    f"{projection} = {new}",
                    rule.condition,
                    rule.fact,
                    level="L4",
                )


def _path_findings(
    component: str,
    before: dict[tuple[str, str], str],
    after: dict[tuple[str, str], str],
) -> Iterator[ConditionalFinding]:
    for export, path in before.keys() & after.keys():
        old, new = before[export, path], after[export, path]
        if old == new:
            continue
        level = "L4"
        if path == "exception-type":
            check = "hidden-exception-selection"
            condition = (
                f"The caller handles {old} and does not accept {new} from {export}."
            )
            fact = f"Whether the exception contract accepts {new}."
        elif path == "exception-cleanup-phase":
            if (old, new) != ("during-unwind", "before-throw"):
                continue
            check = "hidden-unwind-cleanup"
            condition = "The callback requires the active unwinding phase."
            fact = "Whether the cleanup contract requires active unwinding or only a notification."
        elif path.startswith("retain-selector-"):
            check = "hidden-exception-retention"
            selector = path.removeprefix("retain-selector-")
            condition = f"The caller uses selector {selector} and observes destruction after releasing its reference."
            fact = (
                f"Whether selector {selector} is used and when destruction is required."
            )
        elif path == "retain-until-drain":
            check = "hidden-exception-destruction-thread"
            condition = "The externally observed destruction depends on which thread releases the last reference."
            fact = "Which thread drops the external reference and which performs the releasing drain."
        elif path == "cross-dso-tls-schedule":
            if "peer-only" in {old, new}:
                check = "hidden-cross-dso-tls-destructor-membership"
                condition = "The caller observes the local teardown notification as well as the peer notification."
                fact = "Whether the caller supplies a callback for both DSO teardown paths."
            else:
                check = "hidden-cross-dso-tls-destructor-order"
                condition = "Both registrations run on the same thread with neither object already initialized."
                fact = "Whether either provider's TLS was initialized on that thread before this call."
            level = "L4+L5"
        elif path == "tls-aliased-initializer":
            if not old.startswith("touches"):
                continue
            check = "elf-tls-weak-version-need-lifecycle"
            condition = "The affected versioned initializer is the only route used to initialize the thread."
            fact = "Whether another initializer has already registered the teardown on that thread."
        elif path == "placement-cleanup":
            check = "hidden-placement-cleanup"
            condition = f"The caller destroys an object obtained through the placement factory {export}."
            fact = (
                "Whether the object came from the placement route or the owning route."
            )
        elif path == "virtual-deallocation":
            check = "hidden-virtual-deallocation"
            condition = (
                "Virtual deletion of an owned object reaches this sized deallocator."
            )
            fact = "Whether the caller uses virtual deletion or explicitly destroys a placement object."
        else:
            if (
                path != "exception-self-pinning"
                or old != "provider independently pinned at throw"
            ):
                continue
            check = "hidden-exception-provider-unload"
            condition = "The host closes the last loader handle while a thrown exception from the provider remains live."
            fact = (
                "Whether the host pins the provider until the exception is destroyed."
            )
        yield observation(
            check, component, export, old, new, condition, fact, level=level
        )


def _cast_findings(
    component: str,
    before: dict[str, _CastTargets],
    after: dict[str, _CastTargets],
) -> Iterator[ConditionalFinding]:
    for export in before.keys() & after.keys():
        left, right = before[export], after[export]
        if left.root != right.root:
            continue
        for target in (left.access.keys() & right.access.keys()) - {left.root}:
            if left.access[target] and not right.access[target]:
                yield observation(
                    "hidden-dynamic-cast",
                    component,
                    export,
                    f"{target}: public direct base of returned complete object",
                    inaccessible_cast(target),
                    f"The caller cross-casts the {left.root} pointer returned by "
                    f"{export} to {target} and relies on success.",
                    f"Whether the caller needs a successful cross-cast to {target}.",
                    level="L4",
                )


def inaccessible_cast(target: str) -> str:
    return f"{target}: inaccessible direct base of returned complete object"
