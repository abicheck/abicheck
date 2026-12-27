# SPDX-License-Identifier: Apache-2.0
"""The two header frontends and the debug reader record one unnamed shape."""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, strategies as st

from abicheck.compare.member_renames import member_renames
from abicheck.model import AbiSnapshot
from abicheck.model.aggregate_spelling import aggregate_spelling, parse_aggregate
from abicheck.model.entities import (
    EmbeddedAggregate,
    EmbeddedAggregateMember,
    RecordType,
    TypeField,
)
from abicheck.serialization import load_snapshot, save_snapshot
from tests._abicheck_subprocess import abicheck_command

#: What an unnamed record can hold, and what can stand between it and its owner.
MEMBERS = (
    "int a;",
    "int a : 3;",
    "const char *a;",
    "float a[2][3];",
    "enum { K@, L@ } a;",
    "struct Named *a;",
    "struct { int c; int d; } a;",
    "union { int c; struct { int e; int f; } d[2]; } a;",
    "union { int c; struct { int e; } d; };",
)
OWNERS = (
    "{}{{ {} int b; }} m;",
    "const {}{{ {} int b; }} m;",
    "{}{{ {} int b; }} m[2];",
    "{}{{ {} int b; }} *m;",
    "union {{ {}{{ {} int b; }} m; int k; }};",
    "struct {{ {}{{ {} int b; }} m; int k; }};",
)
RECORDS = tuple(itertools.product(OWNERS, ("struct ", "union "), MEMBERS))


def _header() -> str:
    lines = ["struct Named;"]
    for i, (owner, kind, member) in enumerate(RECORDS):
        body = owner.format(kind, member.replace("@", str(i)))
        lines.append(
            f"struct R{i} {{ int n; {body} int z; }}; int f{i}(struct R{i} *);"
        )
    return "\n".join(lines) + "\n"


@pytest.mark.integration
@pytest.mark.skipif(
    not (
        sys.platform == "linux"
        and all(map(shutil.which, ("gcc", "g++", "castxml", "clang")))
    ),
    reason="needs Linux, gcc, clang and castxml",
)
@pytest.mark.parametrize("lang", ["c", "c++"])
def test_every_producer_stores_the_same_shape(tmp_path, lang):
    """The dump itself is a check: storage rejects a member without a type."""
    header = tmp_path / "api.h"
    header.write_text(_header())
    source = tmp_path / ("api.c" if lang == "c" else "api.cpp")
    source.write_text(
        '#include "api.h"\n'
        + "".join(
            f"int f{i}(struct R{i} *r) {{ return r->n; }}\n"
            for i in range(len(RECORDS))
        )
    )
    library = tmp_path / "libapi.so"
    compiler = "gcc" if lang == "c" else "g++"
    subprocess.run(
        [compiler, "-g", "-shared", "-fPIC", str(source), "-o", str(library)],
        check=True,
    )
    shapes = {}
    for lane in ("castxml", "clang", "debug"):
        stored = tmp_path / f"{lane}.json"
        inputs = (
            []
            if lane == "debug"
            else [
                *("--header", str(header), "--set", f"compile.frontend={lane}"),
                *("--set", f"compile.lang={lang}"),
            ]
        )
        done = subprocess.run(
            abicheck_command("dump", str(library), *inputs, "-o", str(stored)),
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert done.returncode == 0, done.stderr
        extensions = json.loads(stored.read_text())["sections"]["declarations"][
            "extensions"
        ]
        # Members of a named type keep the frontend's own spelling of it.
        plain = json.dumps(extensions["abicheck.embedded_aggregates"])
        plain = plain.replace("struct Named", "Named").replace(" *", "*")
        shapes[lane] = json.loads(plain)
    assert {f"R{i}" for i in range(len(RECORDS))} <= set(shapes["castxml"])
    for lane in ("clang", "debug"):
        assert {k: v for k, v in shapes[lane].items() if k[0] == "R"} == {
            k: v for k, v in shapes["castxml"].items() if k[0] == "R"
        }


_NAMES = st.from_regex(r"[a-z]\w{0,3}", fullmatch=True) | st.integers(0, 3).map(
    "<anonymous#{}>".format
)


def _record(types: st.SearchStrategy[str]) -> st.SearchStrategy[EmbeddedAggregate]:
    member = st.builds(
        EmbeddedAggregateMember, _NAMES, types, st.none() | st.integers(1, 64)
    )
    return st.builds(
        EmbeddedAggregate,
        st.sampled_from(["struct", "union"]),
        st.lists(member, min_size=1, max_size=3, unique_by=lambda m: m.name).map(tuple),
    )


_TYPES = st.recursive(
    st.sampled_from(
        ["int", "enum <enum>", "const char*", "void (*)(int, char)", "a::B<c, d>[2]"]
    ),
    lambda inner: st.builds(
        lambda record, suffix: aggregate_spelling(record) + suffix,
        _record(inner),
        st.sampled_from(["", "*", "[2]", "[2][3]"]),
    ),
    max_leaves=6,
)


@given(_record(_TYPES), st.sampled_from(["", "*", "[4]", "*[2]"]))
def test_a_spelled_shape_reads_back_and_survives_storage(shape, suffix):
    assert parse_aggregate(aggregate_spelling(shape) + suffix) == (shape, suffix)
    record = RecordType(
        "R", "struct", fields=[TypeField("m", "")], embedded_aggregates={"m": shape}
    )
    snapshot = AbiSnapshot("l", "1", types=[record])
    with tempfile.TemporaryDirectory() as folder:
        stored = Path(folder) / "l.json"
        save_snapshot(snapshot, stored)
        (back,) = load_snapshot(stored).declarations.types
    assert back.embedded_aggregates == {"m": shape}


@pytest.mark.parametrize("is_union", [True, False])
def test_a_rename_is_only_a_pair_with_one_answer(is_union):
    """Every edit of three members of two types, against the definition."""
    slots = [(n, t) for n in "abcd" for t in "xy"]
    old = [("a", "x"), ("b", "x"), ("c", "y")]
    for size in range(4):
        for new in itertools.permutations(slots, size):
            names = [n for n, _ in new]
            if len(set(names)) != size:
                continue
            found = member_renames(old, list(new), is_union=is_union)
            types_old, types_new = dict(old), dict(new)
            assert len(set(found.values())) == len(found)
            for before, after in found.items():
                assert before not in types_new
                assert after not in types_old
                assert types_old[before] == types_new[after]
                if not is_union:
                    assert [n for n, _ in old].index(before) == names.index(after)
            if is_union:
                for kind in "xy":
                    gone = {n for n, t in old if t == kind and n not in types_new}
                    came = {n for n, t in new if t == kind and n not in types_old}
                    paired = {n for n in found if types_old[n] == kind}
                    assert paired == (gone if len(gone) == len(came) else set())
