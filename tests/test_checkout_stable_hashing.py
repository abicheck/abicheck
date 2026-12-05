# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Hashes of clang spellings must not depend on where the checkout lives.

Oracle: a spelling's checkout-independent content is (marker kind, header
basename, line, col) plus the surrounding text -- computed here by the
test, not by the normalizer under test. Two spellings that agree on it must
hash equal (must-merge); any disagreement must hash differently
(must-not-merge).
"""

from __future__ import annotations

import itertools
import random
from pathlib import Path

import pytest

from abicheck.buildsource.source_extractors.clang_lambda_scope import CaptureSource
from abicheck.buildsource.source_extractors.clang_nodes import (
    _signature,
    _subtree_hash,
)
from abicheck.model.execution_cache import REFERENCE_MODE_ENV_VAR, cache_stats
from abicheck.model.graph_entity_identity import signature_key
from abicheck.workflows.ownership_request import (
    with_target_roots,
)

_PREFIXES = ["/w/old", "/home/u/src/new tree", "/mnt/cached/a/b/c", "/tmp/x"]


def _binding_decl(name: str, identifier: str, *, storage: str = "auto") -> dict:
    return {
        "kind": "DeclStmt",
        "inner": [
            {
                "kind": "DecompositionDecl",
                "storageClass": storage,
                "inner": [{"kind": "BindingDecl", "id": identifier, "name": name}],
            }
        ],
    }


def _return_pack_size(name: str) -> dict:
    return {"kind": "ReturnStmt", "inner": [{"kind": "SizeOfPackExpr", "name": name}]}


def test_pack_init_capture_reads_only_direct_tokens_in_its_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    header = tmp_path / "bindings.hpp"
    source = "// λ\n[&...local = items]".encode()
    header.write_bytes(source)
    capture_source = CaptureSource(str(header))
    opening = {"offset": source.index(b"["), "tokLen": 1}
    alias = {"offset": source.index(b"local"), "tokLen": 5}
    initializer = {"offset": source.index(b"items"), "tokLen": 5}
    reference = {"kind": "BindingDecl", "name": "items"}
    name = f"{CaptureSource.__module__}.CaptureSource.data"
    monkeypatch.delenv(REFERENCE_MODE_ENV_VAR, raising=False)
    before = cache_stats()[name]
    assert capture_source.alias(opening, alias, initializer, reference) == "local"
    assert capture_source.alias(opening, alias, initializer, reference) == "local"
    warmed = cache_stats()[name]
    assert warmed["hits"] > before["hits"]
    monkeypatch.setenv(REFERENCE_MODE_ENV_VAR, "1")
    assert capture_source.alias(opening, alias, initializer, reference) == "local"
    assert cache_stats()[name]["bypasses"] > warmed["bypasses"]
    foreign = {**alias, "file": "other.hpp"}
    expanded = {**alias, "spellingLoc": alias}
    assert capture_source.alias(opening, foreign, initializer, reference) is None
    assert capture_source.alias(opening, expanded, initializer, reference) is None


@pytest.mark.parametrize(
    "text",
    (
        " &...local = items]",  # The range does not start at the capture list.
        "[&   local = items]",  # An ordinary init-capture is a different construct.
        "[&...local + items]",  # No assignment at the claimed token boundary.
        "[&...local = other]",  # The physical source and resolved binding differ.
        "[&...local = it",  # The right-hand token extends past the file.
        "[&...l+cal = items]",  # The claimed alias is not an identifier.
        None,  # The compiler's source no longer exists.
    ),
)
def test_pack_init_capture_declines_unproven_aliases(
    tmp_path: Path, text: str | None
) -> None:
    header = tmp_path / "bindings.hpp"
    if text is not None:
        header.write_text(text, encoding="utf-8")
    source = CaptureSource(str(header))
    opening = {"offset": 0, "tokLen": 1}
    alias = {"offset": 5, "tokLen": 5}
    rhs = {"offset": 13, "tokLen": 5}
    reference = {"kind": "BindingDecl", "name": "items"}
    assert source.alias(opening, alias, rhs, reference) is None


def test_binding_pack_size_fingerprint_preserves_lexical_scope() -> None:
    def body(outer: str, inner: str) -> dict:
        return {
            "kind": "CompoundStmt",
            "inner": [
                _binding_decl(outer, "0x1"),
                {
                    "kind": "CompoundStmt",
                    "inner": [_binding_decl(inner, "0x2"), _return_pack_size(inner)],
                },
                _return_pack_size(outer),
            ],
        }

    assert _subtree_hash(body("items", "items")) == _subtree_hash(body("left", "right"))


def test_static_binding_pack_shadows_renameable_binding() -> None:
    def body(outer: str) -> dict:
        return {
            "kind": "CompoundStmt",
            "inner": [
                _binding_decl(outer, "0x1"),
                {
                    "kind": "CompoundStmt",
                    "inner": [
                        _binding_decl("items", "0x2", storage="static"),
                        _return_pack_size("items"),
                    ],
                },
                _return_pack_size(outer),
            ],
        }

    assert _subtree_hash(body("items")) == _subtree_hash(body("renamed"))


def test_control_decomposition_ends_at_the_statement_boundary() -> None:
    def body(outer: str, condition: str, labeled: str) -> dict:
        return {
            "kind": "CompoundStmt",
            "inner": [
                _binding_decl(outer, "0x1"),
                {
                    "kind": "IfStmt",
                    "hasVar": True,
                    "hasElse": True,
                    "inner": [
                        _binding_decl(condition, "0x2"),
                        {"kind": "CXXMemberCallExpr"},
                        _return_pack_size(condition),
                        _return_pack_size(condition),
                    ],
                },
                _return_pack_size(outer),
                {
                    "kind": "CompoundStmt",
                    "inner": [
                        {
                            "kind": "LabelStmt",
                            "inner": [_binding_decl(labeled, "0x3")],
                        },
                        _return_pack_size(labeled),
                    ],
                },
            ],
        }

    assert _subtree_hash(body("items", "items", "items")) == _subtree_hash(
        body("outer", "condition", "labeled")
    )


def test_range_decomposition_only_shadows_pack_in_the_body() -> None:
    def body(outer: str, element: str) -> dict:
        return {
            "kind": "CompoundStmt",
            "inner": [
                _binding_decl(outer, "0x1"),
                {
                    "kind": "CXXForRangeStmt",
                    "inner": [
                        {},
                        {
                            "kind": "DeclStmt",
                            "inner": [
                                {
                                    "kind": "VarDecl",
                                    "inner": [
                                        {"kind": "SizeOfPackExpr", "name": outer}
                                    ],
                                }
                            ],
                        },
                        {"kind": "DeclStmt"},
                        {"kind": "DeclStmt"},
                        {"kind": "BinaryOperator"},
                        {"kind": "UnaryOperator"},
                        _binding_decl(element, "0x2"),
                        _return_pack_size(element),
                    ],
                },
                _return_pack_size(outer),
            ],
        }

    assert _subtree_hash(body("items", "items")) == _subtree_hash(
        body("outer", "element")
    )


@pytest.mark.parametrize(
    "shadow", ("init-capture", "generic-parameter", "split-source")
)
def test_lambda_pack_operands_do_not_bind_to_a_shadowed_outer_name(shadow: str) -> None:
    def body(outer: str) -> dict:
        method = {
            "kind": "CXXMethodDecl",
            "name": "operator()",
            "inner": [
                {
                    "kind": "CompoundStmt",
                    "range": {
                        "begin": {"offset": 20, "tokLen": 1, "file": "body.hpp"},
                        "end": {"offset": 40, "tokLen": 1},
                    },
                    "inner": [_return_pack_size("items")],
                },
            ],
        }
        members = [method]
        captures = []
        if shadow != "generic-parameter":
            offset = 25 if shadow == "split-source" else 10
            members.append(
                {
                    "kind": "FieldDecl",
                    "loc": {"offset": offset, "tokLen": 5, "file": "capture.hpp"},
                }
            )
            rhs = {"offset": 18, "tokLen": 6, "file": "capture.hpp"}
            captures.append(
                {
                    "kind": "DeclRefExpr",
                    "range": {"begin": rhs, "end": rhs},
                    "referencedDecl": {
                        "kind": "BindingDecl",
                        "id": "0x2",
                        "name": "source",
                    },
                },
            )
        else:
            members = [{"kind": "FunctionTemplateDecl", "inner": [method]}]
        return {
            "kind": "CompoundStmt",
            "inner": [
                _binding_decl(outer, "0x1"),
                _binding_decl("source", "0x2"),
                {
                    "kind": "LambdaExpr",
                    "inner": [
                        {
                            "kind": "CXXRecordDecl",
                            "definitionData": {"isLambda": True},
                            "inner": members,
                        },
                        *captures,
                        method["inner"][0],
                    ],
                },
            ],
        }

    assert _subtree_hash(body("items")) == _subtree_hash(body("unused"))


def test_binding_pack_size_keeps_foreign_and_distinct_operands() -> None:
    def body(first: str, operand: str, foreign: str) -> dict:
        return {
            "kind": "CompoundStmt",
            "inner": [
                _binding_decl(first, "0x1"),
                _binding_decl("second", "0x2"),
                {
                    "kind": "LambdaExpr",
                    "inner": [
                        {"kind": "CompoundStmt", "inner": [_return_pack_size(foreign)]}
                    ],
                },
                _return_pack_size(operand),
            ],
        }

    old = _subtree_hash(body("pack", "pack", "pack"))
    assert old == _subtree_hash(body("renamed", "renamed", "pack"))
    assert old != _subtree_hash(body("pack", "second", "pack"))
    assert old != _subtree_hash(body("pack", "pack", "different"))


def _spelling(
    prefix: str, marker: str, rel: str, line: int, col: int, wrap: str
) -> str:
    return wrap.format(f"({marker} at {prefix}/{rel}:{line}:{col})")


_WRAPS = ["{}", "std::shared_ptr<{}> (int)", "Holder<{}, int>", "void ({} &&)"]


def _cases(seed: int = 7, n: int = 60):
    rng = random.Random(seed)
    for _ in range(n):
        yield (
            rng.choice(["lambda", "unnamed struct", "anonymous union"]),
            rng.choice(["include/svs/lib/tuples.h", "a.hpp", "x/y/z.h"]),
            rng.randint(1, 400),
            rng.randint(1, 80),
            rng.choice(_WRAPS),
        )


def test_signature_key_merges_relocations_and_separates_everything_else():
    cases = list(_cases())
    keys = {}
    for case in cases:
        for prefix in _PREFIXES:
            keys.setdefault(case, set()).add(signature_key(_spelling(prefix, *case)))
    # Must-merge: one key per case, whatever the checkout prefix.
    assert all(len(v) == 1 for v in keys.values())

    # Must-not-merge: the oracle content (marker, basename, line, col, wrap).
    def oracle(c):
        return (c[0], c[1].rsplit("/", 1)[-1], c[2], c[3], c[4])

    for a, b in itertools.combinations(set(cases), 2):
        if oracle(a) != oracle(b):
            assert keys[a] != keys[b], (a, b)


def _fn(qual: str, body_value: str) -> dict:
    return {
        "kind": "FunctionDecl",
        "type": {"qualType": qual},
        "inner": [
            {
                "kind": "CompoundStmt",
                "inner": [
                    {
                        "kind": "CallExpr",
                        "type": {"qualType": qual},
                        "inner": [
                            {
                                "kind": "DeclRefExpr",
                                "referencedDecl": {"id": "0x1", "name": qual},
                                "type": {"qualType": qual},
                            },
                            {"kind": "IntegerLiteral", "value": body_value},
                        ],
                    }
                ],
            }
        ],
    }


def test_body_fingerprint_is_relocation_invariant_but_sees_real_edits():
    for case in _cases(seed=11, n=25):
        spellings = [_spelling(p, *case) for p in _PREFIXES]
        hashes = {_subtree_hash(_fn(s, "2")["inner"][0]) for s in spellings}
        sigs = {_signature(_fn(s, "2")) for s in spellings}
        assert len(hashes) == 1 and len(sigs) == 1
        edited = _subtree_hash(_fn(spellings[0], "3")["inner"][0])
        assert edited not in hashes
        # A line shift above the closure is not a body edit (2026-12-05): the
        # closure hashes by its order in the body, not its line.
        moved = _spelling(_PREFIXES[0], case[0], case[1], case[2] + 1, case[3], case[4])
        assert _subtree_hash(_fn(moved, "2")["inner"][0]) in hashes


def test_body_fingerprint_keeps_two_closures_apart_and_sees_their_reordering():
    def body(first: str, second: str) -> dict:
        def call(at: str, value: str) -> dict:
            return {
                "kind": "CallExpr",
                "type": {"qualType": f"int ((lambda at /w/x/lib.h:{at}) &&)"},
                "inner": [{"kind": "IntegerLiteral", "value": value}],
            }

        return {"kind": "CompoundStmt", "inner": [call(first, "1"), call(second, "2")]}

    base = _subtree_hash(body("4:10", "5:10"))
    assert _subtree_hash(body("14:10", "15:10")) == base  # both shifted
    assert _subtree_hash(body("4:10", "4:10")) != base  # one closure, not two
    assert _subtree_hash(body("5:10", "4:10")) == base  # order of first use decides


def test_plain_spellings_are_untouched():
    for s in [
        "int (int)",
        "std::vector<Category>",
        "static_cast<at>",
        'Tag<"(lambda at /a/b.h:1:2)">',
    ]:
        assert _signature({"type": {"qualType": s}}) == s


def _ownership_fingerprint(headers, public_dirs=()):
    from abicheck.extract.ownership_stamp import recorded_rules
    from abicheck.model.extraction_scope import ExtractionScope

    request = with_target_roots(None, headers, public_dirs)
    return ExtractionScope(ownership_rules=recorded_rules(request)).fingerprint


@pytest.mark.parametrize(
    "old_base, new_base",
    [
        ("inc_old", "inc_new"),  # sibling copies in one checkout
        ("rel-1/include", "rel-2/include"),  # two release trees
        ("a/b/c/include", "x/include"),  # different depths
        ("same", "same"),
    ],
)
@pytest.mark.parametrize("layout", [("",), ("pub", "ext"), ("pub", "pub/sub")])
def test_same_header_layout_is_one_ownership_rule_per_side(
    tmp_path, old_base, new_base, layout
):
    """ADR-075: a side's roots are recorded against its own operand anchor,
    so where a release tree sits on disk never reads as a rule change."""
    (tmp_path / ".git").mkdir()  # a shared checkout must not be the anchor

    def roots(base):
        dirs = [tmp_path / base / rel for rel in layout]
        for d in dirs:
            d.mkdir(parents=True, exist_ok=True)
        return dirs

    assert _ownership_fingerprint(roots(old_base)) == _ownership_fingerprint(
        roots(new_base)
    )


def test_a_different_header_layout_is_still_a_different_rule(tmp_path):
    for rel in ("o/pub", "o/ext", "n/pub", "n/other"):
        (tmp_path / rel).mkdir(parents=True)
    old = _ownership_fingerprint([tmp_path / "o/pub", tmp_path / "o/ext"])
    new = _ownership_fingerprint([tmp_path / "n/pub", tmp_path / "n/other"])
    assert old != new
    # One root versus two is a different rule too.
    assert _ownership_fingerprint([tmp_path / "n/pub"]) != new
